"""冲突体检的人工处理记录：忽略按「学期 + 问题指纹」存档，可回退。

体检结果每次重新计算、没有主键，这里用 `issue_key`（校验类型 + 涉及排课记录 id）
的哈希定位同一条问题；同时保存当时的快照（校验项、说明、涉及排课），
即使后来排课改动导致该问题不再出现，「已忽略记录」仍能完整展示并回退。
被忽略的问题不再出现在冲突校验列表里。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

# 处理动作：忽略（判定为可接受，不再在体检列表里提醒）
ACTION_IGNORED = "ignored"
ACTION_LABELS = {ACTION_IGNORED: "已忽略"}


class ConflictAuditAction(Base):
    """一条冲突问题的人工处理记录。"""

    __tablename__ = "conflict_audit_actions"
    __table_args__ = (
        UniqueConstraint("semester", "key_hash", name="uq_conflict_action_semester_key"),
    )

    semester: Mapped[str] = mapped_column(String(32), default="", server_default="", index=True)
    # 问题指纹原文（type:slotIds:suffix），仅供展示与排查
    issue_key: Mapped[str] = mapped_column(String(1000), default="", server_default="")
    # 指纹哈希：体检结果与记录的唯一匹配键，避免超长 key 建索引
    key_hash: Mapped[str] = mapped_column(String(64), default="", server_default="", index=True)

    # ---- 问题快照 ----
    issue_type: Mapped[str] = mapped_column(String(64), default="", server_default="")
    label: Mapped[str] = mapped_column(String(64), default="", server_default="")
    severity: Mapped[str] = mapped_column(String(16), default="warning", server_default="warning")
    subject: Mapped[str] = mapped_column(String(255), default="", server_default="")
    message: Mapped[str] = mapped_column(Text, default="")
    time_text: Mapped[str] = mapped_column(String(128), default="", server_default="")
    slot_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # 涉及排课的展示快照（排课单 / 课程 / 班级 / 时间 / 教室）
    slots: Mapped[list | None] = mapped_column(JSON, nullable=True, default=list)

    # ---- 处理信息 ----
    action: Mapped[str] = mapped_column(String(16), default=ACTION_IGNORED,
                                        server_default=ACTION_IGNORED, index=True)
    note: Mapped[str] = mapped_column(String(500), default="", server_default="")
    operator: Mapped[str] = mapped_column(String(64), default="", server_default="")
    acted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
