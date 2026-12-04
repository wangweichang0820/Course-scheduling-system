"""排课记录的查询、预检与增删改。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin, require_staff, resolve_teacher
from app.api.scheduling.common import sheet_or_404
from app.database import get_db
from app.models import ClassRoom, ScheduleSheet, ScheduleSlot, TeachingTask, User
from app.services.scheduling import (
    detect_conflicts,
    find_all_conflicts,
    get_overview,
    get_timetable,
    serialize_slot,
    slot_class_id,
)
from app.services.scheduling.progress import refresh_task_statuses
from app.services.scheduling.slot_ops import (
    NON_COLUMN_KEYS,
    conflict_text,
    normalized_candidate,
    save_slot_batch,
    sync_merged_task,
)
from app.services.sheets import touch

router = APIRouter()


class SlotIn(BaseModel):
    task_id: int
    semester: str = ""
    # 排课归属的班级（班级排课页面会带上；留空表示沿用教学任务上的班级）
    class_id: int | None = None
    # 归属的排课单（排课单编辑模式下必带，冲突检测也只在该单内进行）
    sheet_id: int | None = None
    day_of_week: int = 1
    start_period: int = 1
    end_period: int = 2
    venue_id: int | None = None
    start_week: int = 1
    end_week: int = 16
    week_type: str = "全部"
    # 周次位图（每位一周），优先于 start_week / end_week
    week_pattern: str = ""
    class_location: str = ""
    online_url: str = ""
    campus: str = ""
    building: str = ""
    room_name: str = ""
    locked: int = 0
    remark: str = ""
    # 明知冲突也要保存（管理员手动调整时使用）
    force: bool = False
    # 编辑时排除自身，避免与自己判冲突
    exclude_id: int | None = None


class SlotBatchItem(BaseModel):
    """周课表网格里的一条排课：某任务在某个星期几的第 N~M 节。"""
    task_id: int
    day_of_week: int = 1
    start_period: int = 1
    end_period: int = 2
    # 周次位图：默认取该教学任务自身的周次
    week_pattern: str = ""
    # 上课地点（新增排课时可一并写入；留空则保存后由「设置上课地点」补填）
    venue_id: int | None = None
    campus: str = ""
    building: str = ""
    room_name: str = ""
    class_location: str = ""
    # 记录来源：manual 手动排课 / auto 自动排课（移动已保存记录时透传）
    source: str = "manual"
    # 移动已保存记录（前端拆成删旧 + 建新）时透传，避免丢失锁定 / 备注 / 线上地址
    locked: int = 0
    remark: str = ""
    online_url: str = ""


class SlotBatchIn(BaseModel):
    sheet_id: int | None = None
    class_id: int | None = None
    # 本次要删除的排课记录（只允许删本排课单内的）
    delete_ids: list[int] = []
    create: list[SlotBatchItem] = []
    # 明知教师时间冲突仍要保存（前端已二次确认；同一时段排多门课的场景）
    force: bool = False
    # 明知超出教学任务总学时仍要保存（前端已二次确认）
    allow_over_hours: bool = False


def _ensure_sheet(db: Session, sheet_id: int | None) -> None:
    if sheet_id:
        sheet_or_404(db, sheet_id)


@router.put("/slots/batch")
def save_slots(
    payload: SlotBatchIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_staff),
):
    """周课表一次性保存：按提交的清单删除 + 新增。

    周课表编辑是「先在网格上摆好再一次性保存」，所以这里不做完整冲突校验，
    只拦截硬冲突（同一任务重复排课、超课时、教师 / 教室时间冲突）。
    删除只允许命中本排课单内的记录。

    同一时间允许多门「不同」教学任务并存（如学生按兴趣选课），
    但「同一」教学任务不允许在同一时间重复排。
    """
    _ensure_sheet(db, payload.sheet_id)
    try:
        return save_slot_batch(db, payload)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/overview")
def overview(
    semester: str = "",
    sheet_id: int | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return get_overview(db, semester, sheet_id=sheet_id)


@router.get("/classes")
def list_classes(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """班级下拉（我的课表按班级筛选）：只给 id / 名称 / 授课形式，教师账号也可读取。"""
    rows = db.execute(
        select(ClassRoom).order_by(ClassRoom.id)
    ).scalars().all()
    return {
        "items": [
            {
                "value": c.id,
                "label": "-".join(x for x in (c.grade, c.study_mode, c.name) if x),
                "name": c.name or "",
                "class_form": c.class_form or "",
            }
            for c in rows
        ]
    }


@router.get("/timetable")
def timetable(
    semester: str = "",
    view: str = "class",
    ref_id: int | None = None,
    sheet_id: int | None = None,
    week: int | None = None,
    class_form: str = "",
    class_id: int | None = None,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """周课表：view = class | teacher | venue | all。

    指定 sheet_id 时只返回该排课单的排课（排课单编辑模式）。
    指定 week 时只返回该教学周实际上课的安排（按排课的周次位图判断，不看节假日校历）。
    指定 class_form 时只返回该授课形式班级的排课（「我的课表」按班型筛选）。
    教师角色固定为「本人课表」视角：别人的课程只返回时间位置并标记 masked，
    由前端画成遮盖色块，避免看到他人课程信息。
    教师另可用 class_id 限定只看某个班级的课表（仍只暴露本人课程详情）。
    """
    mask_teacher_id = None
    teacher = resolve_teacher(db, current)
    if teacher is not None:
        view = "class" if class_id else "teacher"
        ref_id = class_id if class_id else teacher.id
        mask_teacher_id, sheet_id = teacher.id, None
    return get_timetable(
        db, semester, view, ref_id, mask_teacher_id=mask_teacher_id,
        sheet_id=sheet_id, week=week, class_form=class_form,
    )


@router.get("/timetables")
def timetables(
    semester: str = "",
    class_form: str = "",
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """本学期全部班级的课表，按班级分组一次返回（「我的课表」多班级简版列表）。

    教师账号沿用本人视角：他人课程只给时间位置（masked），且本人一节未排的班级不返回；
    管理员拿到全部班级的完整明细。周次不做筛选（简版列表合并全部周次，
    逐周完整课表由前端按周次位图展开）。
    """
    teacher = resolve_teacher(db, current)
    mask_teacher_id = teacher.id if teacher else None
    return get_timetable(
        db, semester,
        view="teacher" if mask_teacher_id else "all",
        ref_id=mask_teacher_id,
        mask_teacher_id=mask_teacher_id,
        class_form=class_form,
        group_by_class=True,
    )


@router.post("/slots")
def create_slot(
    payload: SlotIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_staff),
):
    task = db.get(TeachingTask, payload.task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="教学任务不存在")
    _ensure_sheet(db, payload.sheet_id)
    semester = payload.semester or task.semester
    cand = normalized_candidate(db, payload, task, semester)

    conflicts = detect_conflicts(db, cand, semester=semester)
    if conflicts and not payload.force:
        raise HTTPException(status_code=409, detail=f"排课冲突：{conflict_text(conflicts)}")

    slot = ScheduleSlot(**{k: v for k, v in cand.items() if k not in NON_COLUMN_KEYS})
    db.add(slot)
    db.commit()
    db.refresh(slot)
    touch(db, payload.sheet_id)
    db.commit()
    refresh_task_statuses(db, [task.id])

    return {
        "item": serialize_slot(db, slot, find_all_conflicts(db, semester, sheet_id=payload.sheet_id)),
    }


@router.put("/slots/{slot_id}")
def update_slot(
    slot_id: int,
    payload: SlotIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_staff),
):
    slot = db.get(ScheduleSlot, slot_id)
    if slot is None:
        raise HTTPException(status_code=404, detail="排课记录不存在")
    # 部分字段更新：未显式传入的字段沿用原记录，避免被模型默认值覆盖
    # （例如只改上课地点时，不能把星期/节次/周次重置为默认值）
    sent = payload.model_dump(exclude_unset=True)
    payload = payload.model_copy(update={
        k: getattr(slot, k) for k in SlotIn.model_fields
        if k not in sent and k not in NON_COLUMN_KEYS and hasattr(slot, k)
    })
    old_task_id = slot.task_id
    task = db.get(TeachingTask, payload.task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="教学任务不存在")
    semester = payload.semester or slot.semester or task.semester
    cand = normalized_candidate(db, payload, task, semester)

    conflicts = detect_conflicts(db, cand, semester=semester, exclude_id=slot_id)
    if conflicts and not payload.force:
        raise HTTPException(status_code=409, detail=f"排课冲突：{conflict_text(conflicts)}")

    for k, v in cand.items():
        if k not in NON_COLUMN_KEYS:
            setattr(slot, k, v)
    db.flush()
    # 合班任务：改地点/时间后同步到其它合班排课单
    merged_sync = sync_merged_task(db, task.id, slot.sheet_id, semester)
    db.commit()
    db.refresh(slot)
    touch(db, slot.sheet_id)
    db.commit()
    refresh_task_statuses(db, {old_task_id, task.id})
    return {
        "item": serialize_slot(
            db, slot, find_all_conflicts(db, semester, sheet_id=slot.sheet_id)
        ),
        "merged_sync": merged_sync,
    }


@router.delete("/slots/{slot_id}")
def delete_slot(
    slot_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_staff),
):
    slot = db.get(ScheduleSlot, slot_id)
    if slot is None:
        raise HTTPException(status_code=404, detail="排课记录不存在")
    task_id = slot.task_id
    sheet_id = slot.sheet_id
    sheet = db.get(ScheduleSheet, sheet_id) if sheet_id else None
    semester = slot.semester or (sheet.semester if sheet else "")
    db.delete(slot)
    db.flush()
    # 合班任务：删除一条排课也同步到其它合班排课单
    merged_sync = sync_merged_task(db, task_id, sheet_id, semester)
    db.commit()
    touch(db, sheet_id)
    db.commit()
    refresh_task_statuses(db, [task_id])
    return {"ok": True, "merged_sync": merged_sync}


@router.delete("/slots")
def clear_slots(
    semester: str = "",
    keep_locked: bool = True,
    class_id: int | None = None,
    sheet_id: int | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_staff),
):
    """清空排课结果（默认保留已锁定的安排）。

    指定 sheet_id 时只清空该排课单下的排课（排课单编辑页用）；
    否则可按 class_id 清空该班级全部排课单的排课。
    """
    stmt = select(ScheduleSlot)
    if sheet_id:
        stmt = stmt.where(ScheduleSlot.sheet_id == sheet_id)
    if semester:
        stmt = stmt.where(ScheduleSlot.semester == semester)
    candidates = list(db.execute(stmt).scalars().all())
    if class_id:
        task_ids = {s.task_id for s in candidates if s.task_id}
        tasks = {
            t.id: t for t in db.execute(
                select(TeachingTask).where(TeachingTask.id.in_(task_ids))
            ).scalars().all()
        } if task_ids else {}
        candidates = [
            s for s in candidates
            if slot_class_id(db, s, tasks.get(s.task_id)) == class_id
        ]
    affected: set[int] = set()
    count = 0
    for s in candidates:
        if keep_locked and s.locked:
            continue
        affected.add(s.task_id)
        db.delete(s)
        count += 1
    db.commit()
    if sheet_id:
        touch(db, sheet_id)
        db.commit()
    # 只有被删过排课的教学任务状态可能变化，不必全表重算
    refresh_task_statuses(db, affected)
    return {"ok": True, "deleted": count}
