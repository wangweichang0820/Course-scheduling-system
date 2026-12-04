"""教学任务导入与确认接口：中间表批次查询、确认入库、排除行、作废与删除。

导入的教学任务先进中间表，管理员在这里核对后才会写入正式表。
只有已作废的批次允许物理删除中间数据，已入库的批次保留留档。

除了标准导入模板，这里还提供「课表网格识别」入口：把院系下发的学期课表
（一格多课、星期节次横排的那种）识别成教学任务，同样先进中间表。
"""

from __future__ import annotations

import io
import json
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin
from app.config import settings
from app.database import get_db
from app.models import User
from app.services.grid_import import recognize, stage_grid_import
from app.services.import_staging import (
    commit_batch,
    delete_batch,
    delete_batch_rows,
    discard_batch,
    get_batch,
    list_batches,
    pending_summary,
    skip_rows,
)
from app.services.location_import import build_template_xlsx, stage_location_import

router = APIRouter(prefix="/import-batches", tags=["导入与确认"])

XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class RowsIn(BaseModel):
    """确认 / 排除的行 id；为空表示整批。"""

    row_ids: list[int] = []


async def _read_xlsx(file: UploadFile) -> bytes:
    if not file.filename or not file.filename.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="请上传 .xlsx 格式的文件")
    content = await file.read()
    if len(content) > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail="文件过大")
    return content


@router.post("/grid-preview")
async def grid_preview(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """识别院系网格课表：只返回区块与预览行，不写任何表。"""
    content = await _read_xlsx(file)
    try:
        return recognize(db, content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/grid-import")
async def grid_import(
    file: UploadFile = File(...),
    mapping: str = Form("", description="JSON：{区块 key: [开课班级名]}"),
    semester: str = Form("", description="留空则用课表标题里识别到的学期"),
    db: Session = Depends(get_db),
    current: User = Depends(require_admin),
):
    """把识别结果提交到「导入与确认」中间表；正式表要等逐行确认后才写。"""
    content = await _read_xlsx(file)
    try:
        parsed_mapping = json.loads(mapping) if mapping else {}
        if not isinstance(parsed_mapping, dict):
            raise ValueError("开课班级映射格式不正确")
        clean = {
            str(k): [str(x) for x in (v or []) if str(x).strip()]
            for k, v in parsed_mapping.items()
        }
        return stage_grid_import(
            db, content, mapping=clean, semester=semester.strip(),
            file_name=file.filename or "", uploader=current.username,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"课表识别失败：{e}")


@router.get("/location-template")
def location_template(_: User = Depends(get_current_user)):
    """下载「上课地点导入模板」（填写说明 + 12 列空模板）。"""
    content = build_template_xlsx()
    quoted = quote(f"上课地点导入模板_{date.today().isoformat()}.xlsx")
    return StreamingResponse(
        io.BytesIO(content),
        media_type=XLSX_MEDIA,
        headers={
            "Content-Disposition": f"attachment; filename=location-template.xlsx; filename*=UTF-8''{quoted}"
        },
    )


@router.post("/location-import")
async def location_import(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current: User = Depends(require_admin),
):
    """上课地点导入：解析 + 七列严格匹配后进中间表，确认后才回写排课记录的地点字段。"""
    content = await _read_xlsx(file)
    try:
        return stage_location_import(
            db, content, file_name=file.filename or "", uploader=current.username,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"上课地点导入失败：{e}")


@router.get("/summary")
def summary(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """菜单徽标：还有多少待确认批次 / 行。"""
    return pending_summary(db)


@router.get("")
def batches(
    status: str = Query("", description="pending | committed | discarded，留空为全部"),
    entity: str = Query("", description="teaching_task | location_import，留空为全部"),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    return list_batches(db, status=status, entity=entity)


@router.get("/{batch_id}")
def detail(
    batch_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    try:
        return get_batch(db, batch_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/{batch_id}/commit")
def confirm(
    batch_id: int,
    body: RowsIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """确认入库：`row_ids` 为空表示整批确认。"""
    try:
        return commit_batch(db, batch_id, body.row_ids)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{batch_id}/skip")
def skip(
    batch_id: int,
    body: RowsIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """把选中的行标记为不入库。"""
    try:
        return skip_rows(db, batch_id, body.row_ids)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{batch_id}/discard")
def discard(
    batch_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    try:
        return discard_batch(db, batch_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{batch_id}/delete-rows")
def delete_rows(
    batch_id: int,
    body: RowsIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """删除已作废批次里选中的暂存行（只清中间表，不动正式表）。"""
    try:
        return delete_batch_rows(db, batch_id, body.row_ids)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{batch_id}")
def remove_batch(
    batch_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """删除已作废的批次及其全部暂存行；已入库的批次不允许删除。"""
    try:
        return delete_batch(db, batch_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
