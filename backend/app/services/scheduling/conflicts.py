"""排课冲突检测：硬冲突（教师 / 班级 / 教室）。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    ScheduleSlot,
    TeachingTask,
    TeachingTaskTeacher,
)

from .constants import CONFLICT_LABEL
from .semester import semester_weeks
from .serialize import task_teacher_ids
from .weeks import slot_brief, time_overlap, with_weeks


def _task_refs(db: Session, task_id: int | None, class_id: int | None = None) -> dict[str, Any]:
    """排课占用的资源：教师集合 / 班级 / 课程（教师以课程上的任课老师为准）。

    班级优先取排课记录上的 class_id，为空时回退教学任务上的班级（历史数据）。
    """
    if not task_id:
        return {"teacher_ids": set(), "class_id": class_id, "course_id": None}
    t = db.get(TeachingTask, task_id)
    if not t:
        return {"teacher_ids": set(), "class_id": class_id, "course_id": None}
    return {
        "teacher_ids": set(task_teacher_ids(db, t)),
        "class_id": class_id or t.class_id,
        "course_id": t.course_id,
    }


def _mk_conflict(kind: str, o: ScheduleSlot, other: dict, msg: str) -> dict[str, Any]:
    return {
        "type": kind,
        "label": CONFLICT_LABEL.get(kind, kind),
        "message": msg,
        "slot_id": o.id,
        "day_of_week": o.day_of_week,
        "start_period": o.start_period,
        "end_period": o.end_period,
        "task_id": o.task_id,
        "course_id": other.get("course_id"),
    }


def detect_conflicts(
    db: Session,
    candidate: dict[str, Any],
    semester: str = "",
    exclude_id: int | None = None,
) -> list[dict[str, Any]]:
    """检测一条排课安排与已有安排的硬冲突。

    candidate 需要包含：day_of_week / start_period / end_period / start_week /
    end_week / week_type / task_id / venue_id。
    """
    candidate.setdefault("start_week", 1)
    candidate.setdefault("end_week", 16)
    candidate.setdefault("week_type", "全部")
    candidate.setdefault("week_pattern", "")

    total = semester_weeks(db, semester)
    own = _task_refs(db, candidate.get("task_id"), candidate.get("class_id"))
    stmt = select(ScheduleSlot)
    if semester:
        stmt = stmt.where(ScheduleSlot.semester == semester)
    # 排课单编辑模式：只与同一张排课单内的安排判冲突（跨单重叠不算）
    if candidate.get("sheet_id"):
        stmt = stmt.where(ScheduleSlot.sheet_id == candidate["sheet_id"])
    existing = db.execute(stmt).scalars().all()
    cand = with_weeks(candidate, total)

    conflicts: list[dict[str, Any]] = []
    for o in existing:
        if exclude_id and o.id == exclude_id:
            continue
        other_brief = with_weeks(slot_brief(o), total)
        if not time_overlap(cand, other_brief):
            continue
        other = _task_refs(db, o.task_id, getattr(o, "class_id", None))

        # 1) 同一教师不能同时上两门课
        if own["teacher_ids"] & other["teacher_ids"]:
            conflicts.append(_mk_conflict("teacher", o, other, "教师在同一时间已有课程"))
        # 2) 同一教室不能同时被占用（不同教室可并行开多门课，故只卡教室）
        #    注：同一班级同一时间多门课是业务允许的（学生按兴趣选课），不再判为冲突
        if candidate.get("venue_id") and candidate["venue_id"] == o.venue_id:
            conflicts.append(_mk_conflict("venue", o, other, "该教室同一时间已被占用"))
    return conflicts


def find_all_conflicts(
    db: Session, semester: str, sheet_id: int | None = None,
    slots: list[ScheduleSlot] | None = None,
    tasks: dict[int, TeachingTask] | None = None,
    teacher_ids_of: dict[int, set[int]] | None = None,
) -> dict[int, list[dict[str, Any]]]:
    """扫描排课结果中的两两冲突，返回 {slot_id: 冲突列表}。

    semester 传空表示不限学期（排课单不绑定学期，按班级挑任务时用）；
    传入 sheet_id 时只扫描该排课单（编辑单张排课单时，跨单重叠不算冲突）。
    slots / tasks / teacher_ids_of 可传入调用方已查好的数据（如课表查询
    刚查过同一批），避免重复查询。
    """
    if slots is None:
        stmt = select(ScheduleSlot)
        if semester:
            stmt = stmt.where(ScheduleSlot.semester == semester)
        if sheet_id:
            stmt = stmt.where(ScheduleSlot.sheet_id == sheet_id)
        slots = db.execute(stmt).scalars().all()
    total = semester_weeks(db, semester)
    briefs = [with_weeks(slot_brief(s), total) for s in slots]
    if teacher_ids_of is None:
        if tasks is None:
            task_ids = {s.task_id for s in slots if s.task_id}
            tasks = {
                t.id: t for t in db.execute(
                    select(TeachingTask).where(TeachingTask.id.in_(task_ids))
                ).scalars().all()
            } if task_ids else {}
        # 任课教师 id：任课老师1/2 是列（无需查询），旧关联表批量查一次
        teacher_ids_of = {}
        for tid, t in tasks.items():
            ids: set[int] = set()
            if t.teacher_id:
                ids.add(t.teacher_id)
            t2 = getattr(t, "teacher2_id", None)
            if t2:
                ids.add(t2)
            teacher_ids_of[tid] = ids
        if tasks:
            for link in db.execute(
                select(TeachingTaskTeacher).where(
                    TeachingTaskTeacher.task_id.in_(list(tasks.keys()))
                )
            ).scalars().all():
                if link.teacher_id:
                    teacher_ids_of.setdefault(link.task_id, set()).add(link.teacher_id)
    # 调用方传入的可能是 list 值（如序列化预取），统一成 set 以便求交集
    if teacher_ids_of:
        teacher_ids_of = {k: set(v) for k, v in teacher_ids_of.items()}
    else:
        teacher_ids_of = {}
    result: dict[int, list[dict[str, Any]]] = {}
    for i in range(len(slots)):
        a = slots[i]
        for j in range(i + 1, len(slots)):
            b = slots[j]
            if not time_overlap(briefs[i], briefs[j]):
                continue
            ta_ids = teacher_ids_of.get(a.task_id) or set()
            tb_ids = teacher_ids_of.get(b.task_id) or set()
            pairs: list[tuple[str, str]] = []
            if ta_ids & tb_ids:
                pairs.append(("teacher", "同一教师同时上课"))
            if a.venue_id and a.venue_id == b.venue_id:
                pairs.append(("venue", "同一教室被重复占用"))
            # 同一班级同一时间多门课属业务允许（学生按兴趣选课），不判冲突
            for kind, msg in pairs:
                result.setdefault(a.id, []).append(
                    {"type": kind, "label": CONFLICT_LABEL.get(kind, kind), "message": msg, "with_slot_id": b.id}
                )
                result.setdefault(b.id, []).append(
                    {"type": kind, "label": CONFLICT_LABEL.get(kind, kind), "message": msg, "with_slot_id": a.id}
                )
    return result
