"""通用实体序列化与列表预取。

与 `records.py`（注册表 / 查询构造 / 写入）分开，避免单文件继续膨胀：
- serialize：ORM 对象 -> 前端扁平字典
- preload_for_list：列表页批量预取关联数据与聚合计数，消除 N+1
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Building,
    Campus,
    ClassRoom,
    Course,
    ScheduleSlot,
    Teacher,
    TeachingTask,
    TeachingTaskClass,
    User,
)

from .records import venue_display_name
from .scheduling.timeslots import get_timeslots, slot_hours
from .scheduling.weeks import slot_week_count, weeks_from_pattern, weeks_text_from_pattern


def jsonable(value: Any) -> Any:
    """把 Decimal / date 转成可直接 JSON 序列化的值。"""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def _by_id(db: Session, model: Any, ids: set[int] | list[int]) -> dict[int, Any]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {
        r.id: r
        for r in db.execute(select(model).where(model.id.in_(ids))).scalars().all()
    }


def _count_by(
    db: Session, column: Any, ids: set[int], *, join_target: Any = None,
    join_cond: Any = None, count_col: Any = None,
) -> dict[int, int]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    stmt = select(column, func.count(count_col if count_col is not None else column.class_.id))
    if join_target is not None:
        stmt = stmt.join(join_target, join_cond)
    stmt = stmt.where(column.in_(ids)).group_by(column)
    return {row[0]: row[1] for row in db.execute(stmt).all()}


def _display_extras(
    entity: str, obj: Any, db: Session, preload: dict | None = None
) -> dict[str, Any]:
    """附加展示用的冗余字段（前端列表 / 详情直接可读）。"""
    pl = preload or {}
    extra: dict[str, Any] = {}
    if entity == "building":
        campuses = pl.get("campuses_by_id")
        campus = campuses.get(obj.campus_id) if campuses is not None else (
            db.get(Campus, obj.campus_id) if obj.campus_id else None
        )
        extra["campus_name"] = campus.name if campus else ""
        extra["display_name"] = obj.short_name or obj.name
    elif entity == "venue":
        buildings = pl.get("buildings_by_id")
        b = buildings.get(obj.building_id) if buildings is not None else (
            db.get(Building, obj.building_id) if obj.building_id else None
        )
        campuses = pl.get("campuses_by_id")
        campus = campuses.get(b.campus_id) if campuses is not None else (
            db.get(Campus, b.campus_id) if b and b.campus_id else None
        )
        extra["building_name"] = b.name if b else ""
        extra["building_short_name"] = (b.short_name or b.name) if b else ""
        extra["campus_name"] = campus.name if campus else ""
        extra["display_name"] = venue_display_name(b, obj.room_no)
    elif entity == "classroom":
        extra["task_count"] = (
            pl["task_counts"].get(obj.id, 0) if "task_counts" in pl
            else db.query(TeachingTask).filter(TeachingTask.class_id == obj.id).count()
        )
        extra["slot_count"] = (
            pl["slot_counts"].get(obj.id, 0) if "slot_counts" in pl
            else db.query(ScheduleSlot).join(
                TeachingTask, ScheduleSlot.task_id == TeachingTask.id
            ).filter(TeachingTask.class_id == obj.id).count()
        )
    elif entity == "teacher":
        extra["course_count"] = (
            pl["course_counts"].get(obj.id, 0) if "course_counts" in pl
            else db.query(Course).filter(Course.teacher_id == obj.id).count()
        )
        extra["slot_count"] = (
            pl["slot_counts"].get(obj.id, 0) if "slot_counts" in pl
            else db.query(ScheduleSlot).join(
                TeachingTask, ScheduleSlot.task_id == TeachingTask.id
            ).filter(TeachingTask.teacher_id == obj.id).count()
        )
        # 登录账号状态：用户即任课老师，账号按工号对应（用户管理已并入任课老师页）
        no = (obj.teacher_no or "").strip()
        if not no:
            extra["no_account"] = 1
            extra["account_status"] = ""
        else:
            u = (
                pl["users_by_username"].get(no)
                if "users_by_username" in pl
                else db.query(User).filter(User.username == no).first()
            )
            extra["has_account"] = 1 if u else 0
            extra["user_id"] = u.id if u else None
            extra["account_status"] = (
                ("已停用" if not u.is_active else "正常") if u else "未开通"
            )
    elif entity == "course":
        extra["task_count"] = (
            pl["task_counts"].get(obj.id, 0) if "task_counts" in pl
            else db.query(TeachingTask).filter(TeachingTask.course_id == obj.id).count()
        )
    elif entity == "teaching_task":
        if "courses_by_id" in pl:
            c = pl["courses_by_id"].get(obj.course_id)
        else:
            c = db.get(Course, obj.course_id) if obj.course_id else None
        if "classes_by_id" in pl:
            cl = pl["classes_by_id"].get(obj.class_id)
        else:
            cl = db.get(ClassRoom, obj.class_id) if obj.class_id else None
        extra["course_name"] = c.name if c else ""
        extra["course_code"] = c.code if c else ""
        # 任课老师：任课老师1（负责教师）+ 任课老师2（选填）
        teachers = []
        for tid in (obj.teacher_id, getattr(obj, "teacher2_id", None)):
            if not tid:
                continue
            if "teachers_by_id" in pl:
                t = pl["teachers_by_id"].get(tid)
            else:
                t = db.get(Teacher, tid)
            if t is not None and t.id not in [x.id for x in teachers]:
                teachers.append(t)
        extra["teacher_ids"] = [t.id for t in teachers]
        extra["section_no"] = obj.section_no or ""
        extra["teacher_name"] = teachers[0].name if teachers else ""
        extra["teacher2_name"] = teachers[1].name if len(teachers) > 1 else ""
        extra["teacher_names"] = "、".join(t.name for t in teachers)
        extra["class_name"] = cl.name if cl else ""
        # 开课班级（多对多）：有预取则直接用，避免每条一次 join 查询
        if "classes_by_task" in pl:
            oc = pl["classes_by_task"].get(obj.id, [])
        else:
            oc = (
                db.query(ClassRoom)
                .join(TeachingTaskClass, TeachingTaskClass.class_id == ClassRoom.id)
                .filter(TeachingTaskClass.task_id == obj.id)
                .all()
            )
        extra["open_classes"] = [c.id for c in oc]
        extra["open_class_names"] = [
            "-".join([p for p in (c.grade, c.study_mode, c.name) if p]) or (c.name or "")
            for c in oc
        ]
        # 课程容量按开课班级人数汇总（导入的教学任务 capacity 多为 0，列表与导出会显示空）
        open_capacity = sum(int(c.student_count or 0) for c in oc)
        if open_capacity:
            extra["capacity"] = open_capacity
        # 周次字段已从教学任务移除，未设置时按「全学期」兜底
        extra["weeks_text"] = weeks_text_from_pattern(obj.week_pattern or "") or "全学期"
        extra["weeks"] = weeks_from_pattern(obj.week_pattern or "")
        if "slots_by_task" in pl:
            slots = pl["slots_by_task"].get(obj.id, [])
        else:
            slots = db.query(ScheduleSlot).filter(ScheduleSlot.task_id == obj.id).all()
        extra["scheduled_sessions"] = len(slots)
        extra["planned_sessions"] = obj.sessions_per_week or 0
        # 已排课时数 = 各排课每周课时 × 该排课持续周数 的累加
        timeslots = pl.get("timeslots")
        if timeslots is None:
            timeslots = get_timeslots(db)
        extra["scheduled_periods"] = sum(
            slot_hours(timeslots, s) * slot_week_count(s) for s in slots
        )
    return extra


def serialize(entity: str, obj: Any, db: Session, preload: dict | None = None) -> dict[str, Any]:
    """ORM 对象 -> 扁平字典：真实列 + extra 扩展字段 + 展示字段。"""
    data = {c.name: jsonable(getattr(obj, c.name)) for c in obj.__table__.columns}
    for k, v in (getattr(obj, "extra", None) or {}).items():
        data.setdefault(k, v)
    data.update(_display_extras(entity, obj, db, preload))
    return data


def _preload_tasks(db: Session, rows: list[TeachingTask]) -> dict[str, Any]:
    ids = [r.id for r in rows]
    course_ids = {r.course_id for r in rows if r.course_id}
    class_ids = {r.class_id for r in rows if r.class_id}
    teacher_ids = {t for t in (getattr(r, "teacher_id", None) for r in rows) if t}
    teacher_ids |= {t for t in (getattr(r, "teacher2_id", None) for r in rows) if t}

    slots_by_task: dict[int, list[Any]] = {}
    for s in db.execute(
        select(ScheduleSlot).where(ScheduleSlot.task_id.in_(ids))
    ).scalars().all():
        slots_by_task.setdefault(s.task_id, []).append(s)
    classes_by_task: dict[int, list[Any]] = {}
    links = db.execute(
        select(TeachingTaskClass).where(TeachingTaskClass.task_id.in_(ids))
    ).scalars().all()
    needed_class_ids = class_ids | {link.class_id for link in links if link.class_id}
    classes_by_id = _by_id(db, ClassRoom, needed_class_ids)
    for link in links:
        cls = classes_by_id.get(link.class_id)
        if cls is not None:
            classes_by_task.setdefault(link.task_id, []).append(cls)
    return {
        "slots_by_task": slots_by_task,
        "classes_by_task": classes_by_task,
        "courses_by_id": _by_id(db, Course, course_ids),
        "teachers_by_id": _by_id(db, Teacher, teacher_ids),
        "classes_by_id": classes_by_id,
        "timeslots": get_timeslots(db),
    }


def _preload_counts(entity: str, db: Session, rows: list[Any]) -> dict[str, Any]:
    ids = {r.id for r in rows}
    if entity == "classroom":
        return {
            "task_counts": _count_by(db, TeachingTask.class_id, ids),
            "slot_counts": _count_by(
                db, TeachingTask.class_id, ids,
                join_target=ScheduleSlot, join_cond=ScheduleSlot.task_id == TeachingTask.id,
                count_col=ScheduleSlot.id,
            ),
        }
    if entity == "teacher":
        # 批量预取登录账号：账号用户名 = 教师工号
        nos = {(r.teacher_no or "").strip() for r in rows}
        nos.discard("")
        users_by_username = {}
        if nos:
            users_by_username = {
                u.username: u
                for u in db.execute(
                    select(User).where(User.username.in_(nos))
                ).scalars().all()
            }
        return {
            "course_counts": _count_by(db, Course.teacher_id, ids),
            "slot_counts": _count_by(
                db, TeachingTask.teacher_id, ids,
                join_target=ScheduleSlot, join_cond=ScheduleSlot.task_id == TeachingTask.id,
                count_col=ScheduleSlot.id,
            ),
            "users_by_username": users_by_username,
        }
    return {"task_counts": _count_by(db, TeachingTask.course_id, ids)}


def preload_for_list(entity: str, db: Session, rows: list[Any]) -> dict | None:
    """列表页序列化前的批量预取：把逐条查询合并为少量聚合查询。"""
    if not rows:
        return None
    if entity == "teaching_task":
        return _preload_tasks(db, rows)
    if entity == "building":
        return {"campuses_by_id": _by_id(db, Campus, {r.campus_id for r in rows})}
    if entity == "venue":
        buildings = _by_id(db, Building, {r.building_id for r in rows})
        return {
            "buildings_by_id": buildings,
            "campuses_by_id": _by_id(
                db, Campus, {b.campus_id for b in buildings.values() if b.campus_id}
            ),
        }
    if entity in ("classroom", "teacher", "course"):
        return _preload_counts(entity, db, rows)
    return None


__all__ = ["jsonable", "preload_for_list", "serialize"]
