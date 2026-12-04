"""自动排课：预览接口（只算不落库）。

前端确认后把建议构造成 SlotBatchIn 走现有 PUT /slots/batch 保存，
冲突 / 课时 / 时间模板校验全部复用保存链路。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_admin
from app.models import User
from app.services.scheduling.auto_schedule import AutoOptions, run_auto_schedule

router = APIRouter()


class AutoScheduleOptionsIn(BaseModel):
    auto_assign_venue: bool = False
    avoid_periods: list[int] = []
    avoid_days: list[int] = []
    allow_over_hours: bool = False


class AutoSchedulePreviewIn(BaseModel):
    sheet_id: int
    # 要自动排的任务（空 = 排课单内全部任务中还有课时的）
    task_ids: list[int] = []
    options: AutoScheduleOptionsIn = AutoScheduleOptionsIn()


@router.post("/auto-schedule/preview")
def auto_schedule_preview(
    payload: AutoSchedulePreviewIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """生成自动排课建议（不落库）：建议清单 + 失败原因清单。"""
    try:
        return run_auto_schedule(
            db,
            payload.sheet_id,
            payload.task_ids or None,
            AutoOptions(
                auto_assign_venue=payload.options.auto_assign_venue,
                avoid_periods=payload.options.avoid_periods,
                avoid_days=payload.options.avoid_days,
                allow_over_hours=payload.options.allow_over_hours,
            ),
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
