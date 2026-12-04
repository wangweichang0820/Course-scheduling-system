"""排课导出：按教务「排课导入」模板输出 Excel。"""

from __future__ import annotations

import io
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.database import get_db
from app.models import ClassRoom, ScheduleSheet, ScheduleSlot, User
from app.services.schedule_export import (
    export_filename_label,
    export_schedule_xlsx,
)

router = APIRouter()

XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/export")
def export_schedule(
    sheet_id: int | None = None,
    class_form: str = "",
    semester: str = "",
    batch: str = "",
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """导出排课记录：传 sheet_id 导出一张排课单；否则按班型 + 学期合并导出。"""
    sheet: ScheduleSheet | None = None
    if sheet_id:
        sheet = db.get(ScheduleSheet, sheet_id)
        if sheet is None:
            raise HTTPException(status_code=404, detail="排课单不存在")
        sheets = [sheet]
    else:
        if not class_form or not semester:
            raise HTTPException(status_code=400, detail="请指定排课单，或同时指定授课形式与学期")
        sheets = list(db.execute(
            select(ScheduleSheet)
            .join(ClassRoom, ClassRoom.id == ScheduleSheet.class_id)
            .where(
                ClassRoom.class_form == class_form,
                ScheduleSheet.semester == semester,
            )
            .order_by(ScheduleSheet.class_id, ScheduleSheet.id)
        ).scalars().all())
        if not sheets:
            raise HTTPException(status_code=400, detail="该授课形式与学期下没有排课单")

    sheet_ids = [s.id for s in sheets]
    slot_count = db.execute(
        select(func.count()).select_from(ScheduleSlot)
        .where(ScheduleSlot.sheet_id.in_(sheet_ids))
    ).scalar() or 0
    if not slot_count:
        raise HTTPException(status_code=400, detail="所选排课单还没有排课记录")

    content = export_schedule_xlsx(db, sheet_ids, batch=batch)
    label = export_filename_label(db, sheet, class_form, semester)
    quoted = quote(f"排课导出_{label}_{date.today().isoformat()}.xlsx")
    return StreamingResponse(
        io.BytesIO(content),
        media_type=XLSX_MEDIA,
        headers={
            "Content-Disposition": f"attachment; filename=schedule-export.xlsx; filename*=UTF-8''{quoted}"
        },
    )
