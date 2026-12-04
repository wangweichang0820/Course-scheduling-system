"""冲突体检的人工处理：忽略 / 回退。被忽略的问题不再进入体检列表。

体检每次重新计算，问题本身没有主键，因此用「学期 + 问题指纹（`item["key"]` 的哈希）」
作为匹配锚点：
- `split_ignored` 把已忽略的问题从体检结果里剔除，只返回待处理条目与被忽略条数；
- `set_action` 新增或覆盖一条忽略记录，同时保存问题快照；
- `revert_action` 删除记录，问题重新出现在体检列表里；
- `list_actions` 供「已忽略记录」页签查看与回退，即使原问题已因排课改动消失，
  快照仍在，可完整回看当时忽略了什么。
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ConflictAuditAction
from app.models.conflict_action import ACTION_IGNORED, ACTION_LABELS

VALID_ACTIONS = (ACTION_IGNORED,)


def key_hash(key: str) -> str:
    """问题指纹的稳定哈希，用作匹配键（指纹原文可能很长，不适合建索引）。"""
    return hashlib.sha1((key or "").encode("utf-8")).hexdigest()


def _json_safe_slots(item: dict[str, Any]) -> list[dict[str, Any]]:
    """涉及排课快照：周次集合转列表，其余字段原样留档。"""
    out: list[dict[str, Any]] = []
    for ref in item.get("slots") or []:
        if not isinstance(ref, dict):
            continue
        copy = {k: v for k, v in ref.items() if k != "weeks"}
        weeks = ref.get("weeks")
        copy["weeks"] = sorted(weeks) if isinstance(weeks, (set, frozenset)) else (weeks or [])
        out.append(copy)
    return out


def _dict(row: ConflictAuditAction) -> dict[str, Any]:
    return {
        "id": row.id,
        "semester": row.semester,
        "key": row.issue_key,
        "type": row.issue_type,
        "label": row.label,
        "severity": row.severity,
        "subject": row.subject,
        "message": row.message,
        "time_text": row.time_text,
        "slot_count": row.slot_count,
        "slots": row.slots or [],
        "action": row.action,
        "action_label": ACTION_LABELS.get(row.action, "已忽略"),
        "note": row.note,
        "operator": row.operator,
        "acted_at": row.acted_at.strftime("%Y-%m-%d %H:%M") if row.acted_at else "",
    }


def _ignored_hashes(db: Session, semester: str) -> dict[str, ConflictAuditAction]:
    """该学期所有已忽略记录，按指纹哈希索引。"""
    rows = db.execute(
        select(ConflictAuditAction).where(
            ConflictAuditAction.semester == semester,
            ConflictAuditAction.action.in_(VALID_ACTIONS),
        )
    ).scalars().all()
    return {r.key_hash: r for r in rows}


def split_ignored(
    db: Session, semester: str, items: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """把已忽略的问题从体检结果里剔除，返回（待处理条目, 被剔除条数）。"""
    ignored = _ignored_hashes(db, semester)
    if not ignored:
        return list(items), 0
    kept: list[dict[str, Any]] = []
    dropped = 0
    for item in items:
        if key_hash(item.get("key", "")) in ignored:
            dropped += 1
        else:
            kept.append(item)
    return kept, dropped


def set_action(
    db: Session, *, semester: str, item: dict[str, Any],
    note: str = "", operator: str = "",
) -> dict[str, Any]:
    """忽略一条问题；同一指纹重复操作时覆盖上一次的备注与快照。"""
    semester = (semester or "").strip()
    key = (item.get("key") or "").strip()
    if not semester:
        raise ValueError("请选择学期")
    if not key:
        raise ValueError("缺少问题标识，无法记录忽略结果")
    row = db.execute(
        select(ConflictAuditAction).where(
            ConflictAuditAction.semester == semester,
            ConflictAuditAction.key_hash == key_hash(key),
        )
    ).scalars().first()
    if row is None:
        row = ConflictAuditAction(semester=semester, key_hash=key_hash(key))
        db.add(row)
    row.issue_key = key[:1000]
    row.issue_type = (item.get("type") or "")[:64]
    row.label = (item.get("label") or "")[:64]
    row.severity = (item.get("severity") or "")[:16]
    row.subject = (item.get("subject") or "")[:255]
    row.message = item.get("message") or ""
    row.time_text = (item.get("time_text") or "")[:128]
    row.slot_count = int(item.get("slot_count") or len(item.get("slots") or []))
    row.slots = _json_safe_slots(item)
    row.action = ACTION_IGNORED
    row.note = (note or "").strip()[:500]
    row.operator = (operator or "").strip()[:64]
    row.acted_at = datetime.now()
    db.commit()
    db.refresh(row)
    return _dict(row)


def revert_action(db: Session, *, action_id: int | None = None,
                  semester: str = "", key: str = "") -> dict[str, Any]:
    """回退一条忽略记录，问题重新出现在体检列表里。"""
    row: ConflictAuditAction | None = None
    if action_id:
        row = db.get(ConflictAuditAction, action_id)
    elif semester and key:
        row = db.execute(
            select(ConflictAuditAction).where(
                ConflictAuditAction.semester == semester,
                ConflictAuditAction.key_hash == key_hash(key),
            )
        ).scalars().first()
    if row is None:
        return {"ok": True, "deleted": 0, "message": "该问题没有待回退的忽略记录"}
    db.delete(row)
    db.commit()
    return {"ok": True, "deleted": 1, "message": "已回退「已忽略」，问题重新出现在体检列表"}


def list_actions(
    db: Session, *, semester: str = "", severity: str = "",
) -> dict[str, Any]:
    """已忽略记录清单（按忽略时间倒序）；即使原问题已消失，快照仍完整可看。"""
    stmt = select(ConflictAuditAction).where(
        ConflictAuditAction.action.in_(VALID_ACTIONS))
    if semester:
        stmt = stmt.where(ConflictAuditAction.semester == semester)
    if severity in ("error", "warning"):
        stmt = stmt.where(ConflictAuditAction.severity == severity)
    stmt = stmt.order_by(ConflictAuditAction.acted_at.desc(), ConflictAuditAction.id.desc())
    rows = [_dict(r) for r in db.execute(stmt).scalars().all()]
    return {
        "total": len(rows),
        "items": rows,
        "semester_options": sorted({r["semester"] for r in rows if r["semester"]}),
    }
