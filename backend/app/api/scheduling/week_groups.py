"""排课周次组：排课单级别的周次预设，排课时套用。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin
from app.database import get_db
from app.models import ScheduleSheet, ScheduleWeekGroup, User

router = APIRouter()


class WeekGroupIn(BaseModel):
    name: str
    week_pattern: str
    sort_order: int = 0


class WeekGroupUpdate(BaseModel):
    name: str | None = None
    week_pattern: str | None = None
    sort_order: int | None = None


def _validate_pattern(pattern: str) -> str:
    """周次组必须是非空、只含 0/1 的位图。"""
    p = (pattern or "").strip()
    if not p or set(p) - {"0", "1"}:
        raise HTTPException(status_code=400, detail="周次位图格式不正确")
    if "1" not in p:
        raise HTTPException(status_code=400, detail="请至少选择一周")
    return p


def _validate_name(name: str) -> str:
    value = (name or "").strip()
    if not value:
        raise HTTPException(status_code=400, detail="周次组名称不能为空")
    return value


def _serialize(g: ScheduleWeekGroup) -> dict:
    return {
        "id": g.id,
        "sheet_id": g.sheet_id,
        "name": g.name,
        "week_pattern": g.week_pattern,
        "sort_order": g.sort_order,
    }


@router.get("/sheets/{sheet_id}/week-groups")
def list_week_groups(
    sheet_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """列出某排课单的全部周次组（按排序号升序）。"""
    rows = db.execute(
        select(ScheduleWeekGroup)
        .where(ScheduleWeekGroup.sheet_id == sheet_id)
        .order_by(ScheduleWeekGroup.sort_order, ScheduleWeekGroup.id)
    ).scalars().all()
    return {"items": [_serialize(g) for g in rows]}


@router.post("/sheets/{sheet_id}/week-groups")
def create_week_group(
    sheet_id: int,
    body: WeekGroupIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    if db.get(ScheduleSheet, sheet_id) is None:
        raise HTTPException(status_code=404, detail="排课单不存在")
    g = ScheduleWeekGroup(
        sheet_id=sheet_id,
        name=_validate_name(body.name),
        week_pattern=_validate_pattern(body.week_pattern),
        sort_order=body.sort_order,
    )
    db.add(g)
    db.commit()
    db.refresh(g)
    return _serialize(g)


@router.put("/week-groups/{group_id}")
def update_week_group(
    group_id: int,
    body: WeekGroupUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    g = db.get(ScheduleWeekGroup, group_id)
    if not g:
        raise HTTPException(status_code=404, detail="周次组不存在")
    if body.name is not None:
        g.name = _validate_name(body.name)
    if body.week_pattern is not None:
        g.week_pattern = _validate_pattern(body.week_pattern)
    if body.sort_order is not None:
        g.sort_order = body.sort_order
    db.commit()
    db.refresh(g)
    return _serialize(g)


@router.delete("/week-groups/{group_id}")
def delete_week_group(
    group_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    g = db.get(ScheduleWeekGroup, group_id)
    if not g:
        raise HTTPException(status_code=404, detail="周次组不存在")
    db.delete(g)
    db.commit()
    return {"ok": True}
