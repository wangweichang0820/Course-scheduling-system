"""排课模块的固定字段定义（替代原动态字段机制）。

字段写死在代码里：模块增删改只在这里调整，表单、列表、校验、导入导出
全部按这里的定义渲染，不再依赖 field_definitions 表。
"""

from __future__ import annotations

from typing import Any

from app.models.holiday import HOLIDAY_TYPES
from app.models.org import CLASS_FORM_OPTIONS

TITLE_OPTIONS = ["教授", "副教授", "讲师", "助教", "研究员", "副研究员"]

# 非数据字段：只在列表里展示（如序号列、教室带出的校区/楼栋），不落库、不进表单、不参与导入导出与校验
NON_DATA_FIELD_TYPES = {"index", "display"}

# 教学任务「选课限制」的默认文案：按授课形式（子菜单）区分，
# 新增 / 导入时自动带出，表单里仍可修改
TASK_RESTRICTION_DEFAULTS = {
    "全日制": "仅限全日制工程管理选课",
    "非全日制周末班": "仅限非全MEM周末班选课",
    "非全日制集中班": "仅限非全MEM集中班选课",
}


def task_restriction_default(class_form: str | None) -> str:
    return TASK_RESTRICTION_DEFAULTS.get((class_form or "").strip(), "")

# 每个模块的字段定义：key / label / 类型 / 选项 / 是否必填 / 是否列表展示
MODULE_SCHEMAS: dict[str, list[dict[str, Any]]] = {
    "semester": [
        {"key": "code", "label": "学期", "in_list": True, "sort": 1,
         "help": "由学年与季节自动生成，如 2026-2027 秋季"},
        {"key": "academic_year", "label": "学年", "required": True, "in_list": True, "sort": 2,
         "placeholder": "如 2026-2027"},
        {"key": "term_name", "label": "季节", "field_type": "select", "required": True,
         "options": ["秋季", "春季", "夏季"], "in_list": True, "sort": 3},
        {"key": "term_no", "label": "学期序号", "field_type": "number", "sort": 4},
        {"key": "start_date", "label": "开学日期", "field_type": "date", "sort": 5,
         "help": "第 1 周的周一，用于换算周次日期与校历"},
        {"key": "end_date", "label": "结束日期", "field_type": "date", "sort": 6},
        {"key": "weeks", "label": "总周数", "field_type": "number", "required": True, "in_list": True, "sort": 7},
        {"key": "is_current", "label": "当前学期", "field_type": "switch", "in_list": True, "sort": 8},
        {"key": "remark", "label": "备注", "field_type": "textarea", "sort": 90},
    ],
    "classroom": [
        {"key": "code", "label": "班级代码", "required": True, "in_list": True, "sort": 1,
         "aliases": ["班级编号", "班级编码", "代码"]},
        {"key": "grade", "label": "学年", "in_list": True, "sort": 2,
         "aliases": ["年级", "入学年份", "年度"], "placeholder": "如 2024级"},
        {"key": "name", "label": "班级名称", "required": True, "in_list": True, "sort": 3,
         "aliases": ["名称", "班级名"]},
        {"key": "study_mode", "label": "学习方式", "field_type": "select", "in_list": True, "sort": 4,
         "options": ["全日制", "非全日制", "不限"]},
        {"key": "class_form", "label": "授课形式", "field_type": "select", "in_list": True, "sort": 5,
         "options": CLASS_FORM_OPTIONS, "aliases": ["班型", "授课类型"],
         "help": "决定教学任务与排课归入哪个子菜单；留空时按学习方式自动判定"},
        {"key": "department_id", "label": "开课学院", "field_type": "ref", "ref": "department",
         "in_list": True, "sort": 6,
         "help": "班级归属的学院，学院教务员按此字段圈定数据范围"},
        {"key": "student_count", "label": "班级人数", "field_type": "number", "in_list": True, "sort": 7,
         "aliases": ["人数", "学生人数", "班级学生人数"],
         "help": "在读学生数，非必填"},
    ],
    "teacher": [
        {"key": "teacher_no", "label": "工号", "required": True, "in_list": True, "sort": 1,
         "aliases": ["教师号", "教师工号", "教工号", "工号号"], "min_width": 110,
         "help": "登录用户名，初始密码同为工号"},
        {"key": "name", "label": "姓名", "required": True, "in_list": True, "sort": 2,
         "aliases": ["教师名", "教师姓名", "名字"], "min_width": 110},
        {"key": "title", "label": "职称", "field_type": "select", "in_list": True, "sort": 3,
         "aliases": ["教师职称", "职务", "技术职称"], "min_width": 110,
         "options": TITLE_OPTIONS, "placeholder": "非必填"},
        {"key": "account_status", "label": "登录账号", "field_type": "display", "in_list": False,
         "sort": 4, "form_hidden": True,
         "help": "用户名 = 工号；未开通时用行内「开通账号」，忘记密码用「重置密码」（重置为工号）"},
        {"key": "email", "label": "邮箱", "in_list": True, "sort": 5, "min_width": 220,
         "aliases": ["电子邮件", "电子邮箱", "E-mail", "Email"], "help": "非必填"},
        {"key": "office", "label": "办公室", "in_list": True, "sort": 6, "min_width": 180,
         "aliases": ["办公地点", "办公位置", "办公地址", "办公房间"], "help": "如：明理楼 302"},
        {"key": "remark", "label": "备注", "field_type": "textarea", "sort": 90,
         "aliases": ["备注信息"]},
    ],    "course": [
        {"key": "code", "label": "课程号", "required": True, "in_list": True, "sort": 1,
         "aliases": ["课程代码", "课程编号"]},
        {"key": "name", "label": "课程名称", "required": True, "in_list": True, "sort": 2,
         "aliases": ["课程名"]},
        {"key": "hours", "label": "总学时", "field_type": "number", "required": True, "in_list": True, "sort": 4,
         "aliases": ["授课总学时", "学时"]},
        {"key": "credit", "label": "学分", "field_type": "number", "in_list": True, "sort": 5,
         "aliases": ["学分数"], "step": 0.5, "precision": 1,
         "help": "按教学计划填写，系统不按学时自动换算"},
        # 课程不区分全日制 / 非全日制（2026-10-26）：区分只发生在教学任务 / 排课层
        {"key": "remark", "label": "备注", "field_type": "textarea", "sort": 90,
         "aliases": ["备注信息"]},
    ],
    # 教室场地三级结构：校区 → 楼栋 → 教室
    # 「序号」是列表行号，只用于展示，不落库、不参与表单与导入导出
    "campus": [
        {"key": "_index", "label": "序号", "field_type": "index", "in_list": True, "sort": 0,
         "form_hidden": True},
        {"key": "sort_order", "label": "顺序号", "field_type": "number", "in_list": True, "sort": 1,
         "aliases": ["顺序", "排序", "排序号"],
         "help": "越小越靠前，决定校区列表的显示顺序"},
        {"key": "name", "label": "校区名称", "required": True, "in_list": True, "sort": 2,
         "aliases": ["名称", "校区"]},
        {"key": "short_name", "label": "简称", "in_list": True, "sort": 3,
         "aliases": ["缩写"],
         "help": "课表与冲突提示优先显示简称，留空则显示全名"},
    ],
    "building": [
        {"key": "_index", "label": "序号", "field_type": "index", "in_list": True, "sort": 0,
         "form_hidden": True},
        {"key": "campus_id", "label": "所属校区", "field_type": "ref", "ref": "campus",
         "required": True, "in_list": True, "sort": 1,
         "help": "楼栋归属的校区，删除校区会连同其下楼栋与教室一起删除"},
        {"key": "name", "label": "楼栋名称", "required": True, "in_list": True, "sort": 2,
         "aliases": ["名称", "楼栋"]},
        {"key": "short_name", "label": "简称", "in_list": True, "sort": 3,
         "aliases": ["缩写"],
         "help": "课表与冲突提示优先显示简称，留空则显示全名"},
    ],
    "venue": [
        {"key": "building_id", "label": "所属楼栋", "field_type": "ref", "ref": "building",
         "required": True, "sort": 0,
         "help": "教室所在的楼栋；删除楼栋会连同其下教室一起删除"},
        # 以下三列由所属楼栋带出，只用于列表展示，不落库
        {"key": "campus_name", "label": "校区", "field_type": "display", "in_list": True, "sort": 1,
         "form_hidden": True},
        {"key": "building_name", "label": "楼栋", "field_type": "display", "in_list": True, "sort": 2,
         "form_hidden": True},
        {"key": "building_short_name", "label": "楼栋简称", "field_type": "display", "in_list": True,
         "sort": 3, "form_hidden": True},
        {"key": "room_no", "label": "房间号", "required": True, "in_list": True, "sort": 4,
         "aliases": ["教室", "教室名称", "名称", "房间"]},
        # 教室类型 / 座位数（2026-12-04 恢复维护）：类型用于教学任务场地要求匹配，
        # 座位数用于自动排课「容量 ≥ 班级人数」的教室筛选
        # 类型选项从现有教室数据动态取 distinct（可维护）
        {"key": "room_type", "label": "教室类型", "field_type": "select", "sort": 5,
         "dynamic_options": True, "dynamic_ref": "venues", "in_list": True,
         "help": "下拉选项来自已有教室的类型，新增类型先随便填一个再回来选"},
        {"key": "capacity", "label": "座位数", "field_type": "number", "sort": 6,
         "in_list": True, "aliases": ["容量", "容纳人数", "座位容量"],
         "help": "自动分配教室时按「座位数 ≥ 班级人数」优先匹配"},
    ],
    "holiday": [
        {"key": "day", "label": "日期", "field_type": "date", "required": True, "in_list": True, "sort": 1},
        {"key": "name", "label": "名称", "in_list": True, "sort": 2},
        {"key": "kind", "label": "类型", "field_type": "select", "options": HOLIDAY_TYPES,
         "required": True, "in_list": True, "sort": 3},
        {"key": "remark", "label": "备注", "sort": 90},
    ],
    # 开课学院 / 教学单位字典（班级、教学任务、学院教务员的学院归属）
    "department": [
        {"key": "code", "label": "单位编码", "required": True, "in_list": True, "sort": 0},
        {"key": "name", "label": "单位名称", "required": True, "in_list": True, "sort": 1},
        {"key": "type", "label": "类型", "in_list": True, "sort": 2,
         "help": "学院 | 机关 | 研究院 | 其他"},
        {"key": "remark", "label": "备注", "field_type": "textarea", "sort": 3},
    ],
    # 排课时间模板：定义某类班级可在什么时间段排课
    "schedule_time_profile": [
        {"key": "sort_order", "label": "顺序号", "field_type": "number", "in_list": True, "sort": 0,
         "help": "越小越靠前"},
        {"key": "name", "label": "模板名称", "required": True, "in_list": True, "sort": 1,
         "aliases": ["名称", "班型名称"],
         "help": "如「全日制」「暑期集中班」"},
        {"key": "description", "label": "说明", "field_type": "textarea", "sort": 2},
        {"key": "allowed_weekdays", "label": "可用星期", "required": True, "in_list": True, "sort": 3,
         "field_type": "json",
         "help": "JSON 数组，周一=1 ... 周日=7。例：[1,2,3,4,5] 表示工作日；[6,7] 表示周末"},
        {"key": "allowed_slot_ranges", "label": "可用节次区间", "required": True, "in_list": True, "sort": 4,
         "field_type": "json",
         "help": "JSON 二维数组，每项 [起始节, 结束节]。例：[[1,2],[3,4],[5,6],[7,8]]"},
        {"key": "default_weeks", "label": "适用周次", "sort": 5,
         "help": "排课网格显示的默认周次范围，如 1-16、9-12"},
        {"key": "is_system_default", "label": "系统预置", "field_type": "switch", "in_list": True,
         "form_hidden": True, "sort": 6,
         "help": "预置模板不可删除不可改名"},
    ],
    # 学生档案：与 Excel「学生信息列表 (工程管理)」字段对齐
    "student": [
        {"key": "student_no", "label": "学号", "required": True, "in_list": True, "sort": 1,
         "min_width": 120,
         "aliases": ["学生学号", "学号号", "编号"], "help": "唯一标识，如 25140553"},
        {"key": "name", "label": "姓名", "required": True, "in_list": True, "sort": 2,
         "min_width": 100,
         "aliases": ["学生姓名"]},
        {"key": "department", "label": "方案学院", "in_list": True, "sort": 3,
         "min_width": 180, "aliases": ["学院", "所属学院", "培养学院", "培养单位"]},
        {"key": "major", "label": "专业名称", "in_list": True, "sort": 4,
         "min_width": 200, "aliases": ["专业", "所学专业", "方向"]},
        {"key": "study_mode", "label": "学习方式", "field_type": "select", "in_list": True, "sort": 5,
         "min_width": 110,
         "dynamic_options": True, "dynamic_ref": "students",
         "aliases": ["是否全日制", "全日制"],
         "help": "下拉取自已有学生数据：全日制 / 非全日制"},
        {"key": "enroll_date", "label": "入学年月", "in_list": True, "sort": 6, "min_width": 120,
         "aliases": ["入学时间", "开学时间", "入学日期"],
         "help": "如 2026-09-01"},
        {"key": "mentor_name", "label": "导师", "in_list": True, "sort": 7, "min_width": 110,
         "aliases": ["导师"],
         "help": "冗余存储，防止导师被删除时学生还能看到导师名"},
        # --- 以下 2 个从列表移除（用户要求），表单编辑时仍可见 ---
        {"key": "admission_type", "label": "录取类别", "field_type": "select",
         "sort": 8,
         "dynamic_options": True, "dynamic_ref": "students",
         "aliases": ["录取类型", "考生类别"],
         "help": "如 定向 / 非定向 / 计划外"},
        {"key": "is_foreign", "label": "是否留学生", "field_type": "switch",
         "sort": 9,
         "aliases": ["留学生"],
         "value_aliases": {"是": 1, "否": 0, "Y": 1, "N": 0},
         "help": "留学生勾选是，本地学生留空"},
        {"key": "mentor_id", "label": "导师", "field_type": "ref", "ref": "teacher",
         "form_hidden": True, "sort": 10,
         "aliases": ["指导老师", "导师号"],
         "help": "表单下拉从任课老师选，自动带出 mentor_name"},
        {"key": "remark", "label": "备注", "field_type": "textarea", "sort": 90,
         "aliases": ["备注信息"]},
    ],
    # 班级已从教学任务移除：同一门课按班级分别排课，班级归属记在排课记录
    # （schedule_slots.class_id）上，所以教学任务的表单与列表里都没有班级字段
    "teaching_task": [
        {"key": "semester", "label": "学期", "field_type": "semester", "required": True, "in_list": True,
         "sort": 1, "placeholder": "如 2026-2027 秋季", "help": "选择本教学班所属学期，决定在哪张课表中排课"},
        {"key": "course_id", "label": "课程", "field_type": "ref", "ref": "course", "required": True,
         "in_list": True, "sort": 2,
         "aliases": ["课程号", "课程代码", "课程编号", "课程名称", "课程名"],
         "help": "导入时填课程号或课程名称，如 M001 / 管理信息系统；不存在时自动创建课程档案（学时、学分待补）"},
        {"key": "open_classes", "label": "开课班级", "field_type": "ref_multi", "ref": "classroom",
         "required": True, "in_list": True, "sort": 3,
         "help": "该教学班面向的行政班级，可多选，至少选择一个",
         "aliases": ["开课班级", "上课班级", "面向班级", "班级", "行政班级"]},
        {"key": "section_no", "label": "课序号", "in_list": True, "sort": 3,
         "placeholder": "如 01、06、80",
         "help": "按班级情况设置：同一课程同学期开设多个教学班时用课序号区分",
         "aliases": ["课序号", "序号"]},
        {"key": "teacher_id", "label": "任课老师1", "field_type": "ref", "ref": "teacher",
         "required": True, "in_list": True, "sort": 4,
         "aliases": ["任课老师", "任课教师", "教师", "教师工号"],
         "help": "负责教师，必填；不存在时按姓名自动建档，保存时自动开通教师账号"},
        {"key": "teacher2_id", "label": "任课老师2", "field_type": "ref", "ref": "teacher",
         "in_list": True, "sort": 5, "aliases": ["第二任课老师", "任课老师二"],
         "help": "选填的第二位任课老师"},
        {"key": "capacity", "label": "课程容量", "field_type": "number", "in_list": True, "sort": 6,
         "help": "选择开课班级后按班级人数自动汇总，可修改；导入时该列留空同样按班级人数补齐"},
        {"key": "restriction", "label": "选课限制", "field_type": "textarea", "in_list": True, "sort": 7,
         "default_by_class_form": TASK_RESTRICTION_DEFAULTS,
         "help": "按所选开课班级自动生成「仅限 学习方式+班级名称 选课」，可修改；导入时该列留空同样自动生成"},
        # 周次已从教学任务模块移除：不再按周次分段，排课时默认整个学期上课；
        # 历史数据上的 week_pattern 仍保留，排课入口以「全学期」兜底
        # 授课形式由所在子菜单决定（全日制 / 非全日制周末班 / 非全日制集中班），
        # 标题已体现，不在表单和列表里重复展示
        {"key": "class_form", "label": "授课形式", "field_type": "select",
         "options": CLASS_FORM_OPTIONS, "form_hidden": True,
         "aliases": ["班型", "授课类型"],
         "help": "在「导入与确认」页导入时，弹窗所选授课形式会自动带入，此列可留空"},
        {"key": "remark", "label": "备注", "field_type": "textarea", "in_list": True, "sort": 90},
    ],
}


