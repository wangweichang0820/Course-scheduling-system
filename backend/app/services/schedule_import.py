from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    ScheduleImport,
    ScheduleSlot,
    TeachingTask,
    TeachingTaskProgram,
    TeachingTaskTeacher,
)
from app.services.schedule_import_common import (
    ONLINE_KEYS,
    ImportRefs,
    read_sheet,
    to_float,
    to_int,
    to_str,
)
from app.services.scheduling import (
    DEFAULT_TOTAL_WEEKS,
    ensure_semester,
    normalize_semester_code,
    weeks_from_pattern,
)

# 教务导出表头（用于列定位）
HEADERS = [
    "学年学期", "开课学院", "课程号", "课程名", "课序号", "学时", "学分", "是否全日制",
    "本-课容量", "本-课余量", "研-课容量", "研-课余量", "课程类别", "考试类型",
    "总学时", "授课总学时", "实验总学时", "上机总学时", "平均总学时", "课堂属性", "授课方式",
    "负责教师号", "负责教师名", "负责教师职称", "教师号", "教师名", "教师职称",
    "选课限制说明", "学生人数", "上课周次", "周次说明", "上课星期",
    "上课节次", "持续节次", "时间说明", "校区", "教学楼", "教室", "特殊教室",
]

# 教室 / 教学楼的占位值：表示不占用真实教室
ROOM_PLACEHOLDER = ("不要教室", "待定", "无", "-", "")


def _study_mode(v: Any) -> str:
    return "全日制" if to_str(v).lower() in ("true", "1", "yes", "是") else "非全日制"


def _week_pattern(v: Any) -> str:
    text = to_str(v)
    return text if re.fullmatch(r"[01]+", text) else ""


def _detect_mode(room: str, special: str, teaching_way: str) -> tuple[str, str]:
    """返回（上课形态，线上地址）。"""
    special = to_str(special)
    if special and any(k in special for k in ONLINE_KEYS):
        return "线上", special
    if special == "实践课堂" or "实践" in to_str(teaching_way):
        return "实践", ""
    if to_str(teaching_way) == "线上":
        return "线上", special
    return "线下", ""


def _parse_programs(restriction: Any) -> list[str]:
    """把「仅限25级非全MEM周末一班选课」解析成若干人群名称。"""
    text = to_str(restriction)
    if not text:
        return []
    text = re.sub(r"^仅限", "", text)
    text = re.sub(r"选课$", "", text)
    text = text.replace("和", "、").replace("与", "、")
    return [p.strip() for p in re.split(r"[、,，/]", text) if p.strip()]


def _program_attrs(name: str) -> tuple[str, str]:
    study_mode = "非全日制" if "非全" in name else ("全日制" if "全日制" in name else "不限")
    m = re.search(r"(\d{2})级", name)
    return study_mode, (f"{m.group(1)}级" if m else "")


def _class_form(text: Any) -> str:
    """从项目名 / 选课限制说明推断授课形式。"""
    t = to_str(text)
    if "周末" in t:
        return "非全日制周末班"
    if "集中" in t:
        return "非全日制集中班"
    if "全日制" in t:
        return "全日制"
    return ""


def read_rows(content: bytes) -> tuple[list[dict[str, Any]], str]:
    """读取教务导出的排课表，按 HEADERS 定位列。"""
    header, data_rows = read_sheet(content)
    if not header:
        return [], "空文件"
    idx = {name: header.index(name) for name in HEADERS if name in header}
    if "课程号" not in idx:
        return [], "未识别到「课程号」列，请确认使用教务导出的排课表"
    rows = [
        {key: (r[pos] if pos < len(r) else None) for key, pos in idx.items()}
        for r in data_rows
    ]
    return rows, ""


