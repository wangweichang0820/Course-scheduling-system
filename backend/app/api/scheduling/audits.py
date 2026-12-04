"""排课冲突体检接口：按学期全量扫描，返回待处理的错误与提醒，并支持忽略 / 回退。

- GET    /conflicts                ：体检结果，只含待处理问题（已忽略的不再出现）
- POST   /conflicts/actions        ：忽略一条问题（action=ignored），action=revert 时回退
- GET    /conflicts/actions        ：已忽略记录（含问题快照），供查看与回退
- DELETE /conflicts/actions/{id}   ：回退一条忽略记录
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin
from app.database import get_db
from app.models import User
from app.services.scheduling.audit import TYPE_META, audit_conflicts
from app.services.scheduling.audit_actions import (
    list_actions,
    revert_action,
    set_action,
)

router = APIRouter()


class ConflictActionIn(BaseModel):
    """一条处理动作：忽略 / 回退。item 为体检返回的问题原文（用于留档快照）。"""

    semester: str = ""
    action: str = ""
    key: str = ""
    note: str = ""
    item: dict[str, Any] | None = None


@router.get("/conflicts")
def conflicts(
    semester: str = "",
    class_form: str = "",
    types: str = "",
    severity: str = "",
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """学期冲突体检：跨排课单扫描教师/教室/重复排课等硬冲突，以及规则与数据提醒。"""
    semester = (semester or "").strip()
    if not semester:
        raise HTTPException(status_code=400, detail="请选择学期")
    wanted = {t.strip() for t in (types or "").split(",") if t.strip()}
    unknown = sorted(wanted - set(TYPE_META))
    if unknown:
        raise HTTPException(status_code=400, detail=f"未知的冲突类型：{', '.join(unknown)}")
    if severity and severity not in ("error", "warning"):
        raise HTTPException(status_code=400, detail="级别只能是 error 或 warning")
    return audit_conflicts(
        db, semester,
        class_form=(class_form or "").strip(),
        types=wanted or None,
        severity=severity,
    )


@router.get("/conflicts/actions")
def conflict_actions(
    semester: str = "",
    severity: str = "",
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """已忽略记录：忽略过的问题清单（含当时的问题快照）。"""
    if severity and severity not in ("error", "warning"):
        raise HTTPException(status_code=400, detail="级别只能是 error 或 warning")
    return list_actions(db, semester=(semester or "").strip(), severity=severity)


@router.post("/conflicts/actions")
def act_conflict(
    body: ConflictActionIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    """忽略一条冲突问题，或回退已有的忽略记录。"""
    action = (body.action or "ignored").strip()
    semester = (body.semester or "").strip()
    if action == "revert":
        if not body.key:
            raise HTTPException(status_code=400, detail="缺少问题标识，无法回退")
        return revert_action(db, semester=semester, key=body.key)
    if action != "ignored":
        raise HTTPException(status_code=400, detail="处理动作只能是 ignored 或 revert")
    item = body.item or {}
    if (item.get("key") or "") != body.key:
        raise HTTPException(status_code=400, detail="问题标识与快照不一致，请重新校验后再操作")
    if item.get("type") and item["type"] not in TYPE_META:
        raise HTTPException(status_code=400, detail=f"未知的冲突类型：{item['type']}")
    try:
        record = set_action(
            db,
            semester=semester,
            item=item or {"key": body.key},
            note=body.note,
            operator=user.full_name or user.username,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, "record": record, "message": "已忽略该问题，不再出现在体检列表"}


@router.delete("/conflicts/actions/{action_id}")
def remove_conflict_action(
    action_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """回退一条忽略记录，对应问题重新出现在体检列表里。"""
    return revert_action(db, action_id=action_id)
