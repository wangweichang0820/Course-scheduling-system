"""课表留言板：教师提出排课要求 / 意见，管理员查看并回复。

一条记录要么是教师的主留言（`parent_id = 0`），要么是管理员在它下面的回复
（`parent_id = 主留言 id`）。可见性由 `app/api/messages.py` 按角色强制：
教师只能看到本人主留言及其回复，管理员能看到全部。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import ExtraFieldsMixin

# 留言分类：要求（希望调整）/ 意见（建议改进）
CATEGORY_REQUEST = "要求"
CATEGORY_OPINION = "意见"
CATEGORY_OPTIONS = [CATEGORY_REQUEST, CATEGORY_OPINION, "其他"]

# 处理状态：待回复 -> 已回复 -> 已结案
STATUS_OPEN = "open"
STATUS_REPLIED = "replied"
STATUS_CLOSED = "closed"
STATUS_OPTIONS = [STATUS_OPEN, STATUS_REPLIED, STATUS_CLOSED]
STATUS_LABELS = {STATUS_OPEN: "待回复", STATUS_REPLIED: "已回复", STATUS_CLOSED: "已结案"}

# 正文长度上限（前端也按此限制）
CONTENT_MAX_LEN = 2000


class BoardMessage(Base, ExtraFieldsMixin):
    """留言板的一条留言或一条回复。"""

    __tablename__ = "board_messages"

    semester: Mapped[str] = mapped_column(String(32), default="", server_default="", index=True)
    # 教师提交时所处的班型筛选，仅作上下文展示
    class_form: Mapped[str] = mapped_column(String(32), default="", server_default="")

    # ---- 作者（登录账号 + 姓名冗余，方便管理员列表直接显示）----
    author_user: Mapped[str] = mapped_column(String(64), default="", server_default="", index=True)
    author_name: Mapped[str] = mapped_column(String(64), default="", server_default="")
    author_role: Mapped[str] = mapped_column(String(16), default="teacher", server_default="teacher")

    category: Mapped[str] = mapped_column(String(16), default=CATEGORY_OPINION,
                                          server_default=CATEGORY_OPINION)
    content: Mapped[str] = mapped_column(Text, default="")

    # 0 = 主留言；否则指向所属主留言 id
    parent_id: Mapped[int] = mapped_column(Integer, default=0, server_default="0", index=True)
    status: Mapped[str] = mapped_column(String(16), default=STATUS_OPEN,
                                        server_default=STATUS_OPEN, index=True)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
