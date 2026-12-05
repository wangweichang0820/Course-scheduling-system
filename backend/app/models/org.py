from __future__ import annotations

from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.time_profile import ScheduleTimeProfile

from app.database import Base
from app.models.base import ExtraFieldsMixin

# 授课形式：排课与教学班的组织形式（区别于行政班级）
CLASS_FORM_OPTIONS = ["全日制", "非全日制周末班", "非全日制集中班"]
# 教师可承担的角色（一人可兼职多个角色）
TEACHER_ROLE_OPTIONS = ["授课教师", "导师", "班主任", "班级助理", "辅导员"]
# 学习方式
STUDY_MODE_OPTIONS = ["全日制", "非全日制", "不限"]
# 学生层次
EDU_LEVEL_OPTIONS = ["硕士", "博士", "本科", "其他"]


class Department(Base, ExtraFieldsMixin):
    """开课学院 / 教学单位。"""

    __tablename__ = "departments"

    code: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    # 学院 | 机关 | 研究院 | 其他
    type: Mapped[str] = mapped_column(String(32), default="学院", server_default="学院")
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    remark: Mapped[str] = mapped_column(Text, default="")


class Program(Base, ExtraFieldsMixin):
    """培养项目 / 学生分组：研究生按项目或人群限定选课（如「25级非全MEM周末一班」）。"""

    __tablename__ = "programs"

    code: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    # 专业 | 项目 | 班级组 | 其他
    type: Mapped[str] = mapped_column(String(32), default="项目", server_default="项目")
    # 硕士 | 博士
    edu_level: Mapped[str] = mapped_column(String(16), default="硕士", server_default="硕士")
    # 全日制 | 非全日制 | 不限
    study_mode: Mapped[str] = mapped_column(String(16), default="全日制", server_default="全日制")
    # 授课形式：全日制 | 非全日制周末班 | 非全日制集中班
    class_form: Mapped[str] = mapped_column(String(16), default="", server_default="")
    # 入学年级：25 表示 25 级
    grade: Mapped[str] = mapped_column(String(16), default="", server_default="")
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    remark: Mapped[str] = mapped_column(Text, default="")
    time_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("schedule_time_profiles.id", ondelete="SET NULL"), nullable=True, index=True
    )

    department_ref: Mapped["Department | None"] = relationship()
    time_profile: Mapped["ScheduleTimeProfile | None"] = relationship()


class Teacher(Base, ExtraFieldsMixin):
    """导师 / 教师信息。"""

    __tablename__ = "teachers"

    teacher_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    gender: Mapped[str] = mapped_column(String(8), default="", server_default="")
    # 职称：教授 / 副教授 / 讲师 / 助教
    title: Mapped[str] = mapped_column(String(32), default="", server_default="")
    # 角色（可多选，逗号分隔）：授课教师 / 导师 / 班主任 / 班级助理 / 辅导员
    roles: Mapped[str] = mapped_column(String(64), default="", server_default="")
    department: Mapped[str] = mapped_column(String(64), default="", server_default="")
    phone: Mapped[str] = mapped_column(String(32), default="", server_default="")
    email: Mapped[str] = mapped_column(String(128), default="", server_default="")
    office: Mapped[str] = mapped_column(String(64), default="", server_default="")
    research_area: Mapped[str] = mapped_column(String(255), default="", server_default="")
    is_mentor: Mapped[bool] = mapped_column(Integer, default=1, server_default="1")  # 1/0
    max_students: Mapped[int] = mapped_column(Integer, default=10, server_default="10")
    remark: Mapped[str] = mapped_column(Text, default="")

    department_ref: Mapped["Department | None"] = relationship()


