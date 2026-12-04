from __future__ import annotations

from sqlalchemy import Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class User(Base):
    """系统登录账号。"""

    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(64), default="", server_default="")
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    # admin | teacher | viewer
    role: Mapped[str] = mapped_column(String(32), default="viewer", server_default="viewer")
    phone: Mapped[str] = mapped_column(String(32), default="", server_default="")
    email: Mapped[str] = mapped_column(String(128), default="", server_default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    order_no: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # 1 = 登录时提示修改密码（不强制；改密后自动清零）
    must_change_password: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
