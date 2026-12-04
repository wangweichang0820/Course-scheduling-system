"""教师维度的课表聚合：管理员「教师课表」页与批量导出的数据源。

与 `get_timetable(view="teacher")` 的区别在于「一次算完所有老师」：
逐位教师调用课表接口会把冲突体检重复跑 N 遍，批量视图既不需要体检结果，
也不该付这个代价。所以这里只扫一次本学期排课，按参与教师分桶后直接返回。

返回的每条排课沿用 `serialize_slot` 的字段口径（含 week_pattern 位图），
前端简表 / 逐周视图 / 导出都能直接复用。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ClassRoom, ScheduleSlot, Teacher, TeacherWeekMark, TeachingTask

from .semester import semester_weeks
from .serialize import preload_slots, serialize_slot, slot_class_id
from .timeslots import get_timeslots
from .constants import DAYS


def _teacher_no_key(no: Any) -> tuple[int, int, str]:
    """工号排序键：纯数字按数值比较（避免 '9948' 排在 '10014' 后），非数字按文本，空号在最后。"""
    text = str(no or "").strip()
    if text.isdigit():
        return (0, int(text), "")
    if text:
        return (1, 0, text)
    return (2, 0, "")


def teacher_timetables(
    db: Session,
    semester: str,
    teacher_ids: list[int] | None = None,
    class_form: str = "",
) -> dict[str, Any]:
    """按教师分组返回该学期课表。

    `teacher_ids` 为空时返回「本学期有排课的全部教师」；指定后即使某位老师本学期
    一节未排也照样返回（items 为空），页面上好确认「这位老师确实没课」。
    `class_form` 只按班级班型过滤（与课表查询口径一致）。
    """
    semester = (semester or "").strip()
    slots = list(db.execute(
        select(ScheduleSlot).where(ScheduleSlot.semester == semester)
    ).scalars().all())

    task_ids = {s.task_id for s in slots if s.task_id}
    task_map = {
        t.id: t for t in db.execute(
            select(TeachingTask).where(TeachingTask.id.in_(task_ids))
        ).scalars().all()
    } if task_ids else {}

    if class_form:
        owner_ids = {
            cid for s in slots if (cid := slot_class_id(db, s, task_map.get(s.task_id)))
        }
        form_map = {
            c.id: (c.class_form or "")
            for c in (
                db.execute(select(ClassRoom).where(ClassRoom.id.in_(owner_ids))).scalars().all()
                if owner_ids else []
            )
        }
        slots = [
            s for s in slots
            if form_map.get(slot_class_id(db, s, task_map.get(s.task_id))) == class_form
        ]

    preload = preload_slots(db, slots, tasks=task_map)
    teacher_ids_by_task = {
        tid: set(ids) for tid, ids in preload.get("teacher_ids_by_task", {}).items()
    }
    wanted = {int(x) for x in (teacher_ids or []) if x}

    owner_ids = {
        cid for s in slots if (cid := slot_class_id(db, s, task_map.get(s.task_id)))
    }
    rooms = {
        c.id: c
        for c in (
            db.execute(select(ClassRoom).where(ClassRoom.id.in_(owner_ids))).scalars().all()
            if owner_ids else []
        )
    }

    grouped: dict[int, list[dict[str, Any]]] = {}
    per_class: dict[int, dict[int, dict[str, Any]]] = {}
    for slot in slots:
        item = serialize_slot(db, slot, None, preload)
        cid = slot_class_id(db, slot, task_map.get(slot.task_id)) or 0
        for tid in teacher_ids_by_task.get(slot.task_id, set()):
            if wanted and tid not in wanted:
                continue
            grouped.setdefault(tid, []).append(item)
            room = rooms.get(cid)
            entry = per_class.setdefault(tid, {}).setdefault(cid, {
                "class_id": cid or None,
                "class_label": ("-".join(x for x in ((room.grade, room.study_mode, room.name)
                                                     if room else ()) if x) or "未归属班级"),
                "class_form": (room.class_form or "") if room else "",
                "session_count": 0,
            })
            entry["session_count"] += 1

    # 指定了老师但没排课的，也要出现在结果里（空卡片）；
    # 只有外部导入标注、没有本校排课的老师同样要出卡片（班型筛选时除外，他们无班型归属）
    mark_tids = set(db.execute(
        select(TeacherWeekMark.teacher_id).where(TeacherWeekMark.semester == semester)
    ).scalars().all()) if not class_form else set()
    if wanted:
        mark_tids &= wanted
    ids_needed = set(grouped) | wanted | mark_tids
    teacher_rows = {
        t.id: t
        for t in db.execute(
            select(Teacher).where(Teacher.id.in_(ids_needed or {0}))
        ).scalars().all()
    }
    out: list[dict[str, Any]] = []
    # 顺序按「工号」而非教师 id：页面卡片、批量导出 zip 都跟这个顺序走
    for tid in sorted(ids_needed, key=lambda x: (
        _teacher_no_key(getattr(teacher_rows.get(x), "teacher_no", "")), x
    )):
        teacher = teacher_rows.get(tid)
        if teacher is None:
            continue
        items = sorted(grouped.get(tid, []), key=lambda x: (x["day_of_week"], x["start_period"]))
        classes = sorted(
            per_class.get(tid, {}).values(),
            key=lambda c: (c["class_id"] is None, c["class_id"] or 0),
        )
        out.append({
            "teacher_id": tid,
            "teacher_name": teacher.name,
            "teacher_no": teacher.teacher_no,
            "title": teacher.title or "",
            "department": teacher.department or "",
            "session_count": len(items),
            "class_count": len([c for c in classes if c["class_id"]]),
            "classes": classes,
            "items": items,
        })

    return {
        "semester": semester,
        "class_form": class_form,
        "days": DAYS,
        "timeslots": get_timeslots(db),
        "total_weeks": semester_weeks(db, semester),
        "teachers": out,
    }
