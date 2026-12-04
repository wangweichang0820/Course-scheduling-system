"""贪心自动排课引擎。

工作流程：
1. 收集排课单内已保存排课（锚点）作为占用，附带班级关联的时间模板（Phase 1）
2. 待排任务按「资源紧张度」排序（学生多 → 会话多 → 教师任务多）
3. 每个任务按 sessions_per_week 拆会话（每次连排 periods_per_session 节），
   枚举时间模板内的所有 (星期, 起始节) 组合，硬约束过滤后按代价选最优
4. 排不完的会话进 failures 清单并给出原因

课时口径与 `_check_total_hours` 严格一致（slot_hours × 周数），
冲突口径与排课单编辑模式一致（只判本单内重叠，跨单不算）。
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    ClassRoom,
    ScheduleSheet,
    ScheduleSheetTask,
    ScheduleSlot,
    ScheduleTimeProfile,
    TeachingTask,
    Venue,
)
from app.services.scheduling.semester import semester_weeks
from app.services.scheduling.serialize import teacher_ids_map
from app.services.scheduling.timeslots import get_timeslots, slot_hours
from app.services.scheduling.weeks import (
    pattern_from_range,
    slot_week_count,
    weeks_from_pattern,
    weeks_text_from_pattern,
)
from app.services.sheets import sheet_of


@dataclass
class AutoOptions:
    """自动排课约束选项。"""

    auto_assign_venue: bool = False   # 自动分配教室（空闲 + 容量够）
    avoid_periods: list[int] = field(default_factory=list)  # 避开的节次（软约束）
    avoid_days: list[int] = field(default_factory=list)     # 避开的星期（软约束）
    allow_over_hours: bool = False    # 允许超出总课时（不收缩会话数）


def _task_name(db: Session, t: TeachingTask) -> str:
    """任务显示名：优先 task_name，回退课程名，再回退任务 id。"""
    if t.task_name:
        return t.task_name
    from app.models import Course
    course = db.get(Course, t.course_id) if t.course_id else None
    return (course.name if course else "") or f"任务{t.id}"


def _range_weeks(start: int, end: int, week_type: str, total: int) -> set[int]:
    """无位图时的周次展开（与 weeks.week_set 同口径）。"""
    out: set[int] = set()
    for w in range(max(int(start or 1), 1), min(int(end or total), total) + 1):
        if week_type == "单周" and w % 2 == 0:
            continue
        if week_type == "双周" and w % 2 == 1:
            continue
        out.add(w)
    return out or {1}


def _slot_weeks(s: ScheduleSlot, total: int) -> set[int]:
    if getattr(s, "week_pattern", ""):
        return set(weeks_from_pattern(s.week_pattern))
    return _range_weeks(s.start_week, s.end_week, s.week_type or "全部", total)


def _load_profile(
    db: Session, class_id: int | None
) -> tuple[set[int], list[tuple[int, int]]]:
    """班级关联的时间模板：返回 (允许星期集合, 允许节次区间列表)。"""
    if not class_id:
        return set(), []
    cls = db.get(ClassRoom, class_id)
    if cls is None or not cls.time_profile_id:
        return set(), []
    tp = db.get(ScheduleTimeProfile, cls.time_profile_id)
    if tp is None:
        return set(), []
    days = {int(d) for d in (tp.allowed_weekdays or [])}
    ranges = [(int(r[0]), int(r[1])) for r in (tp.allowed_slot_ranges or []) if len(r) >= 2]
    return days, ranges


def _pick_venue(
    venues: list[Venue], occupancy: list[dict], day: int, start: int, end: int,
    weeks: set[int], student_count: int,
) -> int | None:
    """挑空闲且容量最贴近学生数的教室；无可用返回 None。"""
    best: tuple[int, int] | None = None  # (容量过剩量, venue_id)
    for v in venues:
        if not v.is_available:
            continue
        cap = v.capacity or 0
        if student_count and cap and cap < student_count:
            continue  # 容量不够
        clash = False
        for ob in occupancy:
            if not ob["venue_id"] or ob["venue_id"] != v.id or ob["day"] != day:
                continue
            if start > ob["end"] or ob["start"] > end:
                continue
            if weeks & ob["weeks"]:
                clash = True
                break
        if clash:
            continue
        surplus = (cap - student_count) if (cap and student_count) else 0
        if best is None or surplus < best[0]:
            best = (surplus, v.id)
    return best[1] if best else None


def run_auto_schedule(
    db: Session, sheet_id: int, task_ids: list[int] | None, options: AutoOptions
) -> dict[str, Any]:
    """执行贪心排课，返回建议与失败清单（不落库）。"""
    sheet: ScheduleSheet = sheet_of(db, sheet_id)
    semester = sheet.semester or ""
    total = semester_weeks(db, semester)
    timeslots = get_timeslots(db)
    max_period = max((r["period"] for r in timeslots), default=12)
    concentrated = bool(sheet.week_pattern or "")
    sheet_weeks = set(weeks_from_pattern(sheet.week_pattern)) if concentrated else None

    class_id = sheet.class_id
    allowed_days, allowed_ranges = _load_profile(db, class_id)
    # 未配置模板时回退：全周可用（周几不限、节次 1..max_period）
    fallback_ranges = [(1, max_period)] if not allowed_ranges else []

    # ---- 待排任务 ----
    linked = db.execute(
        select(ScheduleSheetTask).where(ScheduleSheetTask.sheet_id == sheet_id)
    ).scalars().all()
    linked_ids = {lt.task_id for lt in linked}
    wanted = [t for t in (task_ids or []) if t in linked_ids] if task_ids else sorted(linked_ids)
    tasks: dict[int, TeachingTask] = {}
    if wanted:
        tasks = {
            t.id: t for t in db.execute(
                select(TeachingTask).where(TeachingTask.id.in_(wanted))
            ).scalars().all()
        }

    # ---- 已有排课（锚点） ----
    existing = db.execute(
        select(ScheduleSlot).where(ScheduleSlot.sheet_id == sheet_id)
    ).scalars().all()
    existing_by_task: dict[int, list[ScheduleSlot]] = defaultdict(list)
    for s in existing:
        existing_by_task[s.task_id].append(s)

    # ---- 教师映射（含占用里的旧任务） ----
    other_task_ids = {s.task_id for s in existing} - set(tasks)
    other_tasks: dict[int, TeachingTask] = {}
    if other_task_ids:
        other_tasks = {
            t.id: t for t in db.execute(
                select(TeachingTask).where(TeachingTask.id.in_(other_task_ids))
            ).scalars().all()
        }
    teacher_map: dict[int, set[int]] = {}
    for tid, ids in teacher_ids_map(db, tasks).items():
        teacher_map[tid] = set(ids)
    for tid, ids in teacher_ids_map(db, other_tasks).items():
        teacher_map.setdefault(tid, set(ids))

    # ---- 占用列表 + 负荷统计 ----
    occupancy: list[dict] = []
    teacher_day_load: Counter = Counter()
    class_day_load: Counter = Counter()
    for s in existing:
        ob = {
            "task_id": s.task_id,
            "day": s.day_of_week,
            "start": s.start_period,
            "end": s.end_period,
            "weeks": _slot_weeks(s, total),
            "teacher_ids": teacher_map.get(s.task_id, set()),
            "venue_id": s.venue_id,
        }
        occupancy.append(ob)
        for tid in ob["teacher_ids"]:
            teacher_day_load[(tid, ob["day"])] += 1
        if class_id:
            class_day_load[(class_id, ob["day"])] += 1

    venues: list[Venue] = []
    if options.auto_assign_venue:
        venues = list(db.execute(select(Venue)).scalars().all())

    # ---- 任务排序：学生多 → 会话多 → 教师任务多（资源紧张优先） ----
    teacher_task_count: Counter = Counter()
    for tid, ids in teacher_map.items():
        for i in ids:
            teacher_task_count[i] += 1

    def tightness(t: TeachingTask) -> tuple[int, int, int]:
        own = max(
            (teacher_task_count.get(i, 0) for i in teacher_map.get(t.id, set())),
            default=0,
        )
        return (
            -(t.student_count or 0),
            -(t.sessions_per_week or 2),
            -own,
        )

    avoid_periods = {int(p) for p in options.avoid_periods}
    avoid_days = {int(d) for d in options.avoid_days}

    suggestions: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    stats_placed = 0

    for t in sorted(tasks.values(), key=tightness):
        label = _task_name(db, t)
        pps = max(1, int(t.periods_per_session or 2))
        spw = max(1, int(t.sessions_per_week or 2))

        # 周次：集中班以排课单周次为准，普通班用任务周次
        if concentrated and sheet_weeks:
            weeks = set(sheet_weeks)
            pattern = sheet.week_pattern or ""
        else:
            pattern = (t.week_pattern or ""
                       or pattern_from_range(t.start_week or 1, t.end_week or total,
                                             t.week_type or "全部", total))
            weeks = set(weeks_from_pattern(pattern)) or _range_weeks(
                t.start_week or 1, t.end_week or total, t.week_type or "全部", total
            )
        week_count = len(weeks)

        # ---- 课时收缩（与 _check_total_hours 同口径） ----
        # 真实数据里任务周次（如 1-16 周）常与总课时（如 32）不自洽，
        # 教务实际做法是「缩周次」：把课集中在前 N 周上完。引擎自适应处理：
        # 优先保持每周次数，周次不够就截断到前 N 周。
        target_sessions = spw
        truncated = False
        if t.total_hours and not options.allow_over_hours:
            current_hours = sum(
                slot_hours(timeslots, s) * slot_week_count(s)
                for s in existing_by_task.get(t.id, [])
            )
            remaining = int(t.total_hours) - current_hours
            if remaining <= 0:
                failures.append({
                    "task_id": t.id, "task_name": label, "placed": 0, "expected": spw,
                    "reason": f"已排课时 {current_hours} 已达总课时 {t.total_hours}，无需再排",
                })
                continue
            # 保守估计：每节按 2 课时算（排在晚上实际更少，不会超）
            est_hour_per_week = pps * 2  # 单会话单周课时
            sessions = spw
            weeks_needed = 0
            while sessions >= 1:
                weeks_needed = remaining // (est_hour_per_week * sessions)
                if weeks_needed >= 1:
                    break
                sessions -= 1
            if sessions <= 0 or weeks_needed <= 0:
                failures.append({
                    "task_id": t.id, "task_name": label, "placed": 0, "expected": spw,
                    "reason": (
                        f"剩余课时 {remaining} 不足以排课（{pps} 节连排每节按 2 课时计），"
                        "请检查任务周次与总课时设置，或勾选「允许超课时」"
                    ),
                })
                continue
            target_sessions = sessions
            actual_weeks = min(weeks_needed, week_count)
            if actual_weeks < week_count:
                # 截断周次到前 N 周，并重建位图
                ordered = sorted(weeks)
                weeks = set(ordered[:actual_weeks])
                bits = ["0"] * max(total, 1)
                for w in weeks:
                    bits[w - 1] = "1"
                pattern = "".join(bits)
                week_count = len(weeks)
                truncated = True

        # ---- 逐会话贪心 ----
        own_teachers = teacher_map.get(t.id, set())
        placed_days: set[int] = {
            ob["day"] for ob in occupancy if ob["task_id"] == t.id
        }
        placed = 0
        for si in range(target_sessions):
            best: dict[str, Any] | None = None
            days_pool = sorted(allowed_days) if allowed_days else list(range(1, 8))
            for day in days_pool:
                if day in placed_days:
                    continue  # 硬约束：同任务会话不同天
                ranges_pool = allowed_ranges or fallback_ranges
                for rs, re_ in ranges_pool:
                    for start in range(rs, re_ - pps + 2):
                        end = start + pps - 1
                        if end > max_period:
                            break
                        # 硬约束：与已有占用不冲突
                        clash = False
                        for ob in occupancy:
                            if ob["day"] != day:
                                continue
                            if start > ob["end"] or ob["start"] > end:
                                continue
                            if not (weeks & ob["weeks"]):
                                continue
                            if ob["task_id"] == t.id:
                                clash = True
                                break
                            if own_teachers & ob["teacher_ids"]:
                                clash = True
                                break
                        if clash:
                            continue
                        # 教室分配（可选）
                        venue_id = None
                        if options.auto_assign_venue:
                            venue_id = _pick_venue(
                                venues, occupancy, day, start, end, weeks,
                                t.student_count or 0,
                            )
                            if venue_id is None:
                                continue
                        # 代价：教师日负荷 + 班级同天负荷 + 避开时段
                        cost = 0
                        for i in own_teachers:
                            cost += teacher_day_load.get((i, day), 0) * 10
                        if class_id:
                            cost += class_day_load.get((class_id, day), 0) * 5
                        if any(p in avoid_periods for p in range(start, end + 1)):
                            cost += 8
                        if day in avoid_days:
                            cost += 8
                        if best is None or cost < best["cost"]:
                            best = {
                                "day": day, "start": start, "end": end,
                                "cost": cost, "venue_id": venue_id,
                            }
            if best is None:
                failures.append({
                    "task_id": t.id, "task_name": label,
                    "placed": placed, "expected": target_sessions,
                    "reason": (
                        f"第 {placed + 1} 次课无可用时段"
                        "（教师时间冲突 / 时间模板限制 / 教室不足），"
                        "可尝试调整约束或先手动排部分课程"
                    ),
                })
                break
            # 落子：加入占用与统计
            ob = {
                "task_id": t.id,
                "day": best["day"],
                "start": best["start"],
                "end": best["end"],
                "weeks": weeks,
                "teacher_ids": own_teachers,
                "venue_id": best["venue_id"],
            }
            occupancy.append(ob)
            placed_days.add(best["day"])
            for i in own_teachers:
                teacher_day_load[(i, best["day"])] += 1
            if class_id:
                class_day_load[(class_id, best["day"])] += 1
            placed += 1
            suggestions.append({
                "task_id": t.id,
                "task_name": label,
                "day_of_week": best["day"],
                "start_period": best["start"],
                "end_period": best["end"],
                "week_pattern": pattern,
                "weeks_text": weeks_text_from_pattern(pattern),
                # 周次是否因总课时不足而截断（如 16 周截成前 8 周）
                "week_truncated": truncated,
                "venue_id": best["venue_id"],
                "score": best["cost"],
                "session_index": placed,
                "session_total": target_sessions,
            })
        stats_placed += placed

    venue_names = {v.id: v for v in venues}
    for s in suggestions:
        s["venue_name"] = venue_names[s["venue_id"]].room_no if s["venue_id"] else ""

    return {
        "sheet_id": sheet_id,
        "semester": semester,
        "suggestions": suggestions,
        "failures": failures,
        "stats": {
            "tasks": len(tasks),
            "placed": stats_placed,
            "failed": len(failures),
        },
    }
