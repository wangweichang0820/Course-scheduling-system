"""「系统导出往年课程」格式的排课导入。

与教务导出的排课表不同，这类文件把星期 / 节次 / 地点全部塞在一列
「上课时间地点」的多行文本里，例如：

    第01-08周 星期二 第2节 海淀西校区, 逸夫教学楼, YF510
    第01-02, 04-09周 星期日 第4-6节 海淀西校区, 思源东楼, SD201
    第14周 星期六 第1-2节 专:实践课堂
    第17-18周 星期四 第1-2节 专:腾讯会议：773-9391-2699

周次也不是位图串，而是「第01-02, 04-09周」这种列表，需要展开成位图。
因此这里单独实现一套解析，不改动教务排课表那套逻辑。
"""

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
from app.services.data_transfer import ensure_teacher_accounts
from app.services.schedule_import_common import ImportRefs, read_sheet, to_float, to_int, to_str
from app.services.schedule_import_v2_parse import (
    TITLE_MAP,
    infer_sessions,
    map_projects,
    parse_slot_line,
    weeks_to_pattern,
)
from app.services.scheduling import DEFAULT_TOTAL_WEEKS, ensure_semester, normalize_semester_code

# 判断是否为该格式的特征列
V2_MARKER = "上课时间地点"
SOURCE = "系统导出往年课程"

NON_FULLTIME_PREFIX = ("非全日制",)


