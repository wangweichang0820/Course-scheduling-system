from __future__ import annotations

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import ExtraFieldsMixin

# 教室类型
ROOM_TYPE_OPTIONS = ["普通教室", "多媒体教室", "阶梯教室", "实验室", "机房", "语音室", "体育场馆"]
# 周次类型
WEEK_TYPE_OPTIONS = ["全部", "单周", "双周"]
# 教学任务状态
TASK_STATUS_OPTIONS = ["待排", "部分已排", "已排完", "已发布"]
# 上课形态：线下（占教室）/ 线上（腾讯会议等）/ 实践（不占教室）
TEACHING_MODE_OPTIONS = ["线下", "线上", "实践", "其他"]
# 校区不是枚举，由使用者自行填写，这里只约定新增时的默认值
DEFAULT_CAMPUS = "主校区"


class Semester(Base, ExtraFieldsMixin):
    """学年学期。

    `code` 是全系统唯一的学期标识（课程、教学任务、排课等表的 semester 字段
    都以它做精确匹配），语义为「学年 + 季节」，如 `2026-2027 秋季`。
    该值由 `academic_year`（学年）与 `term_name`（季节：秋季/春季/夏季）自动拼接，
    不再由用户单独填写。
    """

    __tablename__ = "semesters"

    # 学期标识：学年 + 季节，如 "2026-2027 秋季"
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    academic_year: Mapped[str] = mapped_column(String(16), default="", server_default="", index=True)
    # 学期序号：1=秋季 2=春季 3=夏季
    term_no: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # 季节：秋季 / 春季 / 夏季
    term_name: Mapped[str] = mapped_column(String(32), default="", server_default="")
    # 学期总周数（周次串长度，常见 24）
    weeks: Mapped[int] = mapped_column(Integer, default=24, server_default="24")
    # 开学日期（第 1 周周一）：不在列表中展示，用于换算周次对应日期与校历
    start_date: Mapped[str] = mapped_column(String(16), default="", server_default="")
    end_date: Mapped[str] = mapped_column(String(16), default="", server_default="")
    # 周次顺延区间（JSON 文本）：如 [{"start": "2026-10-01", "end": "2026-10-07", "name": "国庆节"}]。
    # 区间内的日期不计入教学周次，后续周次整体后移（见 services/scheduling/week_skips.py）
    week_skips: Mapped[str] = mapped_column(Text, default="", nullable=True)
    is_current: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    remark: Mapped[str] = mapped_column(Text, default="")


