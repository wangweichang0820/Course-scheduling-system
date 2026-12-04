"""排课 API 的公共小工具。"""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models import ScheduleSheet
from app.services.sheets import sheet_of


def sheet_or_404(db: Session, sheet_id: int) -> ScheduleSheet:
    """取排课单，不存在时转成 404（服务层的 ValueError → HTTP 状态码）。"""
    try:
        return sheet_of(db, sheet_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
