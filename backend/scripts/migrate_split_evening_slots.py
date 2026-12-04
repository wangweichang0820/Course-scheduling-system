"""把非全日制晚上的「第6-7节」连排记录拆成「第6节」+「第7节」两条。

背景：晚上第6节（19:00-20:50）是 2 课时、第7节（21:00-21:50）是 1 课时，两类课
要能分开排。旧数据里一条 start_period=6 / end_period=7 的记录占 3 课时，拆分后
变成第6节（2 课时）+ 第7节（1 课时）两条，周次、班级、教师、上课地点照抄，
单个任务的课时合计不变（3 = 2 + 1）。

脚本可重复执行（幂等）：
- 6-7 连排 -> 改成 6-6，并在缺少配套 7-7 时补一条；
- 已经是 6-6 但没有 7-7 的记录 -> 只补 7-7；
- 已有配套 7-7 的记录不再重复生成。

用法：
    python scripts/migrate_split_evening_slots.py            # 预演，不写库
    python scripts/migrate_split_evening_slots.py --apply    # 真正写库
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models import ScheduleSlot, TeachingTask  # noqa: E402
from app.services.scheduling.progress import refresh_task_statuses  # noqa: E402
from app.services.scheduling.timeslots import get_timeslots, slot_hours  # noqa: E402

PART_TIME_FORMS = ("非全日制周末班", "非全日制集中班")
SIX, SEVEN = 6, 7
# 复制出新记录时不带的字段：主键与时间戳由数据库生成
COPY_IGNORE = {"id", "created_at", "updated_at"}


def _same_lesson(a: ScheduleSlot, b: ScheduleSlot) -> bool:
    """同一任务 + 同一班级 + 同一星期 + 同一周次 = 同一节课的另一节次。"""
    return (
        (a.task_id or 0) == (b.task_id or 0)
        and (a.class_id or 0) == (b.class_id or 0)
        and (a.day_of_week or 0) == (b.day_of_week or 0)
        and (a.week_pattern or "") == (b.week_pattern or "")
    )


def _copy_data(slot: ScheduleSlot) -> dict:
    return {
        c.name: getattr(slot, c.name)
        for c in slot.__table__.columns
        if c.name not in COPY_IGNORE
    }


def main(apply: bool) -> int:
    db = SessionLocal()
    try:
        part_time_ids = {
            tid
            for (tid,) in db.execute(
                select(TeachingTask.id).where(TeachingTask.class_form.in_(PART_TIME_FORMS))
            )
        }
        slots = list(db.execute(select(ScheduleSlot).order_by(ScheduleSlot.id)).scalars())

        to_split = [s for s in slots
                    if s.start_period == SIX and s.end_period == SEVEN
                    and s.task_id in part_time_ids]
        only_six = [s for s in slots
                    if s.start_period == SIX and s.end_period == SIX
                    and s.task_id in part_time_ids]
        non_part_time = [s for s in slots
                         if s.start_period == SIX and s.end_period == SEVEN
                         and s.task_id not in part_time_ids]

        sevens = [s for s in slots if s.start_period == SEVEN and s.end_period == SEVEN]
        additions: list[dict] = []
        for origin in to_split + only_six:
            if any(_same_lesson(origin, seven) for seven in sevens):
                continue
            data = _copy_data(origin)
            data["start_period"] = SEVEN
            data["end_period"] = SEVEN
            additions.append(data)

        print(f"非全日制 6-7 节连排记录：{len(to_split)} 条 -> 第6节(2课时) + 第7节(1课时)")
        print(f"已是第6节、待补第7节：{len(only_six)} 条")
        print(f"待新增第7节记录：{len(additions)} 条")
        if non_part_time:
            print(f"跳过（非全日制以外的 6-7 节）：{len(non_part_time)} 条 id="
                  f"{[s.id for s in non_part_time]}")

        if not to_split and not additions:
            print("无需迁移：数据已是拆分后的状态。")
            return 0
        if not apply:
            print("预演模式：未写入数据库（加 --apply 执行）。")
            return 0

        touched_tasks = {s.task_id for s in to_split + only_six if s.task_id}
        # 拆分前后的课时口径对比，确认可疑的课时漂移
        timeslots = get_timeslots(db)
        before = sum(slot_hours(timeslots, s) for s in slots if s.task_id in touched_tasks)

        for s in to_split:
            s.end_period = SIX
        for data in additions:
            db.add(ScheduleSlot(**data))
        db.flush()

        after_rows = list(db.execute(
            select(ScheduleSlot).where(ScheduleSlot.task_id.in_(touched_tasks or {0}))
        ).scalars())
        after = sum(slot_hours(timeslots, s) for s in after_rows)

        refresh_task_statuses(db, touched_tasks, commit=False)
        db.commit()

        flag = "一致" if before == after else "!! 不一致，请检查"
        print(f"完成：新增第7节 {len(additions)} 条、改写 6-7 节 {len(to_split)} 条，"
              f"涉及教学任务 {len(touched_tasks)} 个")
        print(f"这些任务的课时合计：拆分前 {before} -> 拆分后 {after}（{flag}）")
        return 0 if before == after else 1
    except Exception as exc:  # noqa: BLE001  脚本入口统一回滚并报错
        db.rollback()
        print(f"迁移失败，已回滚：{exc}")
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main("--apply" in sys.argv))