def import_schedule_excel(
    db: Session,
    content: bytes,
    file_name: str = "",
    created_by: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    """导入往年排课数据。

    一行 = 一条已排好的上课时段；教学班由「课程号 + 课序号 + 学期」确定。
    dry_run=True 时只解析统计，不写库。

    自动识别两种来源格式：
    1. 「系统导出往年课程」——星期 / 节次 / 地点合并在「上课时间地点」一列；
    2. 教务导出的排课表——星期、节次、教室等各占一列。
    """
    from app.services.schedule_import_v2 import import_schedule_v2, looks_like_v2, read_v2_rows

    try:
        _, v2_header = read_v2_rows(content)
    except ValueError:
        v2_header = []
    if looks_like_v2(v2_header):
        return import_schedule_v2(db, content, dry_run=dry_run, created_by=created_by)

    rows, err = read_rows(content)
    if err:
        return {"ok": False, "message": err}

    stat = {
        "row_count": len(rows), "course_count": 0, "task_count": 0, "slot_count": 0,
        "venue_count": 0, "teacher_count": 0, "program_count": 0, "error_count": 0,
        "skipped_count": 0,
    }
    errors: list[dict[str, Any]] = []
    semester_codes: set[str] = set()
    cache_task: dict[tuple[str, int, str], TeachingTask] = {}
    task_slots: dict[int, int] = {}
    task_patterns: dict[int, set[int]] = {}
    task_periods: dict[int, int] = {}
    refs = ImportRefs(db, dry_run=dry_run, teacher_prefix="AUTO")
    # 待写入的关联（统一去重，保证重复导入同一份文件不会报错）
    teacher_links: set[tuple[int, int, str]] = set()
    program_links: set[tuple[int, int]] = set()
    slot_keys: dict[int, set[tuple[int, int, int, str]]] = {}
    created_slots: list[ScheduleSlot] = []

    for row in rows:
        code_no = to_str(row.get("课程号"))
        semester_code = normalize_semester_code(to_str(row.get("学年学期")))
        if not code_no or not semester_code:
            stat["error_count"] += 1
            errors.append({"course": code_no, "reason": "缺少课程号或学年学期"})
            continue
        semester_codes.add(semester_code)

        pattern = _week_pattern(row.get("上课周次"))
        total_weeks = len(pattern) if pattern else DEFAULT_TOTAL_WEEKS
        if not dry_run:
            ensure_semester(db, semester_code, weeks=total_weeks)

        dept = refs.department(row.get("开课学院"))
        course = refs.course(
            code_no,
            row.get("课程名"),
            semester_code,
            course_type="公共课" if "公共" in to_str(row.get("课程类别")) else "选修",
            course_category=to_str(row.get("课程类别")),
            credit=to_float(row.get("学分")) or 0,
            hours=to_int(row.get("总学时")) or to_int(row.get("学时")),
            hours_lecture=to_int(row.get("授课总学时")),
            hours_experiment=to_int(row.get("实验总学时")),
            hours_computer=to_int(row.get("上机总学时")),
            department=to_str(row.get("开课学院")),
            department_id=dept.id if dept else None,
            exam_type=to_str(row.get("考试类型")) or "考试",
            teaching_mode=to_str(row.get("授课方式")) or "线下",
        )
        if course is None:
            stat["error_count"] += 1
            errors.append({"course": code_no, "reason": "课程无法创建"})
            continue

        college = to_str(row.get("开课学院"))
        main_teacher = refs.teacher(
            row.get("负责教师号"), row.get("负责教师名"), row.get("负责教师职称"), college
        )
        sub_teacher = refs.teacher(
            row.get("教师号"), row.get("教师名"), row.get("教师职称"), college
        )

        section_no = to_str(row.get("课序号"))
        if section_no.isdigit():
            section_no = section_no.zfill(2)

        task_key = (semester_code, course.id, section_no)
        task = cache_task.get(task_key)
        if task is None:
            task = (
                None if dry_run
                else db.execute(
                    select(TeachingTask).where(
                        TeachingTask.semester == semester_code,
                        TeachingTask.course_id == course.id,
                        TeachingTask.section_no == section_no,
                    )
                ).scalars().first()
            )
            if task is None:
                task = TeachingTask(
                    semester=semester_code,
                    course_id=course.id,
                    section_no=section_no,
                    teacher_id=main_teacher.id if main_teacher else None,
                    department_id=dept.id if dept else None,
                    task_name=f"{course.name}-{section_no}" if section_no else course.name,
                    student_count=to_int(row.get("学生人数")),
                    capacity_ug=to_int(row.get("本-课容量")),
                    remain_ug=to_int(row.get("本-课余量")),
                    capacity_pg=to_int(row.get("研-课容量")),
                    remain_pg=to_int(row.get("研-课余量")),
                    study_mode=_study_mode(row.get("是否全日制")),
                    class_form=_class_form(row.get("选课限制说明")),
                    exam_type=to_str(row.get("考试类型")),
                    restriction=to_str(row.get("选课限制说明")),
                    total_hours=to_int(row.get("总学时")) or to_int(row.get("学时")),
                    sessions_per_week=0,
                    periods_per_session=to_int(row.get("持续节次")) or 2,
                    start_week=1,
                    end_week=total_weeks,
                    week_type="全部",
                    status="待排",
                )
                stat["task_count"] += 1
                if dry_run:
                    task.id = next(dry_ids)
                else:
                    db.add(task)
                    db.flush()
                for role, teacher in (("负责", main_teacher), ("授课", sub_teacher)):
                    if teacher is None:
                        continue
                    teacher_links.add((task.id, teacher.id, role))
                # 选课人群：预览时也统计，写库时才建关联
                for pname in _parse_programs(row.get("选课限制说明")):
                    study_mode, grade = _program_attrs(pname)
                    prog = refs.program(
                        pname, dept,
                        study_mode=study_mode, grade=grade,
                        class_form=(
                            _class_form(pname)
                            or (study_mode if study_mode != "不限" else "")
                        ),
                    )
                    if prog is None or dry_run:
                        continue
                    program_links.add((task.id, prog.id))
                if not dry_run:
                    db.flush()
            cache_task[task_key] = task

        if task is None:
            continue

        day = to_int(row.get("上课星期"))
        start_p = to_int(row.get("上课节次"))
        if not day or not start_p:
            continue  # 未排时间的行只登记教学班
        periods = to_int(row.get("持续节次")) or 1

        room = to_str(row.get("教室"))
        special = to_str(row.get("特殊教室"))
        if special and re.fullmatch(r"[A-Za-z]{1,4}\d{2,4}", special):
            room, special = special, ""
        mode, online_url = _detect_mode(room, special, row.get("授课方式"))
        venue = refs.venue(
            row.get("校区"), row.get("教学楼"), room, ROOM_PLACEHOLDER,
        ) if mode == "线下" else None

        key = (day, start_p, start_p + periods - 1, pattern)
        if dry_run:
            stat["slot_count"] += 1
            continue
        if task.id not in slot_keys:
            slot_keys[task.id] = {
                (s.day_of_week, s.start_period, s.end_period, s.week_pattern or "")
                for s in db.execute(
                    select(ScheduleSlot).where(ScheduleSlot.task_id == task.id)
                ).scalars().all()
            }
        if key in slot_keys[task.id]:
            stat["skipped_count"] = stat.get("skipped_count", 0) + 1
            continue
        slot_keys[task.id].add(key)

        slot = ScheduleSlot(
            task_id=task.id,
            semester=semester_code,
            day_of_week=day,
            start_period=start_p,
            end_period=start_p + periods - 1,
            venue_id=venue.id if venue else None,
            start_week=1,
            end_week=total_weeks,
            week_type="全部",
            week_pattern=pattern,
            online_url=online_url,
            campus=to_str(row.get("校区")),
            building=to_str(row.get("教学楼")),
            room_name=room,
            class_location=" ".join(
                [to_str(row.get("校区")), to_str(row.get("教学楼")), room]
            ).strip(),
            source="import",
            locked=0,
        )
        weeks = weeks_from_pattern(pattern)
        if weeks:
            slot.start_week, slot.end_week = min(weeks), max(weeks)
        db.add(slot)
        created_slots.append(slot)
        db.flush()
        stat["slot_count"] += 1
        task_slots[task.id] = task_slots.get(task.id, 0) + 1
        task_periods.setdefault(task.id, periods)
        if weeks:
            task_patterns.setdefault(task.id, set()).update(weeks)

    stat.update(refs.stats)

    if not dry_run:
        # 关联关系：统一去重后再写入（重复导入同一份文件不会产生重复数据）
        if teacher_links:
            exist = {
                (r.task_id, r.teacher_id, r.role) for r in db.execute(
                    select(TeachingTaskTeacher).where(
                        TeachingTaskTeacher.task_id.in_({t for t, _, _ in teacher_links})
                    )
                ).scalars().all()
            }
            for task_id, teacher_id, role in sorted(teacher_links - exist, key=lambda x: (x[0], x[2])):
                db.add(TeachingTaskTeacher(
                    task_id=task_id, teacher_id=teacher_id, role=role,
                    sort_order=0 if role == "负责" else 1,
                ))
        if program_links:
            exist = {
                (r.task_id, r.program_id) for r in db.execute(
                    select(TeachingTaskProgram).where(
                        TeachingTaskProgram.task_id.in_({t for t, _ in program_links})
                    )
                ).scalars().all()
            }
            for task_id, program_id in sorted(program_links - exist):
                db.add(TeachingTaskProgram(task_id=task_id, program_id=program_id))
        db.flush()

        for task in cache_task.values():
            count = task_slots.get(task.id, 0)
            weeks = task_patterns.get(task.id, set())
            if weeks:
                task.start_week, task.end_week = min(weeks), max(weeks)
            if count:
                task.sessions_per_week = count
                task.periods_per_session = task_periods.get(task.id, task.periods_per_session)
                task.status = "已排完"
        db.flush()

    batch_id = None
    if not dry_run:
        batch = ScheduleImport(
            file_name=to_str(file_name),
            semester="、".join(sorted(semester_codes))[:32],
            row_count=stat["row_count"],
            course_count=stat["course_count"],
            task_count=stat["task_count"],
            slot_count=stat["slot_count"],
            venue_count=stat["venue_count"],
            error_count=stat["error_count"],
            status="failed" if stat["error_count"] and not stat["slot_count"] else "success",
            message=f"导入 {stat['row_count']} 行：新增课程 {stat['course_count']}、"
                    f"教学班 {stat['task_count']}、排课 {stat['slot_count']} 条、"
                    f"教室 {stat['venue_count']}、教师 {stat['teacher_count']}、"
                    f"人群 {stat['program_count']}"
                    + (f"；重复跳过 {stat['skipped_count']} 条" if stat.get("skipped_count") else ""),
            created_by=created_by,
        )
        db.add(batch)
        db.flush()
        batch_id = batch.id
        # 只回填本次导入新建的排课，避免把历史上未标记批次的导入记录误归到本批
        for slot in created_slots:
            slot.import_batch_id = batch_id
        db.commit()

    return {
        "ok": True,
        "dry_run": dry_run,
        "batch_id": batch_id,
        "semesters": sorted(semester_codes),
        **stat,
        "errors": errors[:20],
    }
