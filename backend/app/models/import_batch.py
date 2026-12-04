"""教学任务导入的中间表：Excel 解析结果先落这两张表，管理员确认后才写正式表。

`TaskImportBatch` 一次上传一个批次，`TaskImportRow` 存每行的原始文本与解析快照。
暂存行的校验只做只读匹配，自动创建的课程 / 教师等副作用推迟到确认入库时发生。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

# 批次状态
BATCH_PENDING = "pending"
BATCH_COMMITTED = "committed"
BATCH_DISCARDED = "discarded"
BATCH_STATUSES = [BATCH_PENDING, BATCH_COMMITTED, BATCH_DISCARDED]

# 行状态
ROW_PENDING = "pending"
ROW_COMMITTED = "committed"
ROW_SKIPPED = "skipped"
ROW_FAILED = "failed"


class TaskImportBatch(Base):
    """一次教学任务导入上传。"""

    __tablename__ = "task_import_batches"

    entity: Mapped[str] = mapped_column(String(32), default="teaching_task", server_default="teaching_task")
    # 导入入口锁定的授课形式（全日制 / 非全日制周末班 / 非全日制集中班），空表示未锁定
    class_form: Mapped[str] = mapped_column(String(16), default="", server_default="")
    file_name: Mapped[str] = mapped_column(String(255), default="", server_default="")
    semester: Mapped[str] = mapped_column(String(32), default="", server_default="", index=True)
    uploader: Mapped[str] = mapped_column(String(64), default="", server_default="")
    status: Mapped[str] = mapped_column(String(16), default=BATCH_PENDING, server_default=BATCH_PENDING, index=True)
    total_rows: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # 校验通过、可确认入库的行数
    valid_rows: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # 解析 / 校验失败，无法入库的行数
    invalid_rows: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    committed_rows: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    message: Mapped[str] = mapped_column(Text, default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    rows: Mapped[list["TaskImportRow"]] = relationship(
        back_populates="batch", cascade="all, delete-orphan", order_by="TaskImportRow.row_no"
    )


class TaskImportRow(Base):
    """导入批次里的一个暂存行。"""

    __tablename__ = "task_import_rows"

    batch_id: Mapped[int] = mapped_column(
        ForeignKey("task_import_batches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    row_no: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # Excel 原始文本，按字段 key 存储；确认入库时用它重新解析
    raw: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True, default=dict)
    # 供页面展示与人工核对的解析快照（含关联记录名称、将自动创建的对象）
    labels: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True, default=dict)
    # created | updated：按唯一键预判是新增还是覆盖已有教学班
    action: Mapped[str] = mapped_column(String(16), default="created", server_default="created")
    target_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default=ROW_PENDING, server_default=ROW_PENDING, index=True)
    error: Mapped[str] = mapped_column(Text, default="")
    committed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    batch: Mapped["TaskImportBatch"] = relationship(back_populates="rows")
