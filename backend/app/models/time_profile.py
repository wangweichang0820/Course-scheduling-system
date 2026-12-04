from __future__ import annotations

from sqlalchemy import JSON, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import ExtraFieldsMixin


class ScheduleTimeProfile(Base, ExtraFieldsMixin):
    """排课时间模板：定义某类班级可在什么时间段排课。

    每个模板包含可用星期（allowed_weekdays）和可用节次区间
    （allowed_slot_ranges），前端排课网格和后端校验都据此判断。
    新增授课形式时，只需在数据库里加一条模板，无需改代码。
    """

    __tablename__ = "schedule_time_profiles"

    name: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    # 可用星期编号（MySQL 1-7，周一=1，周日=7），JSON 数组
    # 例：[1,2,3,4,5] 表示工作日，[6,7] 表示周末
    allowed_weekdays: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    # 可用节次区间，JSON 数组，每项是 [start_period, end_period]
    # 例：[[1,2],[3,4],[5,6],[7,8]] 表示 1-2、3-4、5-6、7-8 节均可用
    allowed_slot_ranges: Mapped[list[list[int]]] = mapped_column(JSON, nullable=False, default=list)
    default_weeks: Mapped[str] = mapped_column(String(32), default="", server_default="")
    # 系统预置模板不可删除、不可改名（is_system_default=1）
    is_system_default: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
