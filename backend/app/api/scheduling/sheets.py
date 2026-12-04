"""排课单管理：同一班级下可并存多张排课单（排课单绑定学期，任务只能从该学期选）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin, staff_department_ids
from app.api.scheduling.common import sheet_or_404
from app.database import get_db
from app.models import ScheduleSheetTask, TeachingTask, User
from app.services.record_serialize import preload_for_list, serialize
from app.services.scheduling.progress import apply_progress, count_progress
from app.services.sheets import (
    copy_sheet,
    create_sheet,
    delete_sheets,
    list_sheets,
    serialize_sheet,
    set_sheet_tasks,
    update_sheet,
)

router = APIRouter()


class SheetIn(BaseModel):
    class_id: int | None = None
    name: str = ""
    # 绑定的学期：新建时必选，之后只能选该学期的教学任务
    semester: str = ""
    # 集中班专用：排课周次位图（创建时必选）；其他班型忽略
    week_pattern: str = ""
    remark: str = ""


class SheetRenameIn(BaseModel):
    name: str
    # 可一并调整归属（纠正排课单挂错班级）；None 表示保持不变
    class_id: int | None = None
    remark: str | None = None
    # 可一并调整绑定学期；None 表示保持不变
    semester: str | None = None
    # 可一并调整集中班排课周次；None 表示保持不变
    week_pattern: str | None = None


class SheetCopyIn(BaseModel):
    name: str = ""
    # 复制到哪个班级；None 表示沿用源排课单的班级
    class_id: int | None = None
    # 复制到哪个学期；None 表示沿用源排课单学期。
    # 教学任务按学期建，只有该学期下的任务及其排课记录会被带过来。
    semester: str | None = None


class SheetsDeleteIn(BaseModel):
    ids: list[int]


class SheetTasksIn(BaseModel):
    """整份覆盖：传什么就是最终选中的教学任务。"""
    task_ids: list[int] = []


@router.get("/sheets")
def sheets(
    class_id: int | None = None,
    class_form: str = "",
    semester: str = "",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """排课单列表（可按班级 / 授课形式 / 学期过滤），含班级名、授课形式、排课数、更新时间。

    学院教务员只能看到本院班级的排课单。
    """
    return {"items": list_sheets(
        db, class_id=class_id, class_form=class_form or None, semester=semester or None,
        department_ids=staff_department_ids(user),
    )}


@router.post("/sheets")
def add_sheet(
    payload: SheetIn,
    db: Session = Depends(get_db),
    current: User = Depends(require_admin),
):
    """新增空白排课单（同一班级内名称唯一）。"""
    try:
        sheet = create_sheet(
            db, payload.class_id, payload.name,
            remark=payload.remark, created_by=current.username,
            semester=payload.semester, week_pattern=payload.week_pattern,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return serialize_sheet(db, sheet)


@router.put("/sheets/{sheet_id}")
def rename_sheet_api(
    sheet_id: int,
    payload: SheetRenameIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """修改排课单：重命名，可一并调整班级归属（名称在目标班级内唯一）。"""
    try:
        sheet = update_sheet(
            db, sheet_id, payload.name,
            class_id=payload.class_id, remark=payload.remark,
            semester=payload.semester, week_pattern=payload.week_pattern,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return serialize_sheet(db, sheet)


@router.post("/sheets/{sheet_id}/copy")
def copy_sheet_api(
    sheet_id: int,
    payload: SheetCopyIn,
    db: Session = Depends(get_db),
    current: User = Depends(require_admin),
):
    """复制排课单：带已选教学任务与周次设置；所选学期下的排课记录一并复制。

    换学期时只带走该学期下的教学任务及其排课记录，新学期没有的任务留在源单。
    """
    try:
        sheet, meta = copy_sheet(
            db, sheet_id, payload.name,
            created_by=current.username, class_id=payload.class_id,
            semester=payload.semester,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {**serialize_sheet(db, sheet), **meta}


def _apply_sheet_progress(db: Session, items: list[dict], sheet_id: int) -> None:
    """按排课单口径重算已排次数/已排课时，保证与下方周课表网格一致。

    通用 serialize 按 task_id 统计该任务名下全部排课（跨排课单/班级），
    在排课单视图里会把其它单子的排课也算进来，这里覆盖为仅统计本单。
    """
    sessions, periods = count_progress(
        db, [i["id"] for i in items], sheet_id=sheet_id
    )
    apply_progress(items, sessions, periods)


@router.get("/sheets/{sheet_id}/tasks")
def sheet_tasks_api(
    sheet_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """该排课单已选中的教学任务（按选择顺序返回）。"""
    sheet_or_404(db, sheet_id)
    # 一次 JOIN 按选择顺序取任务（原来是先查 id 再 IN 查任务，两次往返）
    ordered = db.execute(
        select(TeachingTask)
        .join(ScheduleSheetTask, ScheduleSheetTask.task_id == TeachingTask.id)
        .where(ScheduleSheetTask.sheet_id == sheet_id)
        .order_by(ScheduleSheetTask.id)
    ).scalars().all()
    if not ordered:
        return {"items": [], "total": 0}
    preload = preload_for_list("teaching_task", db, ordered)
    items = [serialize("teaching_task", t, db, preload) for t in ordered]
    _apply_sheet_progress(db, items, sheet_id)
    return {"items": items, "total": len(items)}


@router.put("/sheets/{sheet_id}/tasks")
def set_sheet_tasks_api(
    sheet_id: int,
    payload: SheetTasksIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """整份覆盖该排课单选中的教学任务。

    排课单绑定学期后，只能选中与该学期一致的教学任务（防止选错学期的任务）。
    """
    sheet = sheet_or_404(db, sheet_id)
    if payload.task_ids:
        found = db.execute(
            select(TeachingTask).where(TeachingTask.id.in_(payload.task_ids))
        ).scalars().all()
        missing = set(payload.task_ids) - {t.id for t in found}
        if missing:
            raise HTTPException(status_code=400, detail=f"教学任务不存在：{sorted(missing)}")
        if sheet.semester:
            bad = sorted(t.id for t in found if (t.semester or "") != sheet.semester)
            if bad:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"排课单已绑定学期「{sheet.semester}」，"
                        f"不能选择其它学期的教学任务：{bad}"
                    ),
                )
    set_sheet_tasks(db, sheet_id, payload.task_ids)
    return {"items": sheet_tasks_api(sheet_id, db)["items"], "total": len(payload.task_ids)}


@router.post("/sheets/bulk-delete")
def delete_sheets_api(
    payload: SheetsDeleteIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """批量删除排课单，其下排课记录一并删除。"""
    deleted_slots = delete_sheets(db, payload.ids)
    return {"ok": True, "deleted_sheets": len(payload.ids), "deleted_slots": deleted_slots}