class ClassRoom(Base, ExtraFieldsMixin):
    """班级信息。"""

    __tablename__ = "classrooms"

    name: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    grade: Mapped[str] = mapped_column(String(32), default="", server_default="")  # 2024级
    major: Mapped[str] = mapped_column(String(64), default="", server_default="")
    department: Mapped[str] = mapped_column(String(64), default="", server_default="")
    enroll_year: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    capacity: Mapped[int] = mapped_column(Integer, default=40, server_default="40")
    headteacher_id: Mapped[int | None] = mapped_column(
        ForeignKey("teachers.id", ondelete="SET NULL"), nullable=True
    )
    # 班级助理（一位教师对一个班级）
    assistant_id: Mapped[int | None] = mapped_column(
        ForeignKey("teachers.id", ondelete="SET NULL"), nullable=True
    )
    # 辅导员（一位辅导员可负责多个班级）
    counselor_id: Mapped[int | None] = mapped_column(
        ForeignKey("teachers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    classroom_location: Mapped[str] = mapped_column(String(64), default="", server_default="")
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    program_id: Mapped[int | None] = mapped_column(
        ForeignKey("programs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # 全日制 | 非全日制 | 不限
    study_mode: Mapped[str] = mapped_column(String(16), default="全日制", server_default="全日制")
    # 授课形式：全日制 | 非全日制周末班 | 非全日制集中班
    class_form: Mapped[str] = mapped_column(String(16), default="", server_default="")
    # 班级人数（在读学生数）
    student_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    remark: Mapped[str] = mapped_column(Text, default="")

    time_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("schedule_time_profiles.id", ondelete="SET NULL"), nullable=True, index=True
    )

    headteacher: Mapped["Teacher | None"] = relationship(foreign_keys=[headteacher_id])
    assistant: Mapped["Teacher | None"] = relationship(foreign_keys=[assistant_id])
    counselor: Mapped["Teacher | None"] = relationship(foreign_keys=[counselor_id])
    department_ref: Mapped["Department | None"] = relationship()
    program: Mapped["Program | None"] = relationship()
    time_profile: Mapped["ScheduleTimeProfile | None"] = relationship()


class Student(Base, ExtraFieldsMixin):
    """学生档案：基本信息 + 导师关联。

    学生表曾被排课系统自动创建（带 gender/id_card 等学籍字段），
    本次扩展补齐 Excel 导入所需的「方案学院 / 专业 / 录取类别 / 留学生 / 导师姓名」。
    schema.py 里 student 的字段定义决定哪些进列表 / 表单 / API 返回。
    """

    __tablename__ = "students"
    __table_args__ = (UniqueConstraint("student_no", name="uq_student_no"),)

    # ---- 学籍基本信息 ----
    student_no: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    gender: Mapped[str] = mapped_column(String(8), default="", server_default="")
    birth_date: Mapped[str | None] = mapped_column(nullable=True)
    id_card: Mapped[str] = mapped_column(String(32), default="", server_default="")
    phone: Mapped[str] = mapped_column(String(32), default="", server_default="")
    email: Mapped[str] = mapped_column(String(128), default="", server_default="")
    ethnicity: Mapped[str] = mapped_column(String(32), default="", server_default="")
    political_status: Mapped[str] = mapped_column(String(32), default="", server_default="")
    hometown: Mapped[str] = mapped_column(String(128), default="", server_default="")
    address: Mapped[str] = mapped_column(String(255), default="", server_default="")
    dorm: Mapped[str] = mapped_column(String(64), default="", server_default="")
    status: Mapped[str] = mapped_column(String(16), default="在学", server_default="在学")

    # ---- Excel 导入扩展字段（补齐） ----
    department: Mapped[str] = mapped_column(String(64), default="", server_default="")
    major: Mapped[str] = mapped_column(String(64), default="", server_default="")
    study_mode: Mapped[str] = mapped_column(String(16), default="", server_default="")
    admission_type: Mapped[str] = mapped_column(String(32), default="", server_default="")
    is_foreign: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    enroll_date: Mapped[str] = mapped_column(String(16), default="", server_default="")
    mentor_name: Mapped[str] = mapped_column(String(32), default="", server_default="")
    mentor_id: Mapped[int | None] = mapped_column(
        ForeignKey("teachers.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # ---- 班级 / 培养项目 ----
    class_id: Mapped[int | None] = mapped_column(
        ForeignKey("classrooms.id", ondelete="SET NULL"), nullable=True, index=True
    )
    program_id: Mapped[int | None] = mapped_column(
        ForeignKey("programs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    edu_level: Mapped[str] = mapped_column(String(16), default="", server_default="")
    grade: Mapped[str] = mapped_column(String(16), default="", server_default="")
    class_form: Mapped[str] = mapped_column(String(16), default="", server_default="")

    remark: Mapped[str] = mapped_column(Text, default="")

    mentor: Mapped["Teacher | None"] = relationship()
    classroom: Mapped["ClassRoom | None"] = relationship()
    program: Mapped["Program | None"] = relationship()
