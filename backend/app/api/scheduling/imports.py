"""往年排课 Excel 导入与导入历史。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin
from app.config import settings
from app.database import get_db
from app.models import ScheduleImport, User

router = APIRouter()


@router.post("/import")
async def import_excel(
    file: UploadFile = File(...),
    dry_run: bool = Query(False, description="只解析统计，不写库"),
    db: Session = Depends(get_db),
    current: User = Depends(require_admin),
):
    """导入往年排课数据（教务导出的 Excel）。

    一行 = 一条已排好的上课时段；教学班按「课程号 + 课序号 + 学期」归并，
    周次保留为位图串（可表达不连续周次）。
    """
    if not file.filename or not file.filename.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="请上传 .xlsx 格式的排课表")
    content = await file.read()
    if len(content) > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail="文件过大")
    from app.services.schedule_import import import_schedule_excel

    try:
        result = import_schedule_excel(
            db,
            content,
            file_name=file.filename,
            created_by=current.username,
            dry_run=dry_run,
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"导入失败：{e}")
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("message", "导入失败"))
    return result


@router.get("/imports")
def import_history(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    rows = db.execute(
        select(ScheduleImport).order_by(ScheduleImport.id.desc()).limit(20)
    ).scalars().all()
    return {"items": [r.to_dict() for r in rows]}