def module_schema(entity: str) -> list[dict[str, Any]]:
    """模块字段定义（补齐默认值并按 sort_order 排序）。"""
    fields = []
    for i, f in enumerate(MODULE_SCHEMAS.get(entity, [])):
        item = dict(f)
        item.setdefault("field_type", "text")
        item.setdefault("required", False)
        item.setdefault("in_list", False)
        item.setdefault("sort", (i + 1) * 10)
        item.setdefault("ref", "")
        item.setdefault("options", None)
        item.setdefault("help", "")
        item.setdefault("placeholder", "")
        # 导入时可接受的等价表头写法（如「工号」也接受「教师号」）
        item.setdefault("aliases", [])
        # 导入时等价取值写法（如「是否全日制」列里的「是/否」）
        item.setdefault("value_aliases", {})
        # 表单里不显示（由菜单等上下文决定），但仍参与写入与校验
        item.setdefault("form_hidden", False)
        fields.append(item)
    fields.sort(key=lambda x: (x["sort"], x["key"]))
    return fields


def validate_entity_payload(entity: str, payload: dict[str, Any],
                            partial: bool = False) -> None:
    """按固定字段定义校验必填项。"""
    from fastapi import HTTPException

    missing = []
    for f in module_schema(entity):
        if not f["required"]:
            continue
        if partial and f["key"] not in payload:
            continue
        value = payload.get(f["key"])
        if value is None or value == "" or (isinstance(value, (list, tuple)) and not value):
            missing.append(f["label"])
        # 多选字段的人数上限（如任课老师最多 2 位）
        if isinstance(value, list) and f.get("max_teachers") and len(value) > f["max_teachers"]:
            raise HTTPException(
                status_code=422, detail=f"{f['label']}最多 {f['max_teachers']} 位，请调整后再保存"
            )
    if missing:
        raise HTTPException(status_code=422, detail=f"以下必填项不能为空: {', '.join(missing)}")