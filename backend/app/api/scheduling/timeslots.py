"""节次作息配置与学期列表。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin
from app.database import get_db
from app.models import User
from app.services.scheduling import (
    DAYS,
    DEFAULT_TIMESLOTS,
    SECTION_OPTIONS,
    current_semester,
    get_timeslots,
    list_semesters,
    max_period,
    next_semester,
    reset_timeslots,
    save_timeslots,
    upcoming_semester,
)

router = APIRouter()


class TimeslotIn(BaseModel):
    period: int
    label: str = ""
    start: str = ""
    end: str = ""
    section: str = ""


class TimeslotsIn(BaseModel):
    items: list[TimeslotIn]


@router.get("/timeslots")
def timeslots(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """节次与时间配置（前端课表网格用，支持管理员自定义）。"""
    return {
        "timeslots": get_timeslots(db),
        "days": DAYS,
        "sections": SECTION_OPTIONS,
        "defaults": DEFAULT_TIMESLOTS,
        "max_period": max_period(db),
    }


@router.put("/timeslots")
def update_timeslots(
    payload: TimeslotsIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """保存节次时间配置（管理员）。"""
    try:
        items = save_timeslots(db, [i.model_dump() for i in payload.items])
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {
        "items": items,
        "max_period": max(items[-1]["period"], 1) if items else 0,
    }


@router.post("/timeslots/reset")
def restore_timeslots(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """恢复默认节次时间配置。"""
    try:
        items = reset_timeslots(db)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"items": items, "max_period": max_period(db)}


@router.get("/semesters")
def get_semesters(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """学期列表，附带当前学期与下一学期（新建教学班时默认选下一学期）。

    `upcoming` 是「已建记录的新学期」（晚于当前学期那批里最紧挨着的一个），没有新学期时为空串。
    """
    terms = list_semesters(db) or [""]
    cur = current_semester(db)
    return {
        "items": terms,
        "current": cur,
        "next": next_semester(db, cur),
        "upcoming": upcoming_semester(db, cur),
    }
