from __future__ import annotations

from sqlalchemy import (
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import ExtraFieldsMixin


class Course(Base, ExtraFieldsMixin):
    """课程信息（培养方案中的课程，与学期的「教学班」区分）。"""

    __tablename__ = "courses"

    # 课程号（课程唯一标识；同一课程不同教学班用教学任务的课序号区分）
    code: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    # 必修 | 选修 | 通识 | 实践 | 公共课
    course_type: Mapped[str] = mapped_column(String(32), default="必修", server_default="必修")
    # 课程类别：学位课 / 非学位课 / 公共课 / 专业选修 ...
    course_category: Mapped[str] = mapped_column(String(32), default="", server_default="")
    credit: Mapped[float] = mapped_column(Numeric(4, 1), default=2.0, server_default="2.0")
    # 总学时（= 授课 + 实验 + 上机）
    hours: Mapped[int] = mapped_column(Integer, default=32, server_default="32")
    hours_lecture: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    hours_experiment: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    hours_computer: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    semester: Mapped[str] = mapped_column(String(32), default="", server_default="")
    department: Mapped[str] = mapped_column(String(64), default="", server_default="")
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    teacher_id: Mapped[int | None] = mapped_column(
        ForeignKey("teachers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    capacity: Mapped[int] = mapped_column(Integer, default=60, server_default="60")
    # 线下闭卷 | 线下开卷 | 作业考察 | 考试 | 考查
    exam_type: Mapped[str] = mapped_column(String(16), default="考试", server_default="考试")
    # 线下 | 线上 | 混合
    teaching_mode: Mapped[str] = mapped_column(String(16), default="线下", server_default="线下")
    remark: Mapped[str] = mapped_column(Text, default="")

    teacher: Mapped["Teacher | None"] = relationship(foreign_keys=[teacher_id])
    department_ref: Mapped["Department | None"] = relationship(foreign_keys=[department_id])