def looks_like_v2(header: list[str]) -> bool:
    return V2_MARKER in header


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------
def read_v2_rows(content: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """读取 xlsx，返回 (每行的原始字段 + 解析出的时段列表, 表头)。"""
    header, data_rows = read_sheet(content)
    if not header:
        raise ValueError("文件是空的")
    if not looks_like_v2(header):
        raise ValueError(f"未找到「{V2_MARKER}」列，无法按{SOURCE}格式解析")
    pos = {name: i for i, name in enumerate(header)}

    rows: list[dict[str, Any]] = []
    for raw in data_rows:

        def cell(name: str) -> Any:
            idx = pos.get(name)
            return raw[idx] if idx is not None and idx < len(raw) else None

        slots: list[dict[str, Any]] = []
        unparsed: list[str] = []
        for line in [x.strip() for x in to_str(cell(V2_MARKER)).split("\n") if x.strip()]:
            parsed = parse_slot_line(line)
            if parsed:
                slots.append(parsed)
            else:
                unparsed.append(line)

        # 周次列里的 ,4.0 / ,8.0 表示每周学时
        weekly_hours: float | None = None
        suffixes = [float(x) for x in re.findall(r",([0-9]+(?:\.[0-9]+)?);", to_str(cell("上课周次")))]
        if suffixes:
            weekly_hours = suffixes[0]

        rows.append({
            "semester": normalize_semester_code(to_str(cell("学年学期"))),
            "college": to_str(cell("开课学院")),
            "course_code": to_str(cell("课程号")),
            "course_name": to_str(cell("课程名")),
            "section_no": to_str(cell("课序号")),
            "credit": to_float(cell("学分")),
            "hours": to_int(cell("学时")) or to_int(cell("授课总学时")),
            "hours_lecture": to_int(cell("授课总学时")),
            "fulltime": to_str(cell("是否全日制")).lower() in ("true", "1", "yes", "是"),
            "lead_no": to_str(cell("负责教师号")),
            "lead_name": to_str(cell("负责教师名")),
            "lead_title": to_str(cell("负责教师职称")),
            "sub_no": to_str(cell("教师号")),
            "sub_name": to_str(cell("教师名")),
            "sub_title": to_str(cell("教师职称")),
            "all_names": [to_str(n) for n in to_str(cell("全部任课教师")).split(",") if to_str(n)],
            "campus_col": to_str(cell("校区")),
            "capacity_pg": to_int(cell("研究生选课容量")),
            "remain_pg": to_int(cell("课余量")),
            "student_count": to_int(cell("选课成功人数")),
            "restriction": to_str(cell("选课限制说明")),
            "weekly_hours": weekly_hours,
            "slots": slots,
            "unparsed": unparsed,
        })
    return rows, header


# ---------------------------------------------------------------------------
# 导入
# ---------------------------------------------------------------------------
def import_schedule_v2(
    db: Session, content: bytes, dry_run: bool = False, created_by: str = ""
) -> dict[str, Any]:
    rows, _ = read_v2_rows(content)

    stat = {
        "row_count": len(rows), "course_count": 0, "task_count": 0, "slot_count": 0,
        "venue_count": 0, "teacher_count": 0, "program_count": 0, "skipped_count": 0,
        "error_count": 0,
    }
    errors: list[dict[str, Any]] = []
    missing_teachers: list[dict[str, str]] = []
    semester_codes: set[str] = set()
    refs = ImportRefs(db, dry_run=dry_run, teacher_prefix="T")

    batch = None
    if not dry_run:
        batch = ScheduleImport(
            file_name=SOURCE, semester="", status="success", created_by=created_by,
        )
        db.add(batch)
        db.flush()

    for row in rows:
        label = f"{row['course_code']}-{row['section_no']}" if row["section_no"] else row["course_code"]
        if not row["semester"] or not row["course_code"]:
            stat["error_count"] += 1
            errors.append({"course": label, "reason": "缺少学年学期或课程号"})
            continue
        semester_codes.add(row["semester"])
        if row["unparsed"]:
            stat["error_count"] += len(row["unparsed"])
            for line in row["unparsed"][:3]:
                errors.append({"course": label, "reason": f"时段无法解析：{line[:60]}"})

        dept = refs.department(row["college"])
        course = refs.course(
            row["course_code"], row["course_name"], row["semester"],
            course_type="选修", credit=0, hours=0,
            department=dept.name if dept else "",
            department_id=dept.id if dept else None,
            exam_type="考试", teaching_mode="线下",
        )
        if course is None:
            stat["error_count"] += 1
            errors.append({"course": label, "reason": "课程无法创建"})
            continue
        if not dry_run:
            course.name = row["course_name"] or course.name
            course.semester = course.semester or row["semester"]
            course.hours = row["hours"] or course.hours
            # 学分以教学计划为准：文件里有就沿用，没有则保留原值，不按学时换算
            course.credit = row["credit"] or course.credit
            course.hours_lecture = row["hours_lecture"] or course.hours_lecture
            if dept and not course.department_id:
                course.department_id = dept.id

        # 教师：一位负责 + 一位辅助；「全部任课教师」里多出的人没有工号，记入清单
        lead = refs.teacher(
            row["lead_no"], row["lead_name"],
            TITLE_MAP.get(to_str(row["lead_title"]), to_str(row["lead_title"]) or "讲师"),
            row["college"],
        )
        sub = refs.teacher(
            row["sub_no"], row["sub_name"],
            TITLE_MAP.get(to_str(row["sub_title"]), to_str(row["sub_title"]) or "讲师"),
            row["college"],
        )
        known_names = {to_str(n) for n in (row["lead_name"], row["sub_name"]) if n}
        for name in row["all_names"]:
            if name and name not in known_names:
                missing_teachers.append({"course": label, "name": name})

        sessions, periods = infer_sessions(row["slots"])
        weeks_all: set[int] = set()
        for s in row["slots"]:
            weeks_all |= s["weeks"]
        total_weeks = max(DEFAULT_TOTAL_WEEKS, max(weeks_all) if weeks_all else 0)

        section_no = row["section_no"]
        task = None
        # 教学班按「学期 + 课程 + 课序号」归并；dry_run 也要走一遍以便统计
        if not dry_run:
            ensure_semester(db, row["semester"], weeks=total_weeks)
        task = db.execute(
            select(TeachingTask).where(
                TeachingTask.semester == row["semester"],
                TeachingTask.course_id == course.id,
                TeachingTask.section_no == section_no,
            )
        ).scalars().first()
        if task is None:
            stat["task_count"] += 1
        # 选课人群 -> 培养项目；dry_run 也要解析一遍，保证预览统计准确
        programs = [
            refs.program(
                p, dept,
                study_mode=(
                    "非全日制" if p.startswith(NON_FULLTIME_PREFIX) else "全日制"
                ),
                grade="", class_form="",
            )
            for p in map_projects(row["restriction"])
        ]
        if not dry_run:
            if task is None:
                task = TeachingTask(
                    semester=row["semester"],
                    course_id=course.id, section_no=section_no,
                    teacher_id=lead.id if lead else None,
                    department_id=dept.id if dept else None,
                    task_name=f"{row['course_name']}（{section_no}）",
                    student_count=row["student_count"],
                    capacity_pg=row["capacity_pg"], remain_pg=row["remain_pg"],
                    study_mode="全日制" if row["fulltime"] else "非全日制",
                    restriction=row["restriction"],
                    total_hours=row["hours_lecture"] or row["hours"],
                    weekly_hours=int(row["weekly_hours"] or 0),
                    sessions_per_week=sessions or 1,
                    periods_per_session=periods or 2,
                    start_week=min(weeks_all) if weeks_all else 1,
                    end_week=max(weeks_all) if weeks_all else total_weeks,
                    room_type_required="普通教室",
                    status="已排完" if row["slots"] else "待排",
                )
                db.add(task)
                db.flush()
            else:
                task.teacher_id = lead.id if lead else task.teacher_id
                task.student_count = row["student_count"] or task.student_count
                task.restriction = row["restriction"] or task.restriction
                task.status = "已排完" if row["slots"] else task.status

            # 授课教师关联（负责 / 授课）
            for teacher, role in ((lead, "负责"), (sub, "授课")):
                if not teacher or not teacher.id or teacher.id < 0:
                    continue
                exists = db.execute(
                    select(TeachingTaskTeacher).where(
                        TeachingTaskTeacher.task_id == task.id,
                        TeachingTaskTeacher.teacher_id == teacher.id,
                    )
                ).scalars().first()
                if exists is None:
                    db.add(TeachingTaskTeacher(
                        task_id=task.id, teacher_id=teacher.id, role=role,
                    ))

            # 选课人群 -> 培养项目
            for program in programs:
                if not program or not program.id or program.id < 0:
                    continue
                exists = db.execute(
                    select(TeachingTaskProgram).where(
                        TeachingTaskProgram.task_id == task.id,
                        TeachingTaskProgram.program_id == program.id,
                    )
                ).scalars().first()
                if exists is None:
                    db.add(TeachingTaskProgram(task_id=task.id, program_id=program.id))

        # 排课记录
        for s in row["slots"]:
            pattern = weeks_to_pattern(s["weeks"], total_weeks)
            if not pattern:
                continue
            venue = None
            if s["is_venue"] and s["room_name"]:
                venue = refs.venue(
                    s["campus"] or row["campus_col"], s["building"], s["room_name"]
                )
            exists = None
            if not dry_run and task is not None:
                exists = db.execute(
                    select(ScheduleSlot).where(
                        ScheduleSlot.task_id == task.id,
                        ScheduleSlot.day_of_week == s["day_of_week"],
                        ScheduleSlot.start_period == s["start_period"],
                        ScheduleSlot.end_period == s["end_period"],
                        ScheduleSlot.week_pattern == pattern,
                    )
                ).scalars().first()
            if exists is not None:
                stat["skipped_count"] += 1
                continue
            stat["slot_count"] += 1
            if dry_run:
                continue
            db.add(ScheduleSlot(
                task_id=task.id, semester=row["semester"],
                day_of_week=s["day_of_week"], start_period=s["start_period"],
                end_period=s["end_period"],
                venue_id=venue.id if venue else None,
                start_week=min(s["weeks"]), end_week=max(s["weeks"]),
                week_type="全部", week_pattern=pattern,
                online_url=s["online_url"],
                campus=s["campus"] or row["campus_col"], building=s["building"],
                room_name=s["room_name"],
                class_location=" ".join(
                    [p for p in (s["campus"] or row["campus_col"], s["building"], s["room_name"]) if p]
                ) or "",
                source="import",
                import_batch_id=batch.id if batch else None,
            ))
        if not dry_run:
            db.flush()

    stat.update(refs.stats)
    # 授课教师账号（用户名 = 工号，初始密码 = 工号）
    accounts = ensure_teacher_accounts(db, refs.used_teacher_ids, dry_run=dry_run)

    if not dry_run:
        if batch is not None:
            batch.semester = "、".join(sorted(semester_codes))
            batch.row_count = stat["row_count"]
            batch.course_count = stat["course_count"]
            batch.task_count = stat["task_count"]
            batch.slot_count = stat["slot_count"]
            batch.venue_count = stat["venue_count"]
            batch.error_count = stat["error_count"]
            batch.status = "partial" if stat["error_count"] else "success"
            batch.message = f"来源：{SOURCE}"
        db.commit()
    else:
        db.rollback()

    parts = [f"{'校验完成' if dry_run else '导入完成'}：{stat['row_count']} 行，"
             f"课程 {stat['course_count']}，教学班 {stat['task_count']}，"
             f"排课 {stat['slot_count']} 条，场地 {stat['venue_count']}，"
             f"教师 {stat['teacher_count']}，培养项目 {stat['program_count']}"]
    if stat["skipped_count"]:
        parts.append(f"重复跳过 {stat['skipped_count']}")
    if stat["error_count"]:
        parts.append(f"错误 {stat['error_count']}")
    if accounts:
        parts.append(f"{'将创建' if dry_run else '已创建'}教师账号 {len(accounts)} 个（用户名/初始密码 = 工号）")
    if missing_teachers:
        parts.append(f"{len(missing_teachers)} 位任课教师缺工号，未建账号")

    return {
        "ok": True,
        "dry_run": dry_run,
        "source": SOURCE,
        "semesters": sorted(semester_codes),
        "row_count": stat["row_count"],
        "course_count": stat["course_count"],
        "task_count": stat["task_count"],
        "slot_count": stat["slot_count"],
        "venue_count": stat["venue_count"],
        "teacher_count": stat["teacher_count"],
        "program_count": stat["program_count"],
        "skipped_count": stat["skipped_count"],
        "error_count": stat["error_count"],
        "accounts_created": len(accounts),
        "accounts": accounts[:100],
        "missing_teachers": missing_teachers[:100],
        "errors": errors[:100],
        "message": "，".join(parts),
    }