"""排课视图：按班级 / 教师 / 教室等视角返回排课，并给出排课概览。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    ClassRoom,
    ScheduleSheet,
    ScheduleSlot,
    TeachingTask,
    Venue,
)

from .conflicts import find_all_conflicts
from .constants import DAYS
from .semester import semester_weeks
from .serialize import (
    filter_tasks_by_class_form,
    preload_slots,
    serialize_slot,
    slot_class_id,
)
from .timeslots import get_timeslots, max_period
from .weeks import slot_brief, week_set

# 遮盖模式下清空的字段：保留时间位置即可，课程/教师/教室等身份信息一律隐藏
MASKED_FIELDS = (
    "task_id", "course_id", "course_name", "course_code", "teacher_id", "teacher_name",
    "teacher_names", "teacher_ids", "class_id", "class_name", "target_label", "task_name", "section_no",
    "venue_id", "venue_name", "room_name", "campus", "building",
    "class_location", "online_url", "weeks_text", "program_names", "source", "remark",
)


def _mask_slot(item: dict[str, Any]) -> None:
    for f in MASKED_FIELDS:
        item[f] = ""
    item["conflicts"] = []
    item["locked"] = 0


def get_timetable(
    db: Session,
    semester: str,
    view: str = "class",
    ref_id: int | None = None,
    mask_teacher_id: int | None = None,
    sheet_id: int | None = None,
    week: int | None = None,
    class_form: str = "",
    group_by_class: bool = False,
) -> dict[str, Any]:
    """按视角返回课表：class（班级）/ teacher（教师）/ venue（教室）/ all。

    传入 sheet_id 时只返回该排课单的排课（排课单编辑模式，其余条件忽略）。
    `mask_teacher_id` 非空时进入教师视角的只读模式：只保留该教师本人的课程详情，
    其他教师的安排仅返回时间位置（`masked=True`），供前端画成遮盖色块。
    传入 `week` 时只返回该教学周实际要上的课（周次位图不在位即不显示）。
    周次筛选只看排课的周次位图，不参考节假日校历——假期由校历自行处理
    （可能两周并成一周），否则假期那周的课会被整体屏蔽。
    传入 `class_form` 时只返回该授课形式（全日制 / 非全日制周末班 / 非全日制集中班）
    班级的排课（「我的课表」按班型筛选）。
    `group_by_class=True` 时改为按班级分组返回 `classes`（「我的课表」多班级简版列表），
    教师视角下本人没有课的班级不出现在结果里。
    """
    # 排课单编辑模式：排课单不绑定学期，只按排课单过滤，
    # 不能附加 semester 条件（否则历史排课因学期字段不一致会被漏掉）
    stmt = select(ScheduleSlot)
    if sheet_id:
        stmt = stmt.where(ScheduleSlot.sheet_id == sheet_id)
    elif semester:
        stmt = stmt.where(ScheduleSlot.semester == semester)
    slots = list(db.execute(stmt).scalars().all())
    all_slots = list(slots)  # 冲突扫描按未过滤的全量算，与视角筛选解耦
    # 只查本课表涉及的教学任务（原来是全表加载）
    task_ids = {s.task_id for s in slots if s.task_id}
    task_map = {
        t.id: t for t in db.execute(
            select(TeachingTask).where(TeachingTask.id.in_(task_ids))
        ).scalars().all()
    } if task_ids else {}
    total_weeks = semester_weeks(db, semester)
    # 先批量预取：视角筛选、冲突扫描、序列化、教师遮盖都复用同一份数据
    preload = preload_slots(db, all_slots, tasks=task_map)
    teacher_ids_by_task = {
        tid: set(ids) for tid, ids in preload.get("teacher_ids_by_task", {}).items()
    }

    def _task_of(slot: ScheduleSlot) -> TeachingTask | None:
        return task_map.get(slot.task_id)

    if view == "class" and ref_id:
        # 班级课表：以排课记录上的班级为准（历史数据回退教学任务的班级）
        slots = [s for s in slots if slot_class_id(db, s, _task_of(s)) == ref_id]
    elif view == "teacher" and ref_id and mask_teacher_id is None:
        # 管理员按教师筛选：只看该教师参与的安排（教师挂在课程上）
        # 教师本人视角（mask_teacher_id 有值）不过滤，保留全校时段用于画遮盖块
        slots = [
            s for s in slots
            if ref_id in teacher_ids_by_task.get(s.task_id, set())
        ]
    elif view == "venue" and ref_id:
        slots = [s for s in slots if s.venue_id == ref_id]

    # 授课形式过滤：只保留归属班级为该形式的排课（「我的课表」按班型筛选用）
    if class_form:
        owner_ids = {
            cid for s in slots if (cid := slot_class_id(db, s, _task_of(s)))
        }
        class_form_map = {
            c.id: (c.class_form or "")
            for c in (
                db.execute(select(ClassRoom).where(ClassRoom.id.in_(owner_ids))).scalars().all()
                if owner_ids else []
            )
        }
        slots = [
            s for s in slots
            if class_form_map.get(slot_class_id(db, s, _task_of(s))) == class_form
        ]

    # 冲突扫描复用同一批预取数据
    conflicts = find_all_conflicts(
        db, semester, sheet_id=sheet_id, slots=all_slots, tasks=task_map,
        teacher_ids_of=teacher_ids_by_task,
    )
    if week:
        # 只看周次位图：假期由校历自己处理（可能两周并成一周），不按日历屏蔽
        slots = [s for s in slots if week in week_set(slot_brief(s), total_weeks)]
    # 序列化前批量预取，避免逐条查课程 / 教师 / 教室 / 班级 / 项目
    items = [serialize_slot(db, s, conflicts, preload) for s in slots]

    # 分组用的班级归属要在遮盖前记下来：masked 记录的 class_id 会被清空，
    # 且后面 items 会排序、slots 不排序，靠下标配对会串位。
    if group_by_class:
        for item, slot in zip(items, slots):
            item["_class_id"] = slot_class_id(db, slot, _task_of(slot)) or 0

    if mask_teacher_id is not None:
        for item, slot in zip(items, slots):
            own = mask_teacher_id in teacher_ids_by_task.get(slot.task_id, set())
            item["own"] = own
            item["masked"] = not own
            if not own:
                _mask_slot(item)

    items.sort(key=lambda x: (x["day_of_week"], x["start_period"]))
    result = {
        "semester": semester,
        "view": view,
        "ref_id": ref_id,
        "week": week,
        "items": items,
        "timeslots": get_timeslots(db),
        "days": DAYS,
        "total_weeks": total_weeks,
        "conflict_count": sum(1 for v in conflicts.values() if v),
    }
    if group_by_class:
        result["classes"] = _classes_grouped(db, items, mask_teacher_id)
        result.pop("items", None)
    return result


def _classes_grouped(
    db: Session,
    items: list[dict[str, Any]],
    mask_teacher_id: int | None,
) -> list[dict[str, Any]]:
    """按归属班级分组（班级在序列化时按 `_class_id` 记好，历史数据回退教学任务的班级）。

    教师视角（`mask_teacher_id`）下，本人一节未排的班级直接剔除：
    否则页面上会出现一整张全是遮盖色块的课表，没有信息量。
    """
    groups: dict[int, list[dict[str, Any]]] = {}
    for item in items:
        groups.setdefault(item.pop("_class_id", 0) or 0, []).append(item)

    rooms = {
        c.id: c
        for c in (
            db.execute(select(ClassRoom).where(ClassRoom.id.in_(set(groups)))).scalars().all()
            if groups else []
        )
    }
    classes: list[dict[str, Any]] = []
    for cid, group_items in groups.items():
        own_count = sum(1 for it in group_items if not it.get("masked"))
        if mask_teacher_id is not None and not own_count:
            continue
        room = rooms.get(cid)
        label = ("-".join(x for x in ((room.grade, room.study_mode, room.name) if room else ()) if x)
                 or "未归属班级")
        classes.append({
            "class_id": cid or None,
            "class_label": label,
            "class_name": room.name if room else "",
            "class_form": (room.class_form or "") if room else "",
            "student_count": (room.student_count or 0) if room else 0,
            "own_count": own_count,
            "session_count": len(group_items),
            "items": group_items,
        })
    # 按班级模块的 id 顺序展示（与「班级」列表一致）；旧逻辑按名称 Unicode 排，
    # 会让「工业工程管理」排到「工程管理」前面（「业」的码点小于「程」）
    classes.sort(key=lambda x: x["class_id"] or 0)
    return classes


def get_overview(db: Session, semester: str, sheet_id: int | None = None) -> dict[str, Any]:
    """排课概览：任务进度、教室利用率、冲突数。

    传入 sheet_id 时只统计该排课单的范围（排课单编辑页的统计卡片）。
    """
    task_stmt = select(TeachingTask).where(TeachingTask.semester == semester)
    tasks = list(db.execute(task_stmt).scalars().all())
    slot_stmt = select(ScheduleSlot).where(ScheduleSlot.semester == semester)
    if sheet_id:
        slot_stmt = slot_stmt.where(ScheduleSlot.sheet_id == sheet_id)
        slots = list(db.execute(slot_stmt).scalars().all())
        # 与教学任务列表同口径：该排课单班级可排的任务 + 该排课单上已有排课的任务
        sheet = db.get(ScheduleSheet, sheet_id)
        scoped = {
            t.id for t in filter_tasks_by_class_form(
                db, tasks, sheet.class_id if sheet else None
            )
        }
        scoped |= {s.task_id for s in slots}
        tasks = [t for t in tasks if t.id in scoped]
    else:
        slots = list(db.execute(slot_stmt).scalars().all())
    # 冲突扫描复用已查出的排课；补上可能被任务筛选排除的任务（排课单不绑学期）
    conflict_tasks = {t.id: t for t in tasks}
    missing_task_ids = {s.task_id for s in slots if s.task_id} - set(conflict_tasks)
    if missing_task_ids:
        for t in db.execute(
            select(TeachingTask).where(TeachingTask.id.in_(missing_task_ids))
        ).scalars().all():
            conflict_tasks[t.id] = t
    conflicts = find_all_conflicts(
        db, semester, sheet_id=sheet_id, slots=slots, tasks=conflict_tasks
    )

    venues = db.execute(select(Venue).where(Venue.is_available == 1)).scalars().all()
    total_cells = len(venues) * 5 * max_period(db)
    used_cells = len({(s.day_of_week, s.start_period, s.venue_id) for s in slots if s.venue_id})

    return {
        "semester": semester,
        "task_total": len(tasks),
        "task_done": sum(1 for t in tasks if t.status == "已排完"),
        "task_partial": sum(1 for t in tasks if t.status == "部分已排"),
        "task_pending": sum(1 for t in tasks if t.status in ("待排", None, "")),
        "slot_total": len(slots),
        "conflict_count": sum(1 for v in conflicts.values() if v),
        "venue_total": len(venues),
        "venue_usage": round(used_cells / total_cells * 100, 1) if total_cells else 0.0,
    }
