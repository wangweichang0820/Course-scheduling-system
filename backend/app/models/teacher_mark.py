"""教师周次标注：管理员在指定老师的课表上叠加「本科课程」这类色块。

用途是「本系统排不出来的课」（本科教学任务不在 MEM 排课系统里），
管理员按「学期 + 教师 + 星期 + 节次区间 + 周次位图」记一条标注，
在教师课表的简表、逐周视图与导出里画成带标签的色块，
方便一眼看出这位老师哪天哪个时段已经被别的课占掉。

刻意与排课数据解耦：
- 不关联 `schedule_slots` / `teaching_tasks`，可以标在空着的格子上；
- 不写任何排课数据，排课结果与课表统计不受标注影响；
- 但「老师不能同时在两个班级授课」：冲突体检与导入/标注保存会读这张表，
  与系统排课做教师时间（星期+节次+周次）冲突校验；
- 可见性在 `app/api/scheduling/teacher_marks.py` 按角色强制：
  管理员看全部，教师只看本人名下的标注，其他教师一律看不到。

周次沿用排课记录的位图口径（第 i 位为 1 表示第 i 周有），与前端
`utils/weeks.js` 的 `patternToWeeks` 一致，因此逐周视图与导出可以直接复用。
"""

from __future__ import annotations

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import ExtraFieldsMixin

# 标签文本长度上限（前端同样按此限制）
MARK_LABEL_MAX_LEN = 32
MARK_REMARK_MAX_LEN = 200

# 默认标签：首次启动播种到 teacher_mark_tags 表，之后由管理员在页面上增删。
# 色值是「浅底 + 描边 + 文字」三件套里的实心色，前端按它算浅底（导出侧另有换算）。
# 标注记录本身存的是最终 label/color，删标签定义不会动已有标注。
MARK_PRESETS: list[dict[str, str]] = [
    {"key": "undergrad_course", "label": "本科课程", "color": "#7c3aed"},
    {"key": "grad_course", "label": "学硕课程", "color": "#0d9488"},
]
PRESET_LABELS = [p["label"] for p in MARK_PRESETS]

# 标签文本长度上限（与标注 label 一致，保证标签能直接落成标注）
TAG_LABEL_MAX_LEN = MARK_LABEL_MAX_LEN


class TeacherWeekMark(Base, ExtraFieldsMixin):
    """一位老师的一条周次标注（纯展示层色块，不参与排课）。"""

    __tablename__ = "teacher_week_marks"

    semester: Mapped[str] = mapped_column(String(32), default="", server_default="", index=True)
    teacher_id: Mapped[int] = mapped_column(
        ForeignKey("teachers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # 标签文本（如「本科课程」）与实心色（#rrggbb）
    label: Mapped[str] = mapped_column(String(64), default="", server_default="")
    color: Mapped[str] = mapped_column(String(16), default="#64748b", server_default="#64748b")
    # 预设项 key（仅用于「按预设批量改色」这类回溯，展示以 label/color 为准）
    preset: Mapped[str] = mapped_column(String(32), default="", server_default="")

    # 1=周一 ... 7=周日；节次区间闭区间（与排课记录的 start/end_period 同口径）
    day_of_week: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    start_period: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    end_period: Mapped[int] = mapped_column(Integer, default=2, server_default="2")
    # 周次位图：第 i 位为 1 表示第 i 周有（与 schedule_slots.week_pattern 一致）
    week_pattern: Mapped[str] = mapped_column(String(64), default="", server_default="")

    remark: Mapped[str] = mapped_column(String(255), default="", server_default="")
    # 操作人（管理员账号），便于事后追溯是谁标的
    created_by: Mapped[str] = mapped_column(String(64), default="", server_default="")


class TeacherMarkTag(Base, ExtraFieldsMixin):
    """管理员自定义的标注标签（文本 + 配色），可在标注管理弹窗里增删。

    与标注记录解耦：标注存的是最终 label/color，删除标签定义只是把它从选择器里
    去掉，已经画在课表上的色块不受影响。label 唯一，避免选择器里出现重名标签。
    """

    __tablename__ = "teacher_mark_tags"

    label: Mapped[str] = mapped_column(String(64), default="", server_default="", unique=True)
    color: Mapped[str] = mapped_column(String(16), default="#64748b", server_default="#64748b")
    # 展示顺序（新增的排在后面）
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_by: Mapped[str] = mapped_column(String(64), default="", server_default="")
