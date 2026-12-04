"""排课冲突体检：按学期全量扫描（跨排课单），输出错误与提醒清单。

保存排课时的 `detect_conflicts` 只看当前排课单，本模块以学期为范围，
把全学期的排课放在一起比对：教师 / 教室 / 同一任务重复排课等硬冲突，
以及周次、节假日、课时、容量、场地与数据一致性等提醒。

页面只做体检展示，处理入口回到对应排课单，不做自动修复；
每条问题可以被人工「确认」或「忽略」，处理记录按学期 + 问题指纹存档，
支持查看与回退（见 `audit_actions`）。
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import (
    Building,
    Campus,
    ClassRoom,
    Course,
    ScheduleSheet,
    ScheduleSlot,
    Teacher,
    TeacherWeekMark,
    TeachingTask,
    TeachingTaskClass,
    TeachingTaskTeacher,
    Venue,
)

from .audit_actions import split_ignored
from .constants import DAYS, period_text
from .semester import semester_weeks
from .serialize import merged_task_ids, venue_label
from .timeslots import get_timeslots, slot_hours

# 校验类型：value -> (中文名, 级别)，顺序即页面筛选项与列表排序
TYPE_META: dict[str, tuple[str, str]] = {
    # 硬冲突
    "teacher": ("教师时间冲突", "error"),
    "mark_teacher": ("标注课程教师时间冲突", "error"),
    "venue": ("教室占用冲突", "error"),
    "duplicate_task": ("教学任务重复排课", "error"),
    "merged_mismatch": ("合班课程时间/地点不一致", "error"),
    "weeks_out_of_range": ("周次超出学期", "error"),
    "weeks_missing": ("周次缺失", "error"),
    "weeks_invalid": ("周次码非法", "error"),
    "period_invalid": ("节次或星期非法", "error"),
    "intensive_out_of_range": ("集中班周次越界", "error"),
    "hours_over": ("超出总课时", "error"),
    # 规则与数据提醒
    "room_text": ("教室疑似冲突", "warning"),
    "weekend_rule": ("周末班排在工作日", "warning"),
    "hours_under": ("课时未排满", "warning"),
    "venue_unavailable": ("教室已停用", "warning"),
    "online_link": ("线上课缺会议链接", "warning"),
    "semester_mismatch": ("学期不一致", "warning"),
    "sheet_no_semester": ("排课单未绑定学期", "warning"),
    "slot_no_sheet": ("排课未归属排课单", "warning"),
    "task_no_teacher": ("教学任务无任课老师", "warning"),
}

WEEKEND_FORM = "非全日制周末班"
_WS = re.compile(r"\s+")


def _week_ranges(weeks: set[int]) -> str:
    """周次集合转文本：第1-8, 10周。"""
    values = sorted(w for w in weeks if w > 0)
    if not values:
        return ""
    segs: list[list[int]] = []
    for w in values:
        if segs and w == segs[-1][-1] + 1:
            segs[-1].append(w)
        else:
            segs.append([w])
    parts = [
        f"{seg[0]:02d}" if len(seg) == 1 else f"{seg[0]:02d}-{seg[-1]:02d}"
        for seg in segs
    ]
    return "第" + ", ".join(parts) + "周"


def _time_text(ref: dict[str, Any]) -> str:
    return (
        f"{ref['day_text']} {period_text(ref['start_period'], ref['end_period'])}"
        f" · {ref['weeks_text'] or '无周次'}"
    )


def _pair_time_text(a: dict[str, Any], b: dict[str, Any]) -> str:
    ta, tb = _time_text(a), _time_text(b)
    return ta if ta == tb else f"{ta} 与 {tb}"


def _overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """星期 + 节次区间 + 周次三段都重叠才算同一时间。"""
    if a["day_of_week"] != b["day_of_week"]:
        return False
    if a["start_period"] > b["end_period"] or b["start_period"] > a["end_period"]:
        return False
    return bool(a["weeks"] & b["weeks"])


def _slot_weeks(slot: ScheduleSlot, total: int) -> tuple[set[int], bool]:
    """返回 (周次集合, 位图是否非法)；位图为空时回退起止周 / 单双周。"""
    pattern = (slot.week_pattern or "").strip()
    invalid = bool(pattern) and bool(set(pattern) - {"0", "1"})
    if pattern and not invalid:
        return {i + 1 for i, c in enumerate(pattern) if c == "1"}, False
    start = int(slot.start_week or 1)
    end = int(slot.end_week or total)
    week_type = slot.week_type or "全部"
    weeks = set()
    for w in range(max(start, 1), min(end, total) + 1):
        if week_type == "单周" and w % 2 == 0:
            continue
        if week_type == "双周" and w % 2 == 1:
            continue
        weeks.add(w)
    return weeks, invalid


def _mark_ref(m: TeacherWeekMark, teacher_name: str) -> dict[str, Any]:
    """标注 -> 体检引用（与排课 ref 同口径，供 _overlap / 展示复用）。"""
    extra = m.extra if isinstance(m.extra, dict) else {}
    pattern = (m.week_pattern or "").strip()
    weeks = (
        {i + 1 for i, c in enumerate(pattern) if c == "1"}
        if pattern and not (set(pattern) - {"0", "1"}) else set()
    )
    day = int(m.day_of_week or 0)
    start = int(m.start_period or 0)
    end = int(m.end_period or 0)
    ref = {
        "slot_id": f"mark{m.id}",
        "sheet_id": None,
        "sheet_name": "教师标注",
        "task_id": None,
        "course_code": extra.get("course_code") or "",
        "course_name": extra.get("course_name") or m.label or "",
        "section_no": extra.get("section_no") or "",
        "class_id": None,
        "class_name": "外部导入课程" if extra.get("source") == "import" else "手工标注",
        "class_form": "",
        "teacher_ids": [m.teacher_id] if m.teacher_id else [],
        "teacher_names": [teacher_name] if teacher_name else [],
        "day_of_week": day,
        "day_text": DAYS[day - 1] if 1 <= day <= 7 else f"星期{day}",
        "start_period": start,
        "end_period": end,
        "period_text": period_text(start, end),
        "weeks": weeks,
        "weeks_text": _week_ranges(weeks),
        "venue_id": None,
        "venue_name": "",
        "room_text": "",
        "room_label": "",
        "location_text": extra.get("location") or "",
        "online_url": "",
        "semester": m.semester or "",
    }
    ref["time_text"] = _time_text(ref)
    return ref


def _item(
    kind: str, refs: list[dict[str, Any]], message: str,
    subject: str = "", key_suffix: str = "",
) -> dict[str, Any]:
    label, severity = TYPE_META[kind]
    key_parts = sorted(str(r["slot_id"]) for r in refs)
    key = f"{kind}:{'-'.join(key_parts)}{':' + key_suffix if key_suffix else ''}"
    first = refs[0] if refs else None
    return {
        "key": key,
        "type": kind,
        "label": label,
        "severity": severity,
        "message": message,
        "subject": subject,
        "time_text": _time_text(first) if first else "",
        "slot_count": len(refs),
        "slots": refs[:6],
        # 完整引用仅供筛选 / 汇总使用，返回前统一移除
        "_refs": refs,
    }


def _teacher_ids_by_task(db: Session, task_ids: set[int]) -> dict[int, list[int]]:
    """教学任务 -> 教师 id 列表（任课老师1/2 + 授课教师关联表）。"""
    out: dict[int, list[int]] = defaultdict(list)
    if not task_ids:
        return out
    for tid, t1, t2 in db.execute(
        select(TeachingTask.id, TeachingTask.teacher_id, TeachingTask.teacher2_id)
        .where(TeachingTask.id.in_(task_ids))
    ).all():
        if t1:
            out[tid].append(t1)
        if t2 and t2 not in out[tid]:
            out[tid].append(t2)
    for tid, teacher_id in db.execute(
        select(TeachingTaskTeacher.task_id, TeachingTaskTeacher.teacher_id)
        .where(TeachingTaskTeacher.task_id.in_(task_ids))
        .order_by(TeachingTaskTeacher.task_id, TeachingTaskTeacher.sort_order,
                  TeachingTaskTeacher.id)
    ).all():
        if teacher_id and teacher_id not in out[tid]:
            out[tid].append(teacher_id)
    return out


def _scope_slots(db: Session, semester: str) -> list[ScheduleSlot]:
    """学期范围内的排课：排课记录的学期匹配，或挂在学期匹配的排课单下。

    后者能把「排课单学期与记录学期不一致」的历史数据也纳入体检。
    """
    sheet_ids = db.execute(
        select(ScheduleSheet.id).where(ScheduleSheet.semester == semester)
    ).scalars().all()
    stmt = select(ScheduleSlot).where(ScheduleSlot.semester == semester)
    if sheet_ids:
        stmt = select(ScheduleSlot).where(or_(
            ScheduleSlot.semester == semester,
            ScheduleSlot.sheet_id.in_(sheet_ids),
        ))
    return list(db.execute(stmt).scalars().all())


def _room_text(campus: str, building: str, room: str) -> str:
    parts = [_WS.sub("", x or "") for x in (campus, building, room)]
    text = "-".join(x for x in parts if x)
    return text.lower()


def _room_label(campus: str, building: str, room: str) -> str:
    parts = [_WS.sub("", x or "") for x in (campus, building, room)]
    return "-".join(x for x in parts if x)


def audit_conflicts(
    db: Session, semester: str, class_form: str = "",
    types: set[str] | None = None, severity: str = "",
) -> dict[str, Any]:
    """学期冲突体检，返回 summary / items / 筛选项。

    只返回待处理的问题；已被「忽略」的条目按学期 + 问题指纹剔除，
    数量单独放在 `summary.ignored`，明细去「已忽略记录」页签看。
    """
    total = semester_weeks(db, semester)
    slots = _scope_slots(db, semester)

    sheet_ids = {s.sheet_id for s in slots if s.sheet_id}
    task_ids = {s.task_id for s in slots if s.task_id}
    sheets = {
        x.id: x for x in db.execute(
            select(ScheduleSheet).where(ScheduleSheet.id.in_(sheet_ids))
        ).scalars().all()
    } if sheet_ids else {}
    tasks = {
        x.id: x for x in db.execute(
            select(TeachingTask).where(TeachingTask.id.in_(task_ids))
        ).scalars().all()
    } if task_ids else {}
    course_ids = {t.course_id for t in tasks.values() if t.course_id}
    courses = {
        x.id: x for x in db.execute(
            select(Course).where(Course.id.in_(course_ids))
        ).scalars().all()
    } if course_ids else {}
    class_ids = {s.class_id for s in slots if s.class_id} | {
        t.class_id for t in tasks.values() if t.class_id
    } | {s.class_id for s in sheets.values() if s.class_id}
    classes = {
        x.id: x for x in db.execute(
            select(ClassRoom).where(ClassRoom.id.in_(class_ids))
        ).scalars().all()
    } if class_ids else {}
    venue_ids = {s.venue_id for s in slots if s.venue_id}
    venues = {
        x.id: x for x in db.execute(
            select(Venue).where(Venue.id.in_(venue_ids))
        ).scalars().all()
    } if venue_ids else {}
    building_ids = {v.building_id for v in venues.values() if v.building_id}
    buildings = {
        x.id: x for x in db.execute(
            select(Building).where(Building.id.in_(building_ids))
        ).scalars().all()
    } if building_ids else {}
    campus_ids = {b.campus_id for b in buildings.values() if b.campus_id}
    campuses = {
        x.id: x for x in db.execute(
            select(Campus).where(Campus.id.in_(campus_ids))
        ).scalars().all()
    } if campus_ids else {}

    teacher_ids_of = _teacher_ids_by_task(db, task_ids)
    teacher_ids = {i for ids in teacher_ids_of.values() for i in ids}
    teacher_names = {
        x.id: x.name for x in db.execute(
            select(Teacher).where(Teacher.id.in_(teacher_ids))
        ).scalars().all()
    } if teacher_ids else {}

    timeslots = get_timeslots(db)

    refs: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    unavailable: dict[int, list[dict[str, Any]]] = defaultdict(list)

    for slot in slots:
        sheet = sheets.get(slot.sheet_id)
        task = tasks.get(slot.task_id)
        course = courses.get(task.course_id) if task and task.course_id else None
        cls = classes.get(slot.class_id or (sheet.class_id if sheet else None)
                          or (task.class_id if task else None))
        venue = venues.get(slot.venue_id) if slot.venue_id else None
        building = buildings.get(venue.building_id) if venue and venue.building_id else None
        campus = campuses.get(building.campus_id) if building and building.campus_id else None
        weeks, weeks_invalid = _slot_weeks(slot, total)
        class_form_of = (
            getattr(cls, "class_form", "") or (task.class_form if task else "") or ""
        )
        names = [teacher_names.get(i, str(i)) for i in teacher_ids_of.get(slot.task_id, [])]
        day = int(slot.day_of_week or 0)
        start = int(slot.start_period or 0)
        end = int(slot.end_period or 0)
        ref = {
            "slot_id": slot.id,
            "sheet_id": slot.sheet_id,
            "sheet_name": sheet.name if sheet else "",
            "task_id": slot.task_id,
            "course_code": (course.code if course else "") or "",
            "course_name": (course.name if course else "") or "",
            "section_no": (task.section_no if task else "") or "",
            "class_id": cls.id if cls else None,
            "class_name": cls.name if cls else "",
            "class_form": class_form_of,
            "teacher_ids": teacher_ids_of.get(slot.task_id, []),
            "teacher_names": names,
            "day_of_week": day,
            "day_text": DAYS[day - 1] if 1 <= day <= 7 else f"星期{day}",
            "start_period": start,
            "end_period": end,
            "period_text": period_text(start, end),
            "weeks": weeks,
            "weeks_text": _week_ranges(weeks),
            "venue_id": slot.venue_id,
            "venue_name": venue_label(venue),
            "room_text": _room_text(slot.campus, slot.building, slot.room_name)
            if slot.room_name else "",
            "room_label": _room_label(slot.campus, slot.building, slot.room_name)
            if slot.room_name else "",
            "location_text": (
                slot.room_name or (venue.room_no if venue else "")
                or slot.class_location or ""
            ),
            "online_url": slot.online_url or "",
            "semester": slot.semester or (sheet.semester if sheet else ""),
        }
        ref["time_text"] = _time_text(ref)
        refs.append(ref)

        # ---- 单条排课自身的规则 / 数据检查 ----
        if not slot.sheet_id or sheet is None:
            items.append(_item(
                "slot_no_sheet", [ref],
                "排课记录没有归属的排课单，删除排课单时无法级联清理",
                subject=ref["course_name"],
            ))
        if sheet is not None and not (sheet.semester or "").strip():
            items.append(_item(
                "sheet_no_semester", [ref],
                f"排课单「{sheet.name}」未绑定学期，排课记录无法按学期归类",
                subject=sheet.name, key_suffix=f"sheet{sheet.id}",
            ))
        if not slot.semester:
            items.append(_item(
                "semester_mismatch", [ref],
                "排课记录未填写学期（已按排课单学期参与体检）",
                subject=ref["course_name"], key_suffix="nosemester",
            ))
        elif sheet is not None and sheet.semester and slot.semester != sheet.semester:
            items.append(_item(
                "semester_mismatch", [ref],
                f"排课记录学期「{slot.semester}」与排课单学期「{sheet.semester}」不一致",
                subject=ref["course_name"], key_suffix="sheet",
            ))
        if slot.semester and task is not None and task.semester \
                and slot.semester != task.semester:
            items.append(_item(
                "semester_mismatch", [ref],
                f"排课记录学期「{slot.semester}」与教学任务学期「{task.semester}」不一致",
                subject=ref["course_name"], key_suffix="task",
            ))
        if day not in range(1, 8) or start < 1 or end < start:
            items.append(_item(
                "period_invalid", [ref],
                f"上课时间不合法：星期 {day}、{period_text(start, end)}",
                subject=ref["course_name"],
            ))
        if weeks_invalid:
            items.append(_item(
                "weeks_invalid", [ref],
                f"周次码含非法字符：「{slot.week_pattern}」",
                subject=ref["course_name"],
            ))
        if not weeks:
            items.append(_item(
                "weeks_missing", [ref],
                "排课没有有效周次，课表不会显示该安排",
                subject=ref["course_name"],
            ))
        if weeks and max(weeks) > total:
            items.append(_item(
                "weeks_out_of_range", [ref],
                f"排课周次到第 {max(weeks)} 周，超出学期总周数（共 {total} 周）",
                subject=ref["course_name"],
            ))
        allowed = set()
        if sheet is not None and sheet.week_pattern:
            allowed = {i + 1 for i, c in enumerate(sheet.week_pattern) if c == "1"}
        if allowed:
            outside = sorted(w for w in weeks if w not in allowed)
            if outside:
                items.append(_item(
                    "intensive_out_of_range", [ref],
                    f"排课包含第 {outside[0]} 周，不在该排课单指定的排课周次内",
                    subject=ref["course_name"],
                ))
        if class_form_of == WEEKEND_FORM and 1 <= day <= 5:
            items.append(_item(
                "weekend_rule", [ref],
                f"非全日制周末班排在了{ref['day_text']}（工作日）",
                subject=ref["class_name"] or class_form_of,
            ))
        if venue is not None and venue.is_available == 0:
            unavailable[venue.id].append(ref)
        is_online = course is not None and (course.teaching_mode or "") == "线上"
        if is_online and not ref["online_url"]:
            items.append(_item(
                "online_link", [ref],
                "线上课程未填写腾讯会议等线上链接",
                subject=ref["course_name"],
            ))

    # ---- 教师时间冲突（跨班级 / 跨排课单） ----
    by_teacher: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for ref in refs:
        for tid in ref["teacher_ids"]:
            by_teacher[tid].append(ref)
    teacher_pairs: dict[tuple[int, int], dict[str, Any]] = {}
    for tid, group in by_teacher.items():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                # 同一教学任务排在同一时间是同一堂课（可能跨排课单合班），另行提示
                if a["task_id"] == b["task_id"] or not _overlap(a, b):
                    continue
                key = (min(a["slot_id"], b["slot_id"]), max(a["slot_id"], b["slot_id"]))
                teacher_pairs.setdefault(key, {"a": a, "b": b, "ids": set()})["ids"].add(tid)
    for pair in teacher_pairs.values():
        a, b = pair["a"], pair["b"]
        names = "、".join(
            teacher_names.get(i, str(i)) for i in sorted(pair["ids"])
        )
        items.append(_item(
            "teacher", [a, b],
            f"教师「{names}」在{_pair_time_text(a, b)}同时安排了"
            f"「{a['course_name']}」和「{b['course_name']}」",
            subject=names,
        ))

    # ---- 标注课程（外部导入 / 手工标注）与系统排课的教师时间冲突 ----
    marks = list(db.execute(
        select(TeacherWeekMark).where(TeacherWeekMark.semester == semester)
    ).scalars().all())
    if marks:
        mark_tids = {m.teacher_id for m in marks if m.teacher_id}
        mark_names = {
            t.id: t.name for t in db.execute(
                select(Teacher).where(Teacher.id.in_(mark_tids or {0}))
            ).scalars().all()
        }
        seen_mark_pairs: set[tuple[int, Any]] = set()
        for m in marks:
            mref = _mark_ref(m, mark_names.get(m.teacher_id, ""))
            if not mref["weeks"] or not mref["teacher_ids"]:
                continue
            for ref in refs:
                if m.teacher_id not in ref["teacher_ids"] or not _overlap(mref, ref):
                    continue
                pair_key = (m.id, ref["slot_id"])
                if pair_key in seen_mark_pairs:
                    continue
                seen_mark_pairs.add(pair_key)
                tname = mark_names.get(m.teacher_id, str(m.teacher_id))
                items.append(_item(
                    "mark_teacher", [mref, ref],
                    f"教师「{tname}」的标注课程「{mref['course_name']}」与系统排课"
                    f"「{ref['course_name']}」在{_pair_time_text(mref, ref)}冲突，"
                    "教师不能同时在两个不同的班级授课",
                    subject=tname,
                ))

    # ---- 停用教室：同一教室只报一条 ----
    for vid, group in unavailable.items():
        venue = venues.get(vid)
        vname = venue_label(venue) or str(vid)
        items.append(_item(
            "venue_unavailable", group,
            f"安排了已停用的教室「{vname}」",
            subject=vname, key_suffix=f"venue{vid}",
        ))

    # ---- 教室占用冲突（仅绑定教室资源的记录） ----
    by_venue: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for ref in refs:
        if ref["venue_id"]:
            by_venue[ref["venue_id"]].append(ref)
    for vid, group in by_venue.items():
        venue = venues.get(vid)
        vname = venue_label(venue) or str(vid)
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                # 同一任务同一时间是同一堂课（可能跨排课单合班），不计教室占用
                if a["task_id"] == b["task_id"] or not _overlap(a, b):
                    continue
                items.append(_item(
                    "venue", [a, b],
                    f"教室「{vname}」在{_pair_time_text(a, b)}被"
                    f"「{a['course_name']}」和「{b['course_name']}」同时占用",
                    subject=vname,
                ))

    # ---- 只有文字地点的排课：按文本比对，仅提醒疑似占用 ----
    by_room_text: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ref in refs:
        if ref["venue_id"] or not ref["room_text"]:
            continue
        by_room_text[ref["room_text"]].append(ref)
    for text, group in by_room_text.items():
        label = group[0]["room_label"] or text
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                if a["task_id"] == b["task_id"] or not _overlap(a, b):
                    continue
                items.append(_item(
                    "room_text", [a, b],
                    f"地点「{label}」在{_pair_time_text(a, b)}疑似被"
                    f"「{a['course_name']}」和「{b['course_name']}」同时使用"
                    "（未绑定教室资源，按文字地点比对）",
                    subject=label,
                ))

    # ---- 同一教学任务重复排课（仅同一排课单内才算错误） ----
    # 跨排课单不再提醒：同一任务同时挂在多个班级的排课单下就是合班课，属正常安排。
    by_sheet_task: dict[tuple[Any, int], list[dict[str, Any]]] = defaultdict(list)
    for ref in refs:
        if ref["task_id"]:
            by_sheet_task[(ref["sheet_id"], ref["task_id"])].append(ref)
    for group in by_sheet_task.values():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                if not _overlap(a, b):
                    continue
                items.append(_item(
                    "duplicate_task", [a, b],
                    f"同一教学任务在同一排课单内重复排课：{_time_text(a)}",
                    subject=a["course_name"] or b["course_name"],
                ))

    # ---- 合班课程时间/地点一致性 ----
    # 开课班级≥2 的任务即合班课，同一门课合开给多个班级时，各班级的上课
    # 时间（星期/节次/周次）与地点应完全相同；按班级比对排课签名，不一致即报错误。
    merged_ids = merged_task_ids(db, task_ids)
    merged_refs: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for ref in refs:
        if ref["task_id"] in merged_ids:
            merged_refs[ref["task_id"]].append(ref)

    def _merged_time_sig(r: dict[str, Any]) -> tuple:
        return (
            r["day_of_week"], r["start_period"], r["end_period"],
            tuple(sorted(r["weeks"])),
        )

    def _merged_loc_sig(r: dict[str, Any]) -> tuple:
        # 统一成字符串元组：venue_id 为 int、文本为 str，混用会在 sorted 时崩溃
        return (
            str(r["venue_id"] or ""),
            r["room_text"] or "",
            r["location_text"] or "",
        )

    for tid, group in merged_refs.items():
        by_class: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        for r in group:
            by_class[r["class_id"]].append(r)
        # 只排在一个班级时无从比对（其它班级未排课由课时提醒覆盖）
        if len(by_class) < 2:
            continue
        time_sig = {
            cid: tuple(sorted(_merged_time_sig(r) for r in rs))
            for cid, rs in by_class.items()
        }
        loc_sig = {
            cid: tuple(sorted(_merged_loc_sig(r) for r in rs))
            for cid, rs in by_class.items()
        }
        time_diff = len(set(time_sig.values())) > 1
        loc_diff = len(set(loc_sig.values())) > 1
        if not time_diff and not loc_diff:
            continue
        task = tasks.get(tid)
        course = courses.get(task.course_id) if task and task.course_id else None
        label = (task.task_name if task else "") or (course.name if course else "") or f"任务{tid}"
        class_names = "、".join(
            (classes[cid].name if classes.get(cid) else "未指定班级")
            for cid in by_class
        )
        diffs = [d for d, hit in (("上课时间", time_diff), ("上课地点", loc_diff)) if hit]
        diff_text = "与".join(diffs)
        items.append(_item(
            "merged_mismatch", group,
            f"合班课程「{label}」在多个班级的{diff_text}不一致（涉及班级：{class_names}），"
            "合班课各班级的上课时间与地点应完全相同",
            subject=label, key_suffix=f"task{tid}",
        ))

    # ---- 课时进度（只检查已有排课的任务） ----
    # 超出总课时：只按「单张排课单 + 教学任务」统计，同一张单内相同时间+周次只计一次。
    # 同一任务分到多张排课单（合班 / 多个班级）不再跨单累加，各单单独看是否排超。
    # 课时未排满：仍按任务全局（跨单去重）统计，否则拆单排课会误报「没排够」。
    hours_by_sheet_task: dict[tuple[Any, int], int] = defaultdict(int)
    hours_by_task: dict[int, int] = defaultdict(int)
    seen_sheet_sessions: set[tuple[Any, ...]] = set()
    seen_sessions: set[tuple[Any, ...]] = set()
    for slot in slots:
        weeks, _ = _slot_weeks(slot, total)
        valid_weeks = tuple(sorted(w for w in weeks if 1 <= w <= total))
        if not valid_weeks:
            continue
        hours = slot_hours(timeslots, slot) * len(valid_weeks)
        session = (
            slot.task_id, slot.day_of_week, slot.start_period,
            slot.end_period, valid_weeks,
        )
        if session not in seen_sessions:
            seen_sessions.add(session)
            hours_by_task[slot.task_id] += hours
        sheet_session = (slot.sheet_id,) + session
        if sheet_session not in seen_sheet_sessions:
            seen_sheet_sessions.add(sheet_session)
            hours_by_sheet_task[(slot.sheet_id, slot.task_id)] += hours
    task_refs: dict[int, list[dict[str, Any]]] = defaultdict(list)
    sheet_task_refs: dict[tuple[Any, int], list[dict[str, Any]]] = defaultdict(list)
    for ref in refs:
        task_refs[ref["task_id"]].append(ref)
        sheet_task_refs[(ref["sheet_id"], ref["task_id"])].append(ref)
    for tid, group in task_refs.items():
        task = tasks.get(tid)
        if task is None:
            continue
        plan = int(task.total_hours or 0)
        done = hours_by_task.get(tid, 0)
        label = task.task_name or next(
            (r["course_name"] for r in group if r["course_name"]), ""
        )
        if not teacher_ids_of.get(tid):
            items.append(_item(
                "task_no_teacher", group,
                "教学任务未设置任课老师，导出与课表都会缺少教师信息",
                subject=label, key_suffix=f"task{tid}",
            ))
        if plan <= 0:
            continue
        if done < plan:
            items.append(_item(
                "hours_under", group,
                f"已排 {done}/{plan} 课时，还差 {plan - done} 课时",
                subject=label, key_suffix=f"task{tid}",
            ))
    for (sid, tid), group in sorted(
        sheet_task_refs.items(), key=lambda kv: (kv[0][1] or 0, kv[0][0] or 0)
    ):
        task = tasks.get(tid)
        if task is None:
            continue
        plan = int(task.total_hours or 0)
        done = hours_by_sheet_task.get((sid, tid), 0)
        if plan <= 0 or done <= plan:
            continue
        label = task.task_name or next(
            (r["course_name"] for r in group if r["course_name"]), ""
        )
        sheet_name = group[0]["sheet_name"] or "未归属排课单"
        items.append(_item(
            "hours_over", group,
            f"「{sheet_name}」已排 {done} 课时，超出教学任务总课时 {plan} 课时",
            subject=label, key_suffix=f"task{tid}:sheet{sid or 0}",
        ))

    # 教室容量 / 场地类型校验已随教室类型、容量字段移除（2026-11-14）

    # ---- 班型 / 类型 / 级别筛选 ----
    def _match_class_form(item: dict[str, Any]) -> bool:
        if not class_form:
            return True
        return any(
            (ref.get("class_form") or "") == class_form for ref in item["_refs"]
        )

    scoped = [i for i in items if _match_class_form(i)]
    # 已忽略的问题（按学期 + 问题指纹匹配）不再进入体检列表，只单独计数
    scoped, ignored_count = split_ignored(db, semester, scoped)
    by_type: dict[str, int] = defaultdict(int)
    for item in scoped:
        by_type[item["type"]] += 1
    # 卡片上的「涉及」只统计真正出现在冲突项里的资源
    hit_refs = [ref for item in scoped for ref in item["_refs"]]
    summary = {
        # 列表里只剩待处理问题，error / warning 即待处理错误 / 提醒
        "error": sum(1 for i in scoped if i["severity"] == "error"),
        "warning": sum(1 for i in scoped if i["severity"] == "warning"),
        "ignored": ignored_count,
        "slot_count": len(refs),
        "sheet_count": len({s.sheet_id for s in slots if s.sheet_id}),
        "hit_slot_count": len({ref["slot_id"] for ref in hit_refs}),
        "hit_sheet_count": len({ref["sheet_id"] for ref in hit_refs if ref["sheet_id"]}),
        "task_count": len(task_refs),
        "teacher_count": len({
            tid for ref in hit_refs for tid in ref["teacher_ids"]
        }),
        "venue_count": len({ref["venue_id"] for ref in hit_refs if ref["venue_id"]}),
        "by_type": dict(by_type),
    }

    filtered = scoped
    if types:
        filtered = [i for i in filtered if i["type"] in types]
    if severity in ("error", "warning"):
        filtered = [i for i in filtered if i["severity"] == severity]

    order = {kind: idx for idx, kind in enumerate(TYPE_META)}
    filtered.sort(key=lambda i: (
        0 if i["severity"] == "error" else 1,
        order.get(i["type"], 99),
        i["slots"][0]["day_of_week"] if i["slots"] else 0,
        i["slots"][0]["start_period"] if i["slots"] else 0,
        i["key"],
    ))
    for item in filtered:
        item.pop("_refs", None)

    return {
        "semester": semester,
        "total_weeks": total,
        "summary": summary,
        "total": len(filtered),
        "items": filtered,
        "type_options": [
            {"value": k, "label": v[0], "severity": v[1]}
            for k, v in TYPE_META.items()
        ],
    }
