"""教学任务排课进度：已排次数 / 课时统计与状态刷新。

排课单页、班级排课页、排课记录保存后都需要同一套口径：按排课记录累计
次数与课时。这里集中实现，避免各处重复写「× 周数」的换算。
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ScheduleSlot, TeachingTask

from .serialize import slot_class_id
from .timeslots import get_timeslots, slot_hours
from .weeks import slot_week_count


def count_progress(
    db: Session,
    task_ids: set[int] | list[int],
    *,
    semester: str = "",
    sheet_id: int | None = None,
    class_id: int | None = None,
    tasks: dict[int, TeachingTask] | None = None,
) -> tuple[dict[int, int], dict[int, int]]:
    """统计各教学任务的已排次数与已排课时。

    class_id 非空时只统计归属该班级的排课（同一门课排给多个班级时，
    每个班级各自计算进度）。tasks 可传入调用方已查好的任务，避免回退查库。
    """
    ids = {int(i) for i in task_ids if i}
    sessions: dict[int, int] = defaultdict(int)
    periods: dict[int, int] = defaultdict(int)
    if not ids:
        return {}, {}

    stmt = select(ScheduleSlot).where(ScheduleSlot.task_id.in_(ids))
    if semester:
        stmt = stmt.where(ScheduleSlot.semester == semester)
    if sheet_id:
        stmt = stmt.where(ScheduleSlot.sheet_id == sheet_id)
    timeslots = get_timeslots(db)
    for slot in db.execute(stmt).scalars().all():
        if class_id:
            task = (tasks or {}).get(slot.task_id)
            if slot_class_id(db, slot, task) != class_id:
                continue
        sessions[slot.task_id] += 1
        periods[slot.task_id] += slot_hours(timeslots, slot) * slot_week_count(slot)
    return dict(sessions), dict(periods)


def apply_progress(
    items: list[dict[str, Any]],
    sessions: dict[int, int],
    periods: dict[int, int],
    *,
    with_status: bool = False,
) -> None:
    """把进度写回序列化后的教学任务列表（原地修改）。"""
    for item in items:
        done = sessions.get(item["id"], 0)
        item["scheduled_sessions"] = done
        item["scheduled_periods"] = periods.get(item["id"], 0)
        if with_status:
            plan = item.get("planned_sessions") or 0
            item["status"] = task_status(plan, done)


def task_status(plan: int, done: int) -> str:
    if plan and done >= plan:
        return "已排完"
    return "部分已排" if done else "待排"


def refresh_task_statuses(db: Session, task_ids: set[int] | list[int], *, commit: bool = True) -> None:
    """按实际排课数重算教学任务状态（一次聚合查询，避免逐任务 count）。"""
    ids = {int(i) for i in task_ids if i}
    if not ids:
        return
    counts = dict(
        db.execute(
            select(ScheduleSlot.task_id, func.count())
            .where(ScheduleSlot.task_id.in_(ids))
            .group_by(ScheduleSlot.task_id)
        ).all()
    )
    tasks = db.execute(select(TeachingTask).where(TeachingTask.id.in_(ids))).scalars().all()
    for task in tasks:
        task.status = task_status(task.sessions_per_week or 0, counts.get(task.id, 0))
    if commit:
        db.commit()
