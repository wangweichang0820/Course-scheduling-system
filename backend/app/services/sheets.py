"""排课单管理：同一班级下可并存多张排课单，名称在该班级内唯一。

排课记录（ScheduleSlot）通过 sheet_id 挂在排课单下，删除排课单时其下排课一并删除。
排课单绑定学期，教学任务只能从该学期中选择。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from app.models import (
    ClassRoom,
    ScheduleSheet,
    ScheduleSheetTask,
    ScheduleSlot,
    ScheduleTimeProfile,
    ScheduleWeekGroup,
    Semester,
    TeachingTask,
)
from app.services.scheduling.semester import semester_sort_key
from app.services.scheduling.weeks import weeks_from_pattern

# 非全日制集中班：排课单创建时指定周次，排课页按指定周次平铺展示
CONCENTRATED_FORM = "非全日制集中班"


def now_label() -> str:
    """排课单更新时间标签（总览页展示）。"""
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def touch(db: Session, sheet_id: int | None) -> None:
    """排课记录变化时刷新排课单的更新时间。"""
    if not sheet_id:
        return
    sheet = db.get(ScheduleSheet, sheet_id)
    if sheet is not None:
        sheet.updated_at = now_label()
        db.flush()


def sheet_of(db: Session, sheet_id: int) -> ScheduleSheet:
    sheet = db.get(ScheduleSheet, sheet_id)
    if sheet is None:
        raise ValueError("排课单不存在")
    return sheet


def _class_name(db: Session, class_id: int | None) -> str:
    if not class_id:
        return ""
    cls = db.get(ClassRoom, class_id)
    return cls.name if cls else ""


def _class_form(db: Session, class_id: int | None) -> str:
    """班级的授课形式（全日制 / 非全日制周末班 / 非全日制集中班），用于分子模块展示与过滤。"""
    if not class_id:
        return ""
    cls = db.get(ClassRoom, class_id)
    return (cls.class_form or "") if cls else ""


def _is_concentrated(db: Session, class_id: int | None) -> bool:
    """该班级是否为非全日制集中班。"""
    return _class_form(db, class_id) == CONCENTRATED_FORM


def _validate_week_pattern(db: Session, pattern: str, semester: str = "") -> str:
    """集中班排课周次校验：仅含 0/1、至少选一周、不超学期总周数。"""
    pattern = (pattern or "").strip()
    if set(pattern) - {"0", "1"}:
        raise ValueError("排课周次格式不正确")
    if "1" not in pattern:
        raise ValueError("请至少选择一个排课周次")
    total = 0
    if semester:
        sem = db.execute(
            select(Semester).where(Semester.code == semester)
        ).scalars().first()
        total = int(sem.weeks or 0) if sem else 0
    weeks = weeks_from_pattern(pattern)
    if total and weeks and max(weeks) > total:
        raise ValueError(f"排课周次超出学期总周数（第 {max(weeks)} 周 > 共 {total} 周）")
    return pattern


def _ensure_slots_within_weeks(db: Session, sheet: ScheduleSheet) -> None:
    """集中班调整排课周次时，已有排课不得落在被移除的周次内。"""
    allowed = set(weeks_from_pattern(sheet.week_pattern or ""))
    if not allowed:
        return
    slots = db.execute(
        select(ScheduleSlot).where(ScheduleSlot.sheet_id == sheet.id)
    ).scalars().all()
    for s in slots:
        outside = [w for w in weeks_from_pattern(s.week_pattern or "") if w not in allowed]
        if outside:
            raise ValueError(
                f"该排课单已有排课落在第 {min(outside)} 周，"
                "超出新指定的排课周次，请先调整或删除相关排课"
            )


def serialize_sheet(
    db: Session, s: ScheduleSheet, slot_count: int | None = None,
    classrooms: dict[int, ClassRoom] | None = None,
    task_count: int | None = None,
) -> dict[str, Any]:
    """排课单 -> 前端字典；slot_count / classrooms / task_count 为列表页批量预取结果。"""
    if slot_count is None:
        slot_count = db.execute(
            select(func.count()).select_from(ScheduleSlot).where(ScheduleSlot.sheet_id == s.id)
        ).scalar() or 0
    if task_count is None:
        task_count = db.execute(
            select(func.count()).select_from(ScheduleSheetTask)
            .where(ScheduleSheetTask.sheet_id == s.id)
        ).scalar() or 0
    if classrooms is not None and s.class_id in classrooms:
        cls = classrooms[s.class_id]
        class_name, class_form = cls.name, (cls.class_form or "")
        time_profile_id = cls.time_profile_id
    else:
        class_name, class_form = _class_name(db, s.class_id), _class_form(db, s.class_id)
        time_profile_id = None
        if s.class_id:
            cls2 = db.get(ClassRoom, s.class_id)
            if cls2:
                time_profile_id = cls2.time_profile_id
    # 携带该班级关联的时间模板（前端排课网格据此显示可用星期/节次）
    time_profile = None
    if time_profile_id:
        tp = db.get(ScheduleTimeProfile, time_profile_id)
        if tp:
            time_profile = {
                "id": tp.id,
                "name": tp.name,
                "allowed_weekdays": tp.allowed_weekdays or [],
                "allowed_slot_ranges": tp.allowed_slot_ranges or [],
                "default_weeks": tp.default_weeks or "",
            }
    return {
        "id": s.id,
        "class_id": s.class_id,
        "class_name": class_name,
        "class_form": class_form,
        "time_profile": time_profile,
        "semester": s.semester or "",
        "week_pattern": s.week_pattern or "",
        "name": s.name,
        "slot_count": slot_count,
        "task_count": task_count,
        "updated_at": s.updated_at or "",
        "created_by": s.created_by or "",
        "remark": s.remark or "",
    }


def list_sheets(
    db: Session, class_id: int | None = None, class_form: str | None = None,
    semester: str | None = None,
    department_ids: list[int] | None = None,
) -> list[dict[str, Any]]:
    """排课单列表；传入 class_form 时只返回该授课形式班级下的排课单（分子模块）；
    传入 semester 时只返回绑定该学期的排课单。

    department_ids 传入时只返回这些学院班级的排课单（学院教务员数据范围）；
    None 表示不限（admin）。空列表 = 无权限范围，返回空。

    排序：学期时间逆序（最新学期在前）→ 班级 id 升序 → 排课单 id 升序。
    排课数与班级信息按批查询（一次聚合 + 一次 IN），不再逐张查库。
    """
    stmt = select(ScheduleSheet)
    if class_id:
        stmt = stmt.where(ScheduleSheet.class_id == class_id)
    if department_ids is not None:
        if not department_ids:
            return []
        dept_class_ids = db.execute(
            select(ClassRoom.id).where(ClassRoom.department_id.in_(department_ids))
        ).scalars().all()
        if not dept_class_ids:
            return []
        stmt = stmt.where(ScheduleSheet.class_id.in_(dept_class_ids))
    if class_form:
        class_ids = db.execute(
            select(ClassRoom.id).where(ClassRoom.class_form == class_form)
        ).scalars().all()
        if not class_ids:
            return []
        stmt = stmt.where(ScheduleSheet.class_id.in_(class_ids))
    if semester:
        stmt = stmt.where(ScheduleSheet.semester == semester)
    # 基线顺序：班级 + 排课单 id（稳定，便于下面二次排序时同级保持原序）
    stmt = stmt.order_by(ScheduleSheet.class_id, ScheduleSheet.id)
    sheets = db.execute(stmt).scalars().all()
    # 列表展示顺序：学期时间逆序（最新学期在前）→ 班级顺序 → 排课单 id。
    # 学期不能直接按标识排序（同一学年内字典序「秋季 > 春季」与实际开课顺序相反），
    # 统一走 semester_sort_key；两次稳定排序实现「主键降序 + 次键升序」。
    sheets = sorted(sheets, key=lambda s: (s.class_id or 0, s.id))
    sheets = sorted(sheets, key=lambda s: semester_sort_key(s.semester or ""), reverse=True)
    if not sheets:
        return []
    sheet_ids = [s.id for s in sheets]
    count_by_sheet = dict(
        db.execute(
            select(ScheduleSlot.sheet_id, func.count())
            .where(ScheduleSlot.sheet_id.in_(sheet_ids))
            .group_by(ScheduleSlot.sheet_id)
        ).all()
    )
    tasks_by_sheet = dict(
        db.execute(
            select(ScheduleSheetTask.sheet_id, func.count())
            .where(ScheduleSheetTask.sheet_id.in_(sheet_ids))
            .group_by(ScheduleSheetTask.sheet_id)
        ).all()
    )
    class_ids = {s.class_id for s in sheets if s.class_id}
    classrooms = {
        c.id: c for c in db.execute(
            select(ClassRoom).where(ClassRoom.id.in_(class_ids))
        ).scalars().all()
    } if class_ids else {}
    return [
        serialize_sheet(
            db, s, slot_count=count_by_sheet.get(s.id, 0), classrooms=classrooms,
            task_count=tasks_by_sheet.get(s.id, 0),
        )
        for s in sheets
    ]


def _ensure_name_unique(db: Session, class_id: int | None, name: str,
                        exclude_id: int | None = None) -> None:
    """同一班级下排课单名称不能重复。"""
    stmt = select(ScheduleSheet).where(
        ScheduleSheet.name == name,
    )
    if class_id is None:
        stmt = stmt.where(ScheduleSheet.class_id.is_(None))
    else:
        stmt = stmt.where(ScheduleSheet.class_id == class_id)
    if exclude_id:
        stmt = stmt.where(ScheduleSheet.id != exclude_id)
    if db.execute(stmt).scalars().first():
        raise ValueError(f"该班级下已存在同名排课单「{name}」")


def create_sheet(
    db: Session, class_id: int | None, name: str,
    remark: str = "", created_by: str = "", semester: str = "",
    week_pattern: str = "",
) -> ScheduleSheet:
    name = (name or "").strip() or "排课单1"
    if class_id is None:
        raise ValueError("请选择班级")
    if db.get(ClassRoom, class_id) is None:
        raise ValueError("班级不存在")
    _ensure_name_unique(db, class_id, name)
    # 集中班：创建时必须指定排课周次；其他班型忽略该参数（恒为空，走周次组）
    weeks = ""
    if _is_concentrated(db, class_id):
        weeks = _validate_week_pattern(db, week_pattern, semester)
    sheet = ScheduleSheet(
        class_id=class_id, name=name,
        updated_at=now_label(), remark=remark, created_by=created_by,
        semester=(semester or "").strip(), week_pattern=weeks,
    )
    db.add(sheet)
    db.commit()
    return sheet


def update_sheet(
    db: Session, sheet_id: int, name: str,
    class_id: int | None = None, remark: str | None = None,
    semester: str | None = None, week_pattern: str | None = None,
) -> ScheduleSheet:
    """修改排课单：名称必填，班级 / 学期 / 集中班排课周次可一并调整。

    传入 None 表示保持不变；修改后在目标班级下做名称唯一性校验。
    集中班调整周次时校验已有排课不落在被移除的周次内。
    """
    sheet = sheet_of(db, sheet_id)
    name = (name or "").strip()
    if not name:
        raise ValueError("排课名称不能为空")
    if class_id is not None:
        if class_id and db.get(ClassRoom, class_id) is None:
            raise ValueError("班级不存在")
        new_class_id = class_id
    else:
        new_class_id = sheet.class_id
    _ensure_name_unique(db, new_class_id, name, exclude_id=sheet.id)
    sheet.name = name
    sheet.class_id = new_class_id
    if remark is not None:
        sheet.remark = remark
    if semester is not None:
        sheet.semester = (semester or "").strip()
    if week_pattern is not None:
        if _is_concentrated(db, new_class_id):
            sheet.week_pattern = _validate_week_pattern(
                db, week_pattern, sheet.semester
            )
            _ensure_slots_within_weeks(db, sheet)
        else:
            # 非集中班不启用排课单级周次
            sheet.week_pattern = ""
    sheet.updated_at = now_label()
    db.commit()
    return sheet


def copy_sheet(
    db: Session, sheet_id: int, name: str = "", created_by: str = "",
    class_id: int | None = None, semester: str | None = None,
) -> tuple[ScheduleSheet, dict[str, Any]]:
    """复制排课单：可选目标学期，并把该学期下的排课记录一并带走。

    - 学期默认沿用源排课单（`semester=None`）；传空串表示明确留空。
    - 教学任务是按学期建的，所以换学期时只复制「属于新学期」的教学任务，
      这些任务名下的排课记录一起带过来；新学期里没有的任务与其排课留在源单，
      不做跨学期挪课，也不新建教学任务或课程。
    - 周次组（全日制 / 周末班）只在源、目标学期一致时复制，换学期需要重设；
      集中班的排课单周次与班级排课习惯相关，始终带过来并按新学期总周数校验。
    - 可指定目标班级（默认源排课单所在班级）；教学任务按班型归类，
      因此只允许复制到同一班型的班级。换班级时，原本挂在源班级下的排课
      记录改挂到目标班级（合班里其它班级的记录保持原样）。

    返回 (新排课单, 复制统计)。
    """
    src = sheet_of(db, sheet_id)
    target_class_id = src.class_id
    if class_id and class_id != src.class_id:
        if db.get(ClassRoom, class_id) is None:
            raise ValueError("班级不存在")
        if _class_form(db, class_id) != _class_form(db, src.class_id):
            raise ValueError("只能复制到同一班型的班级")
        target_class_id = class_id
    name = (name or "").strip() or f"{src.name}-副本"
    _ensure_name_unique(db, target_class_id, name)

    src_semester = src.semester or ""
    target_semester = src_semester if semester is None else (semester or "").strip()
    if target_semester and db.execute(
        select(Semester).where(Semester.code == target_semester)
    ).scalars().first() is None:
        raise ValueError(f"学期「{target_semester}」不存在，请先在「学年学期与校历」中维护")
    same_semester = target_semester == src_semester

    # 集中班：排课单周次始终带过来，但要落在新学期总周数内
    weeks = ""
    if _is_concentrated(db, target_class_id) and (src.week_pattern or ""):
        weeks = _validate_week_pattern(db, src.week_pattern, target_semester)

    sheet = ScheduleSheet(
        class_id=target_class_id,
        name=name,
        semester=target_semester,
        week_pattern=weeks,
        updated_at=now_label(),
        created_by=created_by,
    )
    db.add(sheet)
    db.flush()

    task_ids = list(db.execute(
        select(ScheduleSheetTask.task_id)
        .where(ScheduleSheetTask.sheet_id == sheet_id)
        .order_by(ScheduleSheetTask.id)
    ).scalars().all())
    if target_semester and task_ids:
        task_semester = dict(db.execute(
            select(TeachingTask.id, TeachingTask.semester)
            .where(TeachingTask.id.in_(task_ids))
        ).all())
        kept_task_ids = [
            tid for tid in task_ids if (task_semester.get(tid) or "") == target_semester
        ]
    else:
        kept_task_ids = task_ids
    for task_id in kept_task_ids:
        db.add(ScheduleSheetTask(sheet_id=sheet.id, task_id=task_id))

    week_groups = []
    if same_semester:
        week_groups = db.execute(
            select(ScheduleWeekGroup)
            .where(ScheduleWeekGroup.sheet_id == sheet_id)
            .order_by(ScheduleWeekGroup.sort_order, ScheduleWeekGroup.id)
        ).scalars().all()
    for g in week_groups:
        db.add(ScheduleWeekGroup(
            sheet_id=sheet.id, name=g.name,
            week_pattern=g.week_pattern, sort_order=g.sort_order,
        ))

    slots = db.execute(
        select(ScheduleSlot).where(ScheduleSlot.sheet_id == sheet_id)
        .order_by(ScheduleSlot.id)
    ).scalars().all()
    kept_slot_rows = [s for s in slots if s.task_id in set(kept_task_ids)]
    slot_columns = [
        c.key for c in inspect(ScheduleSlot).mapper.column_attrs if c.key != "id"
    ]
    for s in kept_slot_rows:
        data = {k: getattr(s, k) for k in slot_columns if k != "sheet_id"}
        # 换班级复制时，原本挂在源班级（或未指定班级）的排课改挂到目标班级
        if target_class_id != src.class_id and (s.class_id in (None, src.class_id)):
            data["class_id"] = target_class_id
        db.add(ScheduleSlot(sheet_id=sheet.id, **data))

    db.commit()
    db.refresh(sheet)
    meta = {
        "copied_tasks": len(kept_task_ids),
        "skipped_tasks": len(task_ids) - len(kept_task_ids),
        "copied_slots": len(kept_slot_rows),
        "skipped_slots": len(slots) - len(kept_slot_rows),
        "copied_week_groups": len(week_groups),
        "same_semester": same_semester,
    }
    return sheet, meta


def set_sheet_tasks(db: Session, sheet_id: int, task_ids: list[int]) -> int:
    """整份覆盖排课单选中的教学任务，返回最终数量。

    被移除任务在该排课单下的排课记录一并删除，避免课表出现
    「已选任务」里没有的课程（历史覆盖式保存遗留的孤立数据）。
    """
    sheet_of(db, sheet_id)
    wanted = [int(i) for i in dict.fromkeys(task_ids or [])]  # 去重且保序
    existing = set(db.execute(
        select(ScheduleSheetTask.task_id).where(ScheduleSheetTask.sheet_id == sheet_id)
    ).scalars().all())
    removed = existing - set(wanted)
    if removed:
        db.execute(
            ScheduleSlot.__table__.delete().where(
                ScheduleSlot.sheet_id == sheet_id,
                ScheduleSlot.task_id.in_(removed),
            )
        )
    db.execute(
        ScheduleSheetTask.__table__.delete().where(ScheduleSheetTask.sheet_id == sheet_id)
    )
    for tid in wanted:
        db.add(ScheduleSheetTask(sheet_id=sheet_id, task_id=tid))
    db.commit()
    return len(wanted)


def delete_sheets(db: Session, sheet_ids: list[int]) -> int:
    """批量删除排课单（其下排课记录随外键级联删除）。"""
    if not sheet_ids:
        return 0
    sheets = db.execute(
        select(ScheduleSheet).where(ScheduleSheet.id.in_(sheet_ids))
    ).scalars().all()
    slot_count = db.execute(
        select(func.count()).select_from(ScheduleSlot)
        .where(ScheduleSlot.sheet_id.in_([s.id for s in sheets]))
    ).scalar() or 0
    for s in sheets:
        db.delete(s)
    db.commit()
    return slot_count
