"""排课记录 / 教学任务的序列化与资源归属解析。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    ClassRoom,
    Course,
    Program,
    ScheduleSlot,
    Teacher,
    TeachingTask,
    TeachingTaskClass,
    TeachingTaskProgram,
    TeachingTaskTeacher,
    Venue,
)

from .constants import DAYS
from .weeks import weeks_text


def venue_label(venue: Venue | None) -> str:
    """教室的显示文案：楼栋简称-房间号（楼栋未填简称时回退全名）。

    课表、冲突提示、排课下拉统一用这个口径，避免同一间教室出现多种写法。
    """
    if venue is None:
        return ""
    b = venue.building
    where = (b.short_name or b.name) if b is not None else ""
    return f"{where}-{venue.room_no}" if where else (venue.room_no or "")


def filter_tasks_by_class_form(
    db: Session, rows: list[TeachingTask], class_id: int | None
) -> list[TeachingTask]:
    """按班级的授课形式（班型）过滤可排的教学任务。

    教学任务只按班型归类（全日制 / 非全日制周末班 / 非全日制集中班，
    由教学任务子菜单维护），排课时班级属于哪个班型，就列出该班型下的
    全部任务；教学任务的开课班级仅作信息记录，不参与排课范围过滤。
    教学任务列表与排课概览都用它，保证两处口径一致。
    """
    if not class_id:
        return rows
    cls = db.get(ClassRoom, class_id)
    if cls is None:
        return rows
    form = (cls.class_form or "").strip()
    if form:
        return [t for t in rows if (t.class_form or "").strip() == form]
    # 班型缺失的历史数据：按学习方式兜底（全日制 / 非全日制）
    mode = (cls.study_mode or "").strip()
    if mode not in ("全日制", "非全日制"):
        return rows
    return [t for t in rows if (t.class_form or "").strip().startswith(mode)]


def task_teacher_ids(db: Session, task: TeachingTask | None) -> list[int]:
    """教学班涉及的教师 id：任课老师1（负责教师）+ 任课老师2（选填）。

    兼容旧的 teaching_task_teachers 关联表（有记录时一并纳入）。
    """
    if not task:
        return []
    ids: list[int] = []
    if task.teacher_id:
        ids.append(task.teacher_id)
    t2 = getattr(task, "teacher2_id", None)
    if t2 and t2 not in ids:
        ids.append(t2)
    rows = db.execute(
        select(TeachingTaskTeacher.teacher_id).where(TeachingTaskTeacher.task_id == task.id)
    ).scalars().all()
    for r in rows:
        if r and r not in ids:
            ids.append(r)
    return ids


def teacher_ids_map(
    db: Session, tasks: dict[int, TeachingTask] | list[TeachingTask]
) -> dict[int, list[int]]:
    """批量取各教学班的任课教师 id（含旧关联表），一次查询代替逐条查询。"""
    if not isinstance(tasks, dict):
        tasks = {t.id: t for t in tasks}
    result: dict[int, list[int]] = {}
    for tid, task in tasks.items():
        ids: list[int] = []
        if task.teacher_id:
            ids.append(task.teacher_id)
        t2 = getattr(task, "teacher2_id", None)
        if t2 and t2 not in ids:
            ids.append(t2)
        result[tid] = ids
    if tasks:
        for link in db.execute(
            select(TeachingTaskTeacher).where(
                TeachingTaskTeacher.task_id.in_(list(tasks.keys()))
            )
        ).scalars().all():
            ids = result.setdefault(link.task_id, [])
            if link.teacher_id and link.teacher_id not in ids:
                ids.append(link.teacher_id)
    return result


def task_teacher_names(db: Session, task: TeachingTask | None) -> str:
    names = []
    for tid in task_teacher_ids(db, task):
        t = db.get(Teacher, tid)
        if t:
            names.append(t.name)
    return "、".join(names)


def class_label(cls: ClassRoom | None) -> str:
    """班级显示名：年级-学习方式-名称（与教学任务开课班级口径一致）。"""
    if cls is None:
        return ""
    return "-".join(p for p in (cls.grade, cls.study_mode, cls.name) if p) or (cls.name or "")


def open_class_ids_map(db: Session, task_ids: Any) -> dict[int, list[int]]:
    """教学任务 -> 开课班级 id 列表（多对多，一次查询）。"""
    ids = list({int(t) for t in (task_ids or []) if t})
    out: dict[int, list[int]] = {}
    if not ids:
        return out
    for tid, cid in db.execute(
        select(TeachingTaskClass.task_id, TeachingTaskClass.class_id)
        .where(TeachingTaskClass.task_id.in_(ids))
        .order_by(TeachingTaskClass.task_id, TeachingTaskClass.id)
    ).all():
        if cid:
            out.setdefault(tid, []).append(cid)
    return out


def merged_task_ids(db: Session, task_ids: Any) -> set[int]:
    """合班任务：开课班级 ≥ 2 个（同一门课合开给多个行政班级）。"""
    return {
        tid for tid, cids in open_class_ids_map(db, task_ids).items()
        if len(set(cids)) >= 2
    }


def task_program_names(db: Session, task: TeachingTask | None) -> str:
    if not task:
        return ""
    links = db.execute(
        select(TeachingTaskProgram).where(TeachingTaskProgram.task_id == task.id)
    ).scalars().all()
    names = []
    for link in links:
        p = db.get(Program, link.program_id)
        if p:
            names.append(p.name)
    return "、".join(names)


def slot_class_id(db: Session, slot: ScheduleSlot, task: TeachingTask | None = None) -> int | None:
    """排课记录归属的班级：以记录上的 class_id 为准，兼容历史数据（回退教学任务的班级）。"""
    own = getattr(slot, "class_id", None)
    if own:
        return own
    t = task if task is not None else db.get(TeachingTask, slot.task_id)
    return t.class_id if t else None


def _teacher_names_of(
    preload: dict[str, Any] | None, task: TeachingTask | None, db: Session
) -> str:
    """任课教师姓名（「张三、李四」）；有预取直接用，避免逐条查库。"""
    if not task:
        return ""
    ids = (preload or {}).get("teacher_ids_by_task", {}).get(task.id)
    if ids is None:
        return task_teacher_names(db, task)
    teachers = (preload or {}).get("teachers", {})
    return "、".join(teachers[i].name for i in ids if i in teachers)


def preload_slots(
    db: Session, slots: list[ScheduleSlot], tasks: dict[int, TeachingTask] | None = None
) -> dict[str, Any]:
    """排课列表序列化前的批量预取：课程 / 教师 / 教室 / 班级 / 任课教师 / 项目名。

    serialize_slot 每条要查课程、任课教师、教室、班级、培养项目（逐条 7-9 次查询），
    这里合并为少量聚合查询，结果以显式字典下发（db.get 命不中批量载入的对象）。
    """
    if not slots:
        return {}
    if tasks is None:
        task_ids = {s.task_id for s in slots if s.task_id}
        tasks = {
            t.id: t for t in db.execute(
                select(TeachingTask).where(TeachingTask.id.in_(task_ids))
            ).scalars().all()
        } if task_ids else {}
    course_ids = {t.course_id for t in tasks.values() if t.course_id}
    venue_ids = {s.venue_id for s in slots if s.venue_id}
    class_ids = {
        c for c in (slot_class_id(db, s, tasks.get(s.task_id)) for s in slots) if c
    }
    teacher_ids = {t.teacher_id for t in tasks.values() if t.teacher_id}
    teacher_ids |= {
        t2 for t2 in (getattr(t, "teacher2_id", None) for t in tasks.values()) if t2
    }
    # 任课教师：任课老师1 + 任课老师2 + 兼容旧关联表
    teacher_ids_by_task = teacher_ids_map(db, tasks)
    teacher_ids |= {i for ids in teacher_ids_by_task.values() for i in ids}

    def _by_id(model, ids):
        if not ids:
            return {}
        return {
            r.id: r for r in db.execute(
                select(model).where(model.id.in_(ids))
            ).scalars().all()
        }

    # 开课班级（合班标注 / 同步判断用）：任务 -> 班级对象列表
    open_ids_by_task = open_class_ids_map(db, list(tasks.keys()))
    open_classes_by_id = _by_id(
        ClassRoom, {cid for cids in open_ids_by_task.values() for cid in cids}
    )
    open_classes_by_task = {
        tid: [open_classes_by_id[cid] for cid in cids if cid in open_classes_by_id]
        for tid, cids in open_ids_by_task.items()
    }

    # 培养项目名（选课限制展示用）
    program_names_by_task: dict[int, str] = {}
    if tasks:
        links = db.execute(
            select(TeachingTaskProgram).where(
                TeachingTaskProgram.task_id.in_(list(tasks.keys()))
            )
        ).scalars().all()
        programs = _by_id(Program, {l.program_id for l in links if l.program_id})
        for l in links:
            p = programs.get(l.program_id)
            if p:
                program_names_by_task.setdefault(l.task_id, []).append(p.name)
        program_names_by_task = {k: "、".join(v) for k, v in program_names_by_task.items()}

    return {
        "tasks": tasks,
        "courses": _by_id(Course, course_ids),
        "teachers": _by_id(Teacher, teacher_ids),
        "venues": _by_id(Venue, venue_ids),
        "classrooms": _by_id(ClassRoom, class_ids),
        "teacher_ids_by_task": teacher_ids_by_task,
        "program_names_by_task": program_names_by_task,
        "open_classes_by_task": open_classes_by_task,
    }


def serialize_slot(
    db: Session, o: ScheduleSlot, conflicts: dict[int, list] | None = None,
    preload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """排课记录 -> 前端字典；preload 为批量预取数据（见 preload_slots）。"""
    pl = preload or {}
    task = pl.get("tasks", {}).get(o.task_id) or db.get(TeachingTask, o.task_id)
    course = None
    if task and task.course_id:
        course = pl.get("courses", {}).get(task.course_id) or db.get(Course, task.course_id)
    teacher = None
    # 全部任课老师 id：教师课表按老师分组、周次标注按老师匹配都要用
    tids: list[int] = []
    if task:
        tids = pl.get("teacher_ids_by_task", {}).get(task.id) or []
        if not tids:
            tids = task_teacher_ids(db, task)
        if tids:
            teacher = pl.get("teachers", {}).get(tids[0]) or db.get(Teacher, tids[0])
    venue = None
    if o.venue_id:
        venue = pl.get("venues", {}).get(o.venue_id) or db.get(Venue, o.venue_id)
    # 班级落在排课记录上；历史数据没有 class_id 时回退教学任务的班级
    owner_class_id = slot_class_id(db, o, task)
    classroom = None
    if owner_class_id:
        classroom = pl.get("classrooms", {}).get(owner_class_id) or db.get(
            ClassRoom, owner_class_id
        )

    # 开课班级（合班）：有预取直接用，否则按任务查一次
    if task:
        if "open_classes_by_task" in pl:
            oc = pl["open_classes_by_task"].get(task.id, [])
        else:
            cids = open_class_ids_map(db, [task.id]).get(task.id, [])
            oc = [c for c in (db.get(ClassRoom, cid) for cid in cids) if c is not None]
    else:
        oc = []
    open_classes = [c.id for c in oc]
    open_class_names = [class_label(c) for c in oc]
    is_merged = len(set(open_classes)) >= 2

    return {
        "id": o.id,
        "task_id": o.task_id,
        "semester": o.semester,
        "day_of_week": o.day_of_week,
        "day_label": DAYS[o.day_of_week - 1] if 1 <= o.day_of_week <= 7 else "",
        "start_period": o.start_period,
        "end_period": o.end_period,
        "venue_id": o.venue_id,
        "venue_name": venue_label(venue),
        "start_week": o.start_week,
        "end_week": o.end_week,
        "week_type": o.week_type,
        "week_pattern": o.week_pattern or "",
        "weeks_text": weeks_text(o),
        "class_location": o.class_location or "",
        "online_url": o.online_url or "",
        "campus": o.campus or "",
        "building": o.building or "",
        "room_name": o.room_name or venue_label(venue),
        "source": o.source or "manual",
        "locked": o.locked,
        "remark": o.remark,
        "course_id": course.id if course else None,
        "course_name": course.name if course else "",
        "course_code": course.code if course else "",
        "teacher_id": teacher.id if teacher else None,
        "teacher_name": teacher.name if teacher else "",
        "class_id": classroom.id if classroom else None,
        "class_name": classroom.name if classroom else "",
        # 合班标注：开课班级 ≥ 2 即合班，前端据此打「合班」标签并提示同步
        "open_classes": open_classes,
        "open_class_names": open_class_names,
        "is_merged": is_merged,
        "task_name": task.task_name if task else "",
        # 课序号在教学任务上（按班级情况设置）
        "section_no": (task.section_no if task else "") or "",
        "student_count": task.student_count if task else 0,
        # 全部任课老师（任课老师1 + 任课老师2）
        "teacher_names": _teacher_names_of(pl, task, db),
        "teacher_ids": list(tids),
        "program_names": (
            pl.get("program_names_by_task", {}).get(task.id)
            if task and pl.get("program_names_by_task")
            else (task_program_names(db, task) if task else "")
        ),
        "restriction": task.restriction if task else "",
        "target_label": (
            classroom.name if classroom
            else (task.task_name if task and task.task_name
                  else (task.section_no if task and task.section_no else "教学班"))
        ),
        "conflicts": (conflicts or {}).get(o.id, []),
    }
