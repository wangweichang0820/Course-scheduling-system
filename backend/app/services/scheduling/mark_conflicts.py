"""教师周次标注（含外部课表导入）与系统教学任务排课的教师时间冲突校验。

标注原本是与排课解耦的展示色块，但业务要求「老师不能同时在两个不同的班级授课」，
因此标注 / 待导入课程与排课单之间也要做教师时间冲突校验，口径与冲突体检一致：
星期 + 节次区间 + 周次集合三段都重叠才算冲突（复用 audit 的判定函数）。

供导入预览 / 确认、标注增改、标注列表展示与学期体检共用；
只读排课数据，不写任何排课记录。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    ClassRoom,
    Course,
    ScheduleSheet,
    ScheduleSlot,
    Teacher,
    TeacherWeekMark,
    TeachingTask,
)

from .audit import (
    _overlap,
    _scope_slots,
    _slot_weeks,
    _teacher_ids_by_task,
    _time_text,
    _week_ranges,
)
from .constants import DAYS, period_text
from .semester import semester_weeks


def pattern_weeks(pattern: str) -> set[int]:
    """周次位图 -> 周次集合；非法 / 空位图返回空集（与课表显示口径一致）。"""
    pattern = (pattern or "").strip()
    if not pattern or set(pattern) - {"0", "1"}:
        return set()
    return {i + 1 for i, c in enumerate(pattern) if c == "1"}


def build_slot_refs(
    db: Session, semester: str, teacher_ids: set[int] | None = None,
) -> list[dict[str, Any]]:
    """学期排课的轻量引用（冲突判定与展示所需字段），可按教师集合预过滤。"""
    semester = (semester or "").strip()
    if not semester:
        return []
    total = semester_weeks(db, semester)
    slots = _scope_slots(db, semester)
    task_ids = {s.task_id for s in slots if s.task_id}
    tasks = {
        t.id: t for t in db.execute(
            select(TeachingTask).where(TeachingTask.id.in_(task_ids))
        ).scalars().all()
    } if task_ids else {}
    course_ids = {t.course_id for t in tasks.values() if t.course_id}
    courses = {
        c.id: c for c in db.execute(
            select(Course).where(Course.id.in_(course_ids))
        ).scalars().all()
    } if course_ids else {}
    sheet_ids = {s.sheet_id for s in slots if s.sheet_id}
    sheets = {
        x.id: x for x in db.execute(
            select(ScheduleSheet).where(ScheduleSheet.id.in_(sheet_ids))
        ).scalars().all()
    } if sheet_ids else {}
    class_ids = {s.class_id for s in slots if s.class_id} | {
        t.class_id for t in tasks.values() if t.class_id
    } | {x.class_id for x in sheets.values() if x.class_id}
    classes = {
        c.id: c for c in db.execute(
            select(ClassRoom).where(ClassRoom.id.in_(class_ids))
        ).scalars().all()
    } if class_ids else {}
    teacher_ids_of = _teacher_ids_by_task(db, task_ids)
    all_tids = {i for ids in teacher_ids_of.values() for i in ids}
    teacher_names = {
        t.id: t.name for t in db.execute(
            select(Teacher).where(Teacher.id.in_(all_tids))
        ).scalars().all()
    } if all_tids else {}

    refs: list[dict[str, Any]] = []
    for slot in slots:
        tids = teacher_ids_of.get(slot.task_id, [])
        if teacher_ids is not None and not (set(tids) & teacher_ids):
            continue
        task = tasks.get(slot.task_id)
        course = courses.get(task.course_id) if task and task.course_id else None
        sheet = sheets.get(slot.sheet_id)
        cls = classes.get(
            slot.class_id or (sheet.class_id if sheet else None)
            or (task.class_id if task else None)
        )
        weeks, _invalid = _slot_weeks(slot, total)
        day = int(slot.day_of_week or 0)
        start = int(slot.start_period or 0)
        end = int(slot.end_period or 0)
        ref = {
            "slot_id": slot.id,
            "sheet_id": slot.sheet_id,
            "sheet_name": sheet.name if sheet else "",
            "task_id": slot.task_id,
            "course_code": (course.code if course else "") or "",
            "course_name": (course.name if course else "") or (task.task_name if task else "") or "",
            "section_no": (task.section_no if task else "") or "",
            "class_name": cls.name if cls else "",
            "class_form": (getattr(cls, "class_form", "") or (task.class_form if task else "") or ""),
            "teacher_ids": tids,
            "teacher_names": [teacher_names.get(i, str(i)) for i in tids],
            "day_of_week": day,
            "day_text": DAYS[day - 1] if 1 <= day <= 7 else f"星期{day}",
            "start_period": start,
            "end_period": end,
            "period_text": period_text(start, end),
            "weeks": weeks,
            "weeks_text": _week_ranges(weeks),
            "location_text": slot.room_name or slot.class_location or "",
        }
        ref["time_text"] = _time_text(ref)
        refs.append(ref)
    return refs


def _time_conflicts(
    refs: list[dict[str, Any]], teacher_id: int,
    day: int, start: int, end: int, weeks: set[int],
) -> list[dict[str, Any]]:
    """一个待校验时段与系统排课的教师时间冲突清单。"""
    if not teacher_id or not weeks or day not in range(1, 8) or start < 1 or end < start:
        return []
    probe = {"day_of_week": day, "start_period": start, "end_period": end, "weeks": weeks}
    out: list[dict[str, Any]] = []
    for ref in refs:
        if teacher_id not in ref["teacher_ids"] or not _overlap(probe, ref):
            continue
        cls = f"（{ref['class_name']}）" if ref["class_name"] else ""
        out.append({
            "slot_id": ref["slot_id"],
            "course_name": ref["course_name"],
            "class_name": ref["class_name"],
            "time_text": ref["time_text"],
            "message": f"与系统排课「{ref['course_name']}」{cls}{ref['time_text']}冲突",
        })
    return out


def check_rows_conflicts(db: Session, rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """批量校验（导入预览 / 复核 / 确认共用）。

    rows 含 teacher_id / semester / day_of_week / start_period / end_period /
    week_pattern；返回与 rows 同序的冲突清单，缺教师 / 学期 / 周次的行返回空。
    同学期只扫一次排课，批量导入不逐行查库。
    """
    out: list[list[dict[str, Any]]] = [[] for _ in rows]
    by_semester: dict[str, list[int]] = {}
    for i, r in enumerate(rows):
        sem = str(r.get("semester") or "").strip()
        tid = int(r.get("teacher_id") or 0)
        if sem and tid:
            by_semester.setdefault(sem, []).append(i)
    for sem, idxs in by_semester.items():
        tids = {int(rows[i].get("teacher_id") or 0) for i in idxs}
        refs = build_slot_refs(db, sem, tids)
        for i in idxs:
            r = rows[i]
            out[i] = _time_conflicts(
                refs, int(r.get("teacher_id") or 0),
                int(r.get("day_of_week") or 0), int(r.get("start_period") or 0),
                int(r.get("end_period") or 0), pattern_weeks(r.get("week_pattern")),
            )
    return out


def mark_conflicts_map(
    db: Session, marks: list[TeacherWeekMark],
) -> dict[int, list[dict[str, Any]]]:
    """已落库标注 -> 冲突清单（无冲突的标注不出现在 map 里）。"""
    rows = [
        {
            "teacher_id": m.teacher_id, "semester": m.semester,
            "day_of_week": m.day_of_week, "start_period": m.start_period,
            "end_period": m.end_period, "week_pattern": m.week_pattern,
        }
        for m in marks
    ]
    lists = check_rows_conflicts(db, rows)
    return {m.id: lists[i] for i, m in enumerate(marks) if lists[i]}


def time_conflict_error(
    db: Session, teacher_id: int, semester: str,
    day: int, start: int, end: int, pattern: str,
) -> str:
    """单时段校验（标注新增 / 修改用）：有冲突返回首条说明，无冲突返回空串。"""
    refs = build_slot_refs(db, semester, {int(teacher_id)} if teacher_id else None)
    conflicts = _time_conflicts(
        refs, int(teacher_id), int(day), int(start), int(end), pattern_weeks(pattern)
    )
    return conflicts[0]["message"] if conflicts else ""