class TimeSlot(Base):
    """节次时间配置：管理员可维护的作息时间（几点上课、一天几节）。"""

    __tablename__ = "time_slots"

    period: Mapped[int] = mapped_column(Integer, unique=True, index=True, nullable=False)
    label: Mapped[str] = mapped_column(String(32), default="", server_default="")
    start: Mapped[str] = mapped_column(String(8), default="", server_default="")
    end: Mapped[str] = mapped_column(String(8), default="", server_default="")
    section: Mapped[str] = mapped_column(String(16), default="", server_default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class Campus(Base, ExtraFieldsMixin):
    """校区（一级）：教室场地的顶层归属。

    `short_name` 是简称，用在课表、冲突提示等需要短文案的场景，为空时回退全名。
    """

    __tablename__ = "campuses"

    name: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    short_name: Mapped[str] = mapped_column(String(32), default="", server_default="")
    # 顺序号：越小越靠前，页面可编辑
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class Building(Base, ExtraFieldsMixin):
    """楼栋（二级）：隶属校区。

    `short_name` 是简称，用在课表、冲突提示等需要短文案的场景，为空时回退全名。
    """

    __tablename__ = "buildings"
    __table_args__ = (
        UniqueConstraint("campus_id", "name", name="uq_building_campus_name"),
    )

    campus_id: Mapped[int] = mapped_column(
        ForeignKey("campuses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    short_name: Mapped[str] = mapped_column(String(32), default="", server_default="")

    campus: Mapped["Campus"] = relationship(lazy="selectin")


class Venue(Base, ExtraFieldsMixin):
    """教室（三级）：隶属楼栋，`room_no` 即房间号（如 105、SD105）。"""

    __tablename__ = "venues"
    __table_args__ = (
        Index("ix_venue_building_room", "building_id", "room_no"),
    )

    building_id: Mapped[int] = mapped_column(
        ForeignKey("buildings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    room_no: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    room_type: Mapped[str] = mapped_column(String(32), default="普通教室", server_default="普通教室")
    capacity: Mapped[int] = mapped_column(Integer, default=60, server_default="60")
    is_available: Mapped[int] = mapped_column(Integer, default=1, server_default="1")

    building: Mapped["Building"] = relationship(lazy="selectin")


class ScheduleSheet(Base, ExtraFieldsMixin):
    """排课单：一个班级的一份课表容器，同一班级可并存多张。

    名称在班级内唯一；排课记录（ScheduleSlot）通过 sheet_id 挂在排课单下，
    删除排课单时其下排课记录一并删除。
    排课单绑定学期：新建时必选，之后「选择教学任务」只能选该学期、
    且与该班级授课形式（班型）相符的教学任务。
    """
    __tablename__ = "schedule_sheets"
    __table_args__ = (
        UniqueConstraint("class_id", "name", name="uq_sheet_class_name"),
    )

    class_id: Mapped[int | None] = mapped_column(
        ForeignKey("classrooms.id", ondelete="CASCADE"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(64), default="排课单1", server_default="排课单1")
    # 绑定的学期（如 2026-2027 秋季）；历史数据为空表示未设置（不按学期过滤）
    semester: Mapped[str] = mapped_column(String(32), default="", server_default="")
    # 集中班专用：排课单级指定周次位图（创建排课单时必选，排课页按这些周次平铺展示）；
    # 全日制 / 非全日制周末班恒为空串，排课周次仍走周次组 + 任务位图
    week_pattern: Mapped[str] = mapped_column(String(64), default="", server_default="")
    # 最近一次修改时间（排课记录变化时刷新），总览页展示
    updated_at: Mapped[str] = mapped_column(String(32), default="", server_default="")
    created_by: Mapped[str] = mapped_column(String(64), default="", server_default="")
    remark: Mapped[str] = mapped_column(Text, default="")


class ScheduleWeekGroup(Base, ExtraFieldsMixin):
    """排课周次组：归属于某张排课单，预设一段周次。

    排课时先选中某组，再点教学任务，即以该组周次为上下文打开周课表网格；
    周次由组决定，不绑定具体排课记录。多个组可包含相同周次（可重复选择）。
    """

    __tablename__ = "schedule_week_groups"

    sheet_id: Mapped[int] = mapped_column(
        ForeignKey("schedule_sheets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(64), default="", server_default="")
    # 预设的周次位图：第 i 位表示第 i 周是否在该组（可与其他组重叠）
    week_pattern: Mapped[str] = mapped_column(String(64), default="", server_default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class TeachingTask(Base, ExtraFieldsMixin):
    """教学班（排课任务）：课程 + 课序号 + 学期 + 授课教师 + 选课人群 + 排课参数。

    对应教务系统里「课程号 + 课序号」确定的一个教学班：
    本科通常按行政班级开班；研究生常见跨班级的公共教学班（如英语一班），
    因此 class_id 允许为空，用 task_name / section_no 表示教学班。
    """

    __tablename__ = "teaching_tasks"
    __table_args__ = (
        # 同一学期同一方案下，同一课程（课序号）在一个班级只能有一个教学班；
        # 同一门课开给多个班级时靠 class_id 区分
        UniqueConstraint("semester", "scheme_id", "course_id", "section_no", "class_id",
                         name="uq_task_term_course_class_scheme"),
    )

    semester: Mapped[str] = mapped_column(String(32), default="", server_default="", index=True)
    # 已废弃：旧「排课方案」机制遗留列，仅保留兼容历史库表，新代码不再使用
    scheme_id: Mapped[int | None] = mapped_column(nullable=True, index=True)
    course_id: Mapped[int | None] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), nullable=True, index=True
    )
    teacher_id: Mapped[int | None] = mapped_column(
        ForeignKey("teachers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # 任课老师2（选填）：多位任课时第二位老师
    teacher2_id: Mapped[int | None] = mapped_column(
        ForeignKey("teachers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # 行政班级（研究生阶段的教学班可为空）
    class_id: Mapped[int | None] = mapped_column(
        ForeignKey("classrooms.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # 课序号：教务系统中同一门课的不同教学班（06 / 07 / 80 / 83 ...）
    section_no: Mapped[str] = mapped_column(String(16), default="", server_default="", index=True)
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    task_name: Mapped[str] = mapped_column(String(128), default="", server_default="")
    student_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # 本科生 / 研究生容量与余量（研究生院数据中本研分开统计）
    capacity_ug: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    remain_ug: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    capacity_pg: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    remain_pg: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # 课程容量：教学班可容纳人数（单一口径；研究生院按本研分列时可用 capacity_ug/capacity_pg）
    capacity: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # 全日制 | 非全日制 | 不限
    study_mode: Mapped[str] = mapped_column(String(16), default="不限", server_default="不限")
    # 授课形式（排课维度的班级形式）：全日制 | 非全日制周末班 | 非全日制集中班
    class_form: Mapped[str] = mapped_column(String(16), default="", server_default="")
    # 线下闭卷 | 线下开卷 | 作业考察
    exam_type: Mapped[str] = mapped_column(String(16), default="", server_default="")
    # 选课限制说明原文（如「仅限25级非全MEM周末二班选课」）
    restriction: Mapped[str] = mapped_column(String(255), default="", server_default="")
    total_hours: Mapped[int] = mapped_column(Integer, default=32, server_default="32")
    weekly_hours: Mapped[int] = mapped_column(Integer, default=4, server_default="4")
    # 每周上课次数、每次连排节数：4 学时常见为「2 次 × 2 节」
    sessions_per_week: Mapped[int] = mapped_column(Integer, default=2, server_default="2")
    periods_per_session: Mapped[int] = mapped_column(Integer, default=2, server_default="2")
    start_week: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    end_week: Mapped[int] = mapped_column(Integer, default=16, server_default="16")
    week_type: Mapped[str] = mapped_column(String(8), default="全部", server_default="全部")
    # 周次位图：勾选周次后按位存储（如 11111100 表示第 1-7 周），排课优先使用
    week_pattern: Mapped[str] = mapped_column(String(64), default="", server_default="")
    # 场地要求：普通教室 / 实验室 / 机房 ...
    room_type_required: Mapped[str] = mapped_column(
        String(32), default="普通教室", server_default="普通教室"
    )
    status: Mapped[str] = mapped_column(String(16), default="待排", server_default="待排")
    remark: Mapped[str] = mapped_column(Text, default="")

    course: Mapped["Course | None"] = relationship()
    teacher: Mapped["Teacher | None"] = relationship(foreign_keys=[teacher_id])
    teacher2: Mapped["Teacher | None"] = relationship(foreign_keys=[teacher2_id])
    classroom: Mapped["ClassRoom | None"] = relationship()
    department_ref: Mapped["Department | None"] = relationship()
    # 开课班级（多对多）：一个教学班可面向多个行政班级开课
    open_class_links: Mapped[list["TeachingTaskClass"]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )


class ScheduleSheetTask(Base):
    """排课单 ↔ 教学任务的关联。

    排课单只管「班级 + 名称」，真正决定「这张排课单排哪些教学任务」的是这张关联表。
    同一教学任务可以被多张排课单选中（如同一门课分别排给多个班级的排课单）。
    """

    __tablename__ = "schedule_sheet_tasks"
    __table_args__ = (
        UniqueConstraint("sheet_id", "task_id", name="uq_sheet_task"),
    )

    sheet_id: Mapped[int] = mapped_column(
        ForeignKey("schedule_sheets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[int] = mapped_column(
        ForeignKey("teaching_tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )


class TeachingTaskTeacher(Base):
    """教学班授课教师：一个教学班可以有负责教师 + 多名授课教师。"""

    __tablename__ = "teaching_task_teachers"
    __table_args__ = (
        UniqueConstraint("task_id", "teacher_id", "role", name="uq_task_teacher_role"),
    )

    task_id: Mapped[int] = mapped_column(
        ForeignKey("teaching_tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    teacher_id: Mapped[int] = mapped_column(
        ForeignKey("teachers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # 负责 | 授课
    role: Mapped[str] = mapped_column(String(16), default="授课", server_default="授课")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    task: Mapped["TeachingTask"] = relationship()
    teacher: Mapped["Teacher"] = relationship()


class TeachingTaskProgram(Base):
    """教学班允许选课的人群（培养项目 / 学生分组）。"""

    __tablename__ = "teaching_task_programs"
    __table_args__ = (
        UniqueConstraint("task_id", "program_id", name="uq_task_program"),
    )

    task_id: Mapped[int] = mapped_column(
        ForeignKey("teaching_tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    program_id: Mapped[int] = mapped_column(
        ForeignKey("programs.id", ondelete="CASCADE"), nullable=False, index=True
    )

    task: Mapped["TeachingTask"] = relationship()
    program: Mapped["Program"] = relationship()


class TeachingTaskClass(Base):
    """教学班开课班级：一个教学班可面向多个行政班级开课（排课时分别对应到各班级）。"""

    __tablename__ = "teaching_task_classes"
    __table_args__ = (
        UniqueConstraint("task_id", "class_id", name="uq_task_class"),
    )

    task_id: Mapped[int] = mapped_column(
        ForeignKey("teaching_tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    class_id: Mapped[int] = mapped_column(
        ForeignKey("classrooms.id", ondelete="CASCADE"), nullable=False, index=True
    )

    task: Mapped["TeachingTask"] = relationship(back_populates="open_class_links")
    classroom: Mapped["ClassRoom"] = relationship()


class ScheduleSlot(Base, ExtraFieldsMixin):
    """排课结果：某个班级在某个具体时间、教室上某一门课的一次安排。

    往年数据里同一教学班的同一星期同一节次，会因周次不同拆成多行
    （如「第14周 周六1-2节 线上」与「第15,19周 周六第1节 SD108」），
    因此周次用 `week_pattern`（每位一周的 0/1 串）精确记录，可表达任意不连续周次。

    班级（class_id）落在排课记录上而不是教学任务上：教学任务只描述
    「课程 + 任课老师 + 周次」，同一门课可以排给多个班级，班级单独排课。
    历史数据的 class_id 为空，此时回退用教学任务的班级。
    """

    __tablename__ = "schedule_slots"

    task_id: Mapped[int] = mapped_column(
        ForeignKey("teaching_tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # 归属的排课单（排课总览按排课单管理，删除排课单时其下排课一并删除）
    sheet_id: Mapped[int | None] = mapped_column(
        ForeignKey("schedule_sheets.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # 排课归属的行政班级（为空时回退教学任务上的班级）
    class_id: Mapped[int | None] = mapped_column(
        ForeignKey("classrooms.id", ondelete="SET NULL"), nullable=True, index=True
    )
    semester: Mapped[str] = mapped_column(String(32), default="", server_default="", index=True)
    # 1=周一 ... 7=周日
    day_of_week: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    start_period: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    end_period: Mapped[int] = mapped_column(Integer, default=2, server_default="2")
    venue_id: Mapped[int | None] = mapped_column(
        ForeignKey("venues.id", ondelete="SET NULL"), nullable=True, index=True
    )
    start_week: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    end_week: Mapped[int] = mapped_column(Integer, default=16, server_default="16")
    week_type: Mapped[str] = mapped_column(String(8), default="全部", server_default="全部")
    # 周次位图：第 i 位表示第 i 周是否上课，可表达不连续周次
    week_pattern: Mapped[str] = mapped_column(String(64), default="", server_default="")
    online_url: Mapped[str] = mapped_column(String(255), default="", server_default="")
    # 导入数据里的原始地点文本（校区 / 教学楼 / 教室），未匹配到场地资源时保留
    campus: Mapped[str] = mapped_column(String(64), default="", server_default="")
    building: Mapped[str] = mapped_column(String(64), default="", server_default="")
    room_name: Mapped[str] = mapped_column(String(64), default="", server_default="")
    # 上课地点（自由文本，与场地资源二选一或补充说明；非必填）
    class_location: Mapped[str] = mapped_column(String(255), default="", server_default="")
    # manual | auto | import
    source: Mapped[str] = mapped_column(String(16), default="manual", server_default="manual")
    import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("schedule_imports.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # 锁定后「清空排课」不会删除该条
    locked: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    remark: Mapped[str] = mapped_column(Text, default="")

    task: Mapped["TeachingTask"] = relationship()
    venue: Mapped["Venue | None"] = relationship()
    classroom: Mapped["ClassRoom | None"] = relationship()


class ScheduleImport(Base):
    """往年排课数据导入批次（Excel）。"""

    __tablename__ = "schedule_imports"

    file_name: Mapped[str] = mapped_column(String(255), default="", server_default="")
    semester: Mapped[str] = mapped_column(String(32), default="", server_default="", index=True)
    row_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    course_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    task_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    slot_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    venue_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # pending | success | failed | partial
    status: Mapped[str] = mapped_column(String(16), default="success", server_default="success")
    message: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(64), default="", server_default="")
