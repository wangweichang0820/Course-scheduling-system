"""排课保存的核心操作：候选排课归一化与周课表批量保存。

从 `api/scheduling/slots.py` 抽出，API 层只负责鉴权、参数模型与错误转换。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Course,
    ClassRoom,
    ScheduleSheet,
    ScheduleSheetTask,
    ScheduleSlot,
    ScheduleTimeProfile,
    Teacher,
    TeachingTask,
    Venue,
)
from app.services.scheduling.constants import DAYS, period_text
from app.services.scheduling.progress import refresh_task_statuses
from app.services.scheduling.serialize import (
    merged_task_ids,
    preload_slots,
    serialize_slot,
    teacher_ids_map,
    venue_label,
)
from app.services.scheduling.semester import semester_weeks
from app.services.scheduling.timeslots import get_timeslots, slot_hours
from app.services.scheduling.weeks import (
    normalize_slot_weeks,
    pattern_from_range,
    slot_week_count,
    time_overlap,
    weeks_from_pattern,
    with_weeks,
)
from app.services.sheets import sheet_of, touch

# 只用于请求校验、不写入排课记录的字段
NON_COLUMN_KEYS = ("force", "exclude_id")


def conflict_text(conflicts: list[dict]) -> str:
    lines = []
    for c in conflicts[:5]:
        lines.append(
            f"{c['label']}：{c['message']}"
            f"（周{c['day_of_week']} {period_text(c['start_period'], c['end_period'])}）"
        )
    return "；".join(lines)


def normalized_candidate(
    db: Session, payload: Any, task: TeachingTask, semester: str
) -> dict:
    """把提交数据整理成可直接写库 / 判冲突的候选排课。"""
    cand = payload.model_dump() if hasattr(payload, "model_dump") else dict(payload)
    cand["semester"] = semester
    cand["class_id"] = cand.get("class_id") or task.class_id
    return normalize_slot_weeks(cand, semester_weeks(db, semester))


def _brief(
    day: int, start: int, end: int, pattern: str, total: int,
    start_week: int = 1, end_week: int = 0, week_type: str = "全部",
) -> dict:
    return with_weeks({
        "day_of_week": day,
        "start_period": start,
        "end_period": end or start,
        "start_week": start_week,
        "end_week": end_week,
        "week_type": week_type,
        "week_pattern": pattern or "",
    }, total)


def _effective_pattern(item: Any, task: TeachingTask | None, concentrated: bool, total: int) -> str:
    """新增排课最终生效的周次位图：集中班只认提交值，普通班沿用任务周次。"""
    if concentrated:
        return item.week_pattern or ""
    pattern = item.week_pattern or (task.week_pattern if task else "") or ""
    return pattern or pattern_from_range(1, total, total=total)


def _same_time(a_task: int, a: dict, b_task: int, b: dict) -> bool:
    return a_task == b_task and time_overlap(a, b)


def _slot_signature(s: ScheduleSlot) -> tuple:
    """排课的「时间+地点」签名：合班镜像时判断目标锁定记录是否已与源一致。"""
    return (
        s.day_of_week, s.start_period, s.end_period,
        (s.week_pattern or "").strip(),
        s.venue_id, (s.room_name or ""), (s.class_location or ""),
    )


def sync_merged_task(
    db: Session, task_id: int, source_sheet_id: int | None, semester: str
) -> dict:
    """把合班任务在源排课单的排课镜像到同学期其它已选该任务的排课单。

    合班课（开课班级≥2）各班级上课时间/地点应一致：以源单该任务的排课为准，
    删除目标单该任务的「非锁定」记录后克隆源单排课；目标单已锁定记录保留不动，
    与源单签名相同的锁定记录不再重复克隆。返回同步到的排课单数 / 班级数。
    调用方需在源单排课 flush 之后、commit 之前调用，保证同一事务原子提交。
    """
    empty = {"sheets": 0, "classes": 0, "sheet_ids": []}
    if not source_sheet_id or task_id not in merged_task_ids(db, [task_id]):
        return empty
    source_slots = db.execute(
        select(ScheduleSlot).where(
            ScheduleSlot.task_id == task_id,
            ScheduleSlot.sheet_id == source_sheet_id,
        )
    ).scalars().all()
    target_ids = db.execute(
        select(ScheduleSheetTask.sheet_id)
        .join(ScheduleSheet, ScheduleSheet.id == ScheduleSheetTask.sheet_id)
        .where(
            ScheduleSheetTask.task_id == task_id,
            ScheduleSheetTask.sheet_id != source_sheet_id,
            ScheduleSheet.semester == semester,
        )
    ).scalars().all()
    if not target_ids:
        return empty
    targets = db.execute(
        select(ScheduleSheet).where(ScheduleSheet.id.in_(target_ids))
    ).scalars().all()
    synced_sheets = 0
    synced_sheet_ids: set[int] = set()
    synced_classes: set[int] = set()
    for sheet in targets:
        existing = db.execute(
            select(ScheduleSlot).where(
                ScheduleSlot.task_id == task_id,
                ScheduleSlot.sheet_id == sheet.id,
            )
        ).scalars().all()
        locked_sigs = {_slot_signature(s) for s in existing if s.locked}
        changed = False
        for s in existing:
            if not s.locked:
                db.delete(s)
                changed = True
        for src in source_slots:
            if _slot_signature(src) in locked_sigs:
                continue
            db.add(ScheduleSlot(
                task_id=task_id,
                sheet_id=sheet.id,
                class_id=sheet.class_id,
                semester=semester or src.semester,
                day_of_week=src.day_of_week,
                start_period=src.start_period,
                end_period=src.end_period,
                venue_id=src.venue_id,
                start_week=src.start_week,
                end_week=src.end_week,
                week_type=src.week_type,
                week_pattern=src.week_pattern,
                online_url=src.online_url,
                campus=src.campus,
                building=src.building,
                room_name=src.room_name,
                class_location=src.class_location,
                source="manual",
                locked=0,
            ))
            changed = True
        if changed:
            touch(db, sheet.id)
            synced_sheets += 1
            synced_sheet_ids.add(sheet.id)
            if sheet.class_id:
                synced_classes.add(sheet.class_id)
    return {
        "sheets": synced_sheets,
        "classes": len(synced_classes),
        "sheet_ids": sorted(synced_sheet_ids),
    }


def _check_time_profile(
    db: Session, sheet: ScheduleSheet | None, items: list[Any]
) -> None:
    """排课时段必须落在班级关联的时间模板允许范围内。

    班级未关联时间模板时跳过校验（兼容老数据）。
    """
    if sheet is None or not sheet.class_id:
        return
    cls = db.get(ClassRoom, sheet.class_id)
    if cls is None or not cls.time_profile_id:
        return
    profile = db.get(ScheduleTimeProfile, cls.time_profile_id)
    if profile is None:
        return
    allowed_days = set(int(d) for d in (profile.allowed_weekdays or []))
    allowed_ranges = [
        (int(r[0]), int(r[1])) for r in (profile.allowed_slot_ranges or [])
    ]
    if not allowed_days and not allowed_ranges:
        return
    for item in items:
        dow = int(item.day_of_week)
        sp = int(item.start_period)
        ep = int(item.end_period or item.start_period)
        if allowed_days and dow not in allowed_days:
            day_name = DAYS[dow - 1] if 1 <= dow <= 7 else f"周{dow}"
            raise ValueError(
                f"超出时间模板限制：{profile.name} 不允许在{day_name}排课"
                f"（允许星期：{sorted(allowed_days)}）"
            )
        if allowed_ranges:
            in_range = any(start <= sp and ep <= end for start, end in allowed_ranges)
            if not in_range:
                raise ValueError(
                    f"超出时间模板限制：{profile.name} 不允许在第{sp}-{ep}节排课"
                    f"（允许节次：{allowed_ranges}）"
                )


def save_slot_batch(db: Session, payload: Any) -> dict:
    """周课表一次性保存：按提交的清单删除 + 新增。

    周课表编辑是「先在网格上摆好再一次性保存」，因此不做完整的冲突校验，
    但会拦截同一教学任务重复排课、超出总课时与教室硬冲突。
    错误以 ValueError 抛出，由 API 层转成 400。
    """
    sheet = sheet_of(db, payload.sheet_id) if payload.sheet_id else None
    # 排课记录按学期查询课表，必须继承排课单（或教学任务）的学期，不能留空
    semester = (sheet.semester or "") if sheet else ""
    total = semester_weeks(db, semester)
    # 集中班：周次由排课单指定，新增排课必须落在指定周次内
    concentrated = bool(sheet is not None and (sheet.week_pattern or ""))
    sheet_weeks = set(weeks_from_pattern(sheet.week_pattern)) if concentrated else set()

    if concentrated:
        for item in payload.create:
            weeks = weeks_from_pattern(item.week_pattern or "")
            if not weeks:
                raise ValueError("集中班排课必须指定周次，请重新进入排课页操作")
            outside = [w for w in weeks if w not in sheet_weeks]
            if outside:
                raise ValueError(
                    f"排课周次（第 {min(outside)} 周）不在该排课单指定的排课周次内"
                )

    # 时间模板校验：排课时段必须落在班级关联的时间模板允许范围内
    _check_time_profile(db, sheet, payload.create)

    task_ids = {item.task_id for item in payload.create}
    tasks = {
        t.id: t for t in db.execute(
            select(TeachingTask).where(TeachingTask.id.in_(task_ids))
        ).scalars().all()
    } if task_ids else {}
    missing = sorted(tid for tid in task_ids if tid not in tasks)
    if missing:
        raise ValueError(f"教学任务不存在：{missing[0]}")

    removed = 0
    deleted_task_ids: set[int] = set()
    if payload.delete_ids:
        rows = db.execute(
            select(ScheduleSlot).where(ScheduleSlot.id.in_(payload.delete_ids))
        ).scalars().all()
        for r in rows:
            # 不接受跨排课单删除，避免误删别的班级的课表
            if payload.sheet_id and r.sheet_id != payload.sheet_id:
                continue
            deleted_task_ids.add(r.task_id)
            db.delete(r)
            removed += 1

    deleting_ids = set(payload.delete_ids or [])
    existing_slots: list[ScheduleSlot] = []
    if payload.sheet_id:
        existing_slots = db.execute(
            select(ScheduleSlot).where(ScheduleSlot.sheet_id == payload.sheet_id)
        ).scalars().all()
    existing_slots = [s for s in existing_slots if s.id not in deleting_ids]
    existing_briefs = [
        (s.task_id, _brief(
            s.day_of_week, s.start_period, s.end_period, s.week_pattern, total,
            s.start_week, s.end_week, s.week_type,
        ))
        for s in existing_slots
    ]
    incoming: list[tuple[Any, dict]] = []
    for item in payload.create:
        task = tasks.get(item.task_id)
        pattern = _effective_pattern(item, task, concentrated, total)
        incoming.append((item, _brief(
            item.day_of_week, item.start_period, item.end_period, pattern, total,
        )))

    def _duplicate(item: Any) -> ValueError:
        return ValueError(
            f"同一教学任务不能在同一时间重复排课"
            f"（周{item.day_of_week} 第{item.start_period}节）"
        )

    # 同一教学任务不能在时间/周次重叠的时段重复排（不同任务可同时段并存）
    for item, brief in incoming:
        for other_task, other_brief in existing_briefs:
            if _same_time(item.task_id, brief, other_task, other_brief):
                raise _duplicate(item)
    for i in range(len(incoming)):
        item, brief = incoming[i]
        for j in range(i + 1, len(incoming)):
            other, other_brief = incoming[j]
            if _same_time(item.task_id, brief, other.task_id, other_brief):
                raise _duplicate(item)

    merged_sync = {"sheets": 0, "classes": 0, "sheet_ids": []}
    try:
        _check_total_hours(db, payload, tasks, existing_slots, incoming)
        _check_teacher_and_venue_conflicts(
            db, payload, tasks, existing_slots, existing_briefs, incoming
        )

        created: list[ScheduleSlot] = []
        for item, _ in incoming:
            task = tasks[item.task_id]
            pattern = _effective_pattern(item, task, concentrated, total)
            cand = normalized_candidate(
                db,
                {
                    "task_id": item.task_id,
                    "class_id": payload.class_id,
                    "sheet_id": payload.sheet_id,
                    "day_of_week": item.day_of_week,
                    "start_period": item.start_period,
                    "end_period": item.end_period,
                    "week_pattern": pattern,
                    "venue_id": item.venue_id,
                    "campus": item.campus,
                    "building": item.building,
                    "room_name": item.room_name,
                    "class_location": item.class_location,
                    # 记录来源（manual 手动 / auto 自动排课）
                    "source": getattr(item, "source", "") or "manual",
                    # 移动已保存记录时前端透传的原有字段，新增时均为默认值
                    "locked": item.locked,
                    "remark": item.remark,
                    "online_url": item.online_url,
                },
                task,
                semester or task.semester,
            )
            slot = ScheduleSlot(**{k: v for k, v in cand.items() if k not in NON_COLUMN_KEYS})
            db.add(slot)
            created.append(slot)

        db.flush()
        created_ids = [s.id for s in created]
        # 合班任务：把本单排课镜像到其它合班排课单（一处调整同步到所有开课班级）
        merged_sheet_ids: set[int] = set()
        for tid in sorted(task_ids | deleted_task_ids):
            r = sync_merged_task(db, tid, payload.sheet_id, semester)
            merged_sync["sheets"] += r["sheets"]
            merged_sync["classes"] += r["classes"]
            merged_sheet_ids.update(r["sheet_ids"])
        merged_sync["sheet_ids"] = sorted(merged_sheet_ids)
        touch(db, payload.sheet_id)
        db.commit()
    except ValueError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    refresh_task_statuses(db, task_ids | deleted_task_ids)

    # 提交后对象已过期，一次性重新载入再序列化，避免逐条刷新
    created = list(
        db.execute(
            select(ScheduleSlot).where(ScheduleSlot.id.in_(created_ids))
        ).scalars().all()
    ) if created_ids else []
    preload = preload_slots(db, created)
    return {
        "deleted": removed,
        "created": len(created),
        "merged_sync": merged_sync,
        "items": [serialize_slot(db, s, preload=preload) for s in created],
    }


def _check_total_hours(
    db: Session, payload: Any, tasks: dict[int, TeachingTask],
    existing_slots: list[ScheduleSlot], incoming: list[tuple[Any, dict]],
) -> None:
    """已排课时超过教学任务总学时则拒绝（前端二次确认后可用 allow_over_hours 放行）。"""
    if not payload.create or getattr(payload, "allow_over_hours", False):
        return
    timeslots = get_timeslots(db)
    current: dict[int, int] = {}
    for s in existing_slots:
        current[s.task_id] = current.get(s.task_id, 0) + slot_hours(
            timeslots, s
        ) * slot_week_count(s)
    for item, brief in incoming:
        task = tasks.get(item.task_id)
        if task is None or not task.total_hours:
            continue
        probe = ScheduleSlot(
            task_id=item.task_id, day_of_week=item.day_of_week,
            start_period=item.start_period, end_period=item.end_period,
        )
        current[item.task_id] = current.get(item.task_id, 0) + slot_hours(
            timeslots, probe
        ) * len(brief["week_weeks"])
        if current[item.task_id] > task.total_hours:
            course = db.get(Course, task.course_id) if task.course_id else None
            label = task.task_name or (course.name if course else "") or f"任务{task.id}"
            raise ValueError(
                f"「{label}」已排满或超出总课时："
                f"本次将达到 {current[item.task_id]}/{task.total_hours} 课时，不能再新增排课"
            )


def _check_teacher_and_venue_conflicts(
    db: Session, payload: Any, tasks: dict[int, TeachingTask],
    existing_slots: list[ScheduleSlot], existing_briefs: list[tuple[int, dict]],
    incoming: list[tuple[Any, dict]],
) -> None:
    """教师时间冲突（除非 force）与教室占用冲突。"""
    if not payload.create:
        return
    related_task_ids = {item.task_id for item, _ in incoming} | {
        s.task_id for s in existing_slots
    }
    related_tasks = tasks | {
        t.id: t for t in db.execute(
            select(TeachingTask).where(
                TeachingTask.id.in_(related_task_ids - set(tasks))
            )
        ).scalars().all()
    }
    teacher_ids_of = {
        tid: set(ids) for tid, ids in teacher_ids_map(db, related_tasks).items()
    }
    all_teacher_ids = {i for ids in teacher_ids_of.values() for i in ids}
    teacher_name_of = {
        t.id: t.name for t in db.execute(
            select(Teacher).where(Teacher.id.in_(all_teacher_ids))
        ).scalars().all()
    } if all_teacher_ids else {}

    def _raise_teacher_conflict(tid_a: int, tid_b: int) -> None:
        shared = (teacher_ids_of.get(tid_a) or set()) & (teacher_ids_of.get(tid_b) or set())
        who = "、".join(teacher_name_of.get(i, str(i)) for i in sorted(shared))
        raise ValueError(
            f"教师「{who}」在该时间已有课程安排，"
            "同一教师的课程不能排在同一时间，请调整时间或更换任课教师"
        )

    incoming_briefs = [(item.task_id, brief) for item, brief in incoming]
    if not payload.force:
        for tid, brief in incoming_briefs:
            for other_tid, other_brief in existing_briefs:
                if time_overlap(brief, other_brief) and (
                    (teacher_ids_of.get(tid) or set()) & (teacher_ids_of.get(other_tid) or set())
                ):
                    _raise_teacher_conflict(tid, other_tid)
        for i in range(len(incoming_briefs)):
            for j in range(i + 1, len(incoming_briefs)):
                ti, bi = incoming_briefs[i]
                tj, bj = incoming_briefs[j]
                if time_overlap(bi, bj) and (
                    (teacher_ids_of.get(ti) or set()) & (teacher_ids_of.get(tj) or set())
                ):
                    _raise_teacher_conflict(ti, tj)

    occupied = [
        (s.venue_id, brief) for s, (_, brief) in zip(existing_slots, existing_briefs)
        if s.venue_id
    ]
    incoming_venues = [
        (item.venue_id, brief) for item, brief in incoming if item.venue_id
    ]
    venue_ids = {vid for vid, _ in occupied + incoming_venues}
    venues = {
        v.id: v for v in db.execute(
            select(Venue).where(Venue.id.in_(venue_ids))
        ).scalars().all()
    } if venue_ids else {}

    def _venue_name(vid: int) -> str:
        return venue_label(venues.get(vid)) or str(vid)

    def _raise_venue_conflict(vid: int) -> None:
        raise ValueError(
            f"教室「{_venue_name(vid)}」在该时间已被占用，请更换教室或调整时间"
        )

    for vid, brief in incoming_venues:
        for other_vid, other_brief in occupied:
            if vid == other_vid and time_overlap(brief, other_brief):
                _raise_venue_conflict(vid)
    for i in range(len(incoming_venues)):
        for j in range(i + 1, len(incoming_venues)):
            vi, bi = incoming_venues[i]
            vj, bj = incoming_venues[j]
            if vi == vj and time_overlap(bi, bj):
                _raise_venue_conflict(vi)
