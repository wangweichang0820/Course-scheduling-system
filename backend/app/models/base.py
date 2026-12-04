from __future__ import annotations

from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column


class ExtraFieldsMixin:
    """业务表统一携带的扩展字段（JSON）。

    配合 `field_definitions` 表使用：字段不固定时，直接在「字段配置」里加字段，
    值存在这里，无需改表结构。
    """

    extra: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=dict)
