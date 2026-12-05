from __future__ import annotations

from sqlalchemy import inspect, text

from app.database import engine
from app.models.schedule import DEFAULT_CAMPUS

# 轻量启动期补丁：create_all 不会改已存在的表，这里补齐后加的列。
# 后续字段仍然建议走「字段配置」的动态字段，只有代码层面的结构变化才需要登记在这里。
PATCHES: list[tuple[str, str, str]] = [
    # ---- 研究生排课改造：课程 ----
    ("courses", "course_category",
     "ALTER TABLE courses ADD COLUMN course_category VARCHAR(32) NOT NULL DEFAULT ''"),
    ("courses", "hours_lecture",
     "ALTER TABLE courses ADD COLUMN hours_lecture INT NOT NULL DEFAULT 0"),
    ("courses", "hours_experiment",
     "ALTER TABLE courses ADD COLUMN hours_experiment INT NOT NULL DEFAULT 0"),
    ("courses", "hours_computer",
     "ALTER TABLE courses ADD COLUMN hours_computer INT NOT NULL DEFAULT 0"),
    ("courses", "department_id",
     "ALTER TABLE courses ADD COLUMN department_id INT NULL"),
    ("courses", "teaching_mode",
     "ALTER TABLE courses ADD COLUMN teaching_mode VARCHAR(16) NOT NULL DEFAULT '线下'"),
    # ---- 教师 / 班级：所属学院 ----
    ("teachers", "department_id",
     "ALTER TABLE teachers ADD COLUMN department_id INT NULL"),
    ("classrooms", "department_id",
     "ALTER TABLE classrooms ADD COLUMN department_id INT NULL"),
    ("classrooms", "program_id",
     "ALTER TABLE classrooms ADD COLUMN program_id INT NULL"),
    ("classrooms", "study_mode",
     "ALTER TABLE classrooms ADD COLUMN study_mode VARCHAR(16) NOT NULL DEFAULT '全日制'"),
    ("classrooms", "class_form",
     "ALTER TABLE classrooms ADD COLUMN class_form VARCHAR(16) NOT NULL DEFAULT ''"),
    ("classrooms", "student_count",
     "ALTER TABLE classrooms ADD COLUMN student_count INT NOT NULL DEFAULT 0"),
    # ---- 教学班 ----
    ("teaching_tasks", "section_no",
     "ALTER TABLE teaching_tasks ADD COLUMN section_no VARCHAR(16) NOT NULL DEFAULT ''"),
    ("teaching_tasks", "department_id",
     "ALTER TABLE teaching_tasks ADD COLUMN department_id INT NULL"),
    ("teaching_tasks", "capacity_ug",
     "ALTER TABLE teaching_tasks ADD COLUMN capacity_ug INT NOT NULL DEFAULT 0"),
    ("teaching_tasks", "remain_ug",
     "ALTER TABLE teaching_tasks ADD COLUMN remain_ug INT NOT NULL DEFAULT 0"),
    ("teaching_tasks", "capacity_pg",
     "ALTER TABLE teaching_tasks ADD COLUMN capacity_pg INT NOT NULL DEFAULT 0"),
    ("teaching_tasks", "remain_pg",
     "ALTER TABLE teaching_tasks ADD COLUMN remain_pg INT NOT NULL DEFAULT 0"),
    ("teaching_tasks", "study_mode",
     "ALTER TABLE teaching_tasks ADD COLUMN study_mode VARCHAR(16) NOT NULL DEFAULT '不限'"),
    ("teaching_tasks", "exam_type",
     "ALTER TABLE teaching_tasks ADD COLUMN exam_type VARCHAR(16) NOT NULL DEFAULT ''"),
    ("teaching_tasks", "restriction",
     "ALTER TABLE teaching_tasks ADD COLUMN restriction VARCHAR(255) NOT NULL DEFAULT ''"),
    # ---- 排课记录：周次位图与上课形态 ----
    ("schedule_slots", "week_pattern",
     "ALTER TABLE schedule_slots ADD COLUMN week_pattern VARCHAR(64) NOT NULL DEFAULT ''"),
    ("schedule_slots", "online_url",
     "ALTER TABLE schedule_slots ADD COLUMN online_url VARCHAR(255) NOT NULL DEFAULT ''"),
    ("schedule_slots", "campus",
     "ALTER TABLE schedule_slots ADD COLUMN campus VARCHAR(64) NOT NULL DEFAULT ''"),
    ("schedule_slots", "building",
     "ALTER TABLE schedule_slots ADD COLUMN building VARCHAR(64) NOT NULL DEFAULT ''"),
    ("schedule_slots", "room_name",
     "ALTER TABLE schedule_slots ADD COLUMN room_name VARCHAR(64) NOT NULL DEFAULT ''"),
    # ---- 排课记录：上课地点（自由文本，非必填）----
    ("schedule_slots", "class_location",
     "ALTER TABLE schedule_slots ADD COLUMN class_location VARCHAR(255) NOT NULL DEFAULT ''"),
    ("schedule_slots", "source",
     "ALTER TABLE schedule_slots ADD COLUMN source VARCHAR(16) NOT NULL DEFAULT 'manual'"),
    ("schedule_slots", "import_batch_id",
     "ALTER TABLE schedule_slots ADD COLUMN import_batch_id INT NULL"),
    # ---- 授课形式 / 班级管理角色 ----
    ("teaching_tasks", "class_form",
     "ALTER TABLE teaching_tasks ADD COLUMN class_form VARCHAR(16) NOT NULL DEFAULT ''"),
    ("programs", "class_form",
     "ALTER TABLE programs ADD COLUMN class_form VARCHAR(16) NOT NULL DEFAULT ''"),
    ("teachers", "roles",
     "ALTER TABLE teachers ADD COLUMN roles VARCHAR(64) NOT NULL DEFAULT ''"),
    ("classrooms", "assistant_id",
     "ALTER TABLE classrooms ADD COLUMN assistant_id INT NULL"),
    ("classrooms", "counselor_id",
     "ALTER TABLE classrooms ADD COLUMN counselor_id INT NULL"),
    # ---- 账号：首次登录提示修改密码 ----
    ("users", "must_change_password",
     "ALTER TABLE users ADD COLUMN must_change_password INT NOT NULL DEFAULT 0"),
    # ---- 排课方案：同一学期多套方案（已废弃，列保留兼容旧库）----
    ("teaching_tasks", "scheme_id",
     "ALTER TABLE teaching_tasks ADD COLUMN scheme_id INT NULL"),
    # ---- 教学班：周次位图（勾选周次后直接存位图，排课优先使用）----
    ("teaching_tasks", "week_pattern",
     "ALTER TABLE teaching_tasks ADD COLUMN week_pattern VARCHAR(64) NOT NULL DEFAULT ''"),
    # ---- 排课记录：班级维度（班级排课，历史数据为空时回退教学任务上的班级）----
    ("schedule_slots", "class_id",
     "ALTER TABLE schedule_slots ADD COLUMN class_id INT NULL"),
    # ---- 排课单：排课记录归属排课单 ----
    ("schedule_slots", "sheet_id",
     "ALTER TABLE schedule_slots ADD COLUMN sheet_id INT NULL"),
    # ---- 教学班：任课老师2（选填的第二位任课老师）----
    ("teaching_tasks", "teacher2_id",
     "ALTER TABLE teaching_tasks ADD COLUMN teacher2_id INT NULL"),
    # ---- 教学班：课程容量（单一口径的可容纳人数）----
    ("teaching_tasks", "capacity",
     "ALTER TABLE teaching_tasks ADD COLUMN capacity INT NOT NULL DEFAULT 0"),
    # ---- 教室三级结构：校区(campuses) → 楼栋(buildings) → 教室(venues) ----
    ("venues", "building_id",
     "ALTER TABLE venues ADD COLUMN building_id INT NULL"),
    ("venues", "room_no",
     "ALTER TABLE venues ADD COLUMN room_no VARCHAR(64) NOT NULL DEFAULT ''"),
    # ---- 校区：加简称 ----
    ("campuses", "short_name",
     "ALTER TABLE campuses ADD COLUMN short_name VARCHAR(32) NOT NULL DEFAULT ''"),
    # ---- 校区：顺序号（越小越靠前，页面可编辑）----
    ("campuses", "sort_order",
     "ALTER TABLE campuses ADD COLUMN sort_order INT NOT NULL DEFAULT 0"),
    # ---- 排课单：绑定学期（新建时必选，教学任务按学期 + 班型过滤）----
    ("schedule_sheets", "semester",
     "ALTER TABLE schedule_sheets ADD COLUMN semester VARCHAR(32) NOT NULL DEFAULT ''"),
    # ---- 排课单：集中班指定排课周次位图（非集中班恒为空串）----
    ("schedule_sheets", "week_pattern",
     "ALTER TABLE schedule_sheets ADD COLUMN week_pattern VARCHAR(64) NOT NULL DEFAULT ''"),
    # ---- 学期：校历周次顺延区间（假期不计教学周次的 JSON 文本，空 = 不顺延）----
    ("semesters", "week_skips",
     "ALTER TABLE semesters ADD COLUMN week_skips TEXT NULL"),
    # ---- 排课时间模板（新增表，第一次启动时 create_all 建表）----
    ("classrooms", "time_profile_id",
     "ALTER TABLE classrooms ADD COLUMN time_profile_id INT NULL"),
    ("programs", "time_profile_id",
     "ALTER TABLE programs ADD COLUMN time_profile_id INT NULL"),
    # ---- RBAC：学院教务员绑定的学院 ----
    ("users", "department_id",
     "ALTER TABLE users ADD COLUMN department_id INT NULL"),
    # ---- 教师联系信息：邮箱 / 办公室地点 ----
    ("teachers", "email",
     "ALTER TABLE teachers ADD COLUMN email VARCHAR(128) NOT NULL DEFAULT ''"),
    ("teachers", "office",
     "ALTER TABLE teachers ADD COLUMN office VARCHAR(64) NOT NULL DEFAULT ''"),
    # ---- 教室三级化补充：教室类型 / 容量 ----
    ("venues", "room_type",
     "ALTER TABLE venues ADD COLUMN room_type VARCHAR(32) NOT NULL DEFAULT '普通教室'"),
    ("venues", "capacity",
     "ALTER TABLE venues ADD COLUMN capacity INT NOT NULL DEFAULT 60"),
    ("venues", "is_available",
     "ALTER TABLE venues ADD COLUMN is_available INT NOT NULL DEFAULT 1"),
]

# 需要先删除的旧索引
# 1) 同一学期同一课程现在允许有多套方案
# 2) 课序号已从课程迁到教学任务：课程号恢复唯一，(课程号+课序号) 唯一键删除
INDEX_DROPS: list[tuple[str, str]] = [
    ("teaching_tasks", "uq_task_term_course_section"),
    ("courses", "ix_courses_code"),
    ("courses", "uq_course_code_section"),
]

# 已从模型中移除、需要从已存在表里删掉的列
COLUMN_DROPS: list[tuple[str, str]] = [
    # 课序号从课程迁到教学任务（迁移见 merge_duplicate_courses）
    ("courses", "section_no"),
    # 课程不再区分全/非全（区分只发生在教学任务 / 排课层）
    ("courses", "study_mode"),
    # 排课优先级随自动排课一并移除
    ("teaching_tasks", "priority"),
    # 教学任务与排课记录不再记录授课方式（线上/线下/实践）
    ("teaching_tasks", "teaching_mode"),
    ("schedule_slots", "teaching_mode"),
    # 教室场地：改用「校区 + 楼栋 + 教室名称」唯一标识，设备配置与备注不再维护
    ("venues", "code"),
    ("venues", "equipment"),
    ("venues", "remark"),
    # venues.campus / building / name 由 migrate_venue_hierarchy 迁移成功后自行删除
]

# 一次性数据迁移：靠 WHERE 条件保证幂等，首次执行后不再命中，可随每次启动安全执行
DATA_PATCHES: list[tuple[str, str]] = [
    # 排课记录学期为空的历史数据：从所属排课单继承学期（按学期查课表时不漏数据）
    ("schedule_slots",
     "UPDATE schedule_slots s JOIN schedule_sheets sh ON sh.id = s.sheet_id "
     "SET s.semester = sh.semester "
     "WHERE (s.semester IS NULL OR s.semester = '') AND sh.semester <> ''"),
    # 学分以教学计划为准，不再按学时自动重算；历史上 18 学时的 A209007B
    # 被自动算成 1.1，按实际计划修正为 1
    ("courses",
     "UPDATE courses SET credit = 1 "
     "WHERE code = 'A209007B' AND hours = 18 AND credit = 1.1"),
    # 教学任务导入曾直接落模型默认值 32，与课程总学时不一致；
    # 课程学时已维护时以课程为准回填（学时 0 表示待补，保留原值）
    ("teaching_tasks",
     "UPDATE teaching_tasks t JOIN courses c ON c.id = t.course_id "
     "SET t.total_hours = c.hours WHERE c.hours > 0 AND t.total_hours <> c.hours"),
    # 授课形式为空的历史班级：按名称 / 学习方式补默认值，
    # 否则按授课形式过滤的教学任务 / 排课班级下拉里选不到这些班级
    ("classrooms",
     "UPDATE classrooms SET class_form = CASE "
     "WHEN name LIKE '%集中%' THEN '非全日制集中班' "
     "WHEN study_mode = '非全日制' THEN '非全日制周末班' "
     "ELSE '全日制' END "
     "WHERE class_form IS NULL OR class_form = ''"),
    # 选课限制为空的教学任务：按授课形式补默认文案（之后可在表单里调整）
    ("teaching_tasks",
     "UPDATE teaching_tasks SET restriction = CASE class_form "
     "WHEN '全日制' THEN '仅限全日制工程管理选课' "
     "WHEN '非全日制周末班' THEN '仅限非全MEM周末班选课' "
     "WHEN '非全日制集中班' THEN '仅限非全MEM集中班选课' "
     "ELSE '' END "
     "WHERE (restriction IS NULL OR restriction = '') "
     "AND class_form IN ('全日制', '非全日制周末班', '非全日制集中班')"),
    # 课程容量以开课班级人数之和为准（导入的 Excel 通常没有这一列，班级人数也会后补）：
    # 每次启动重算一次，手工在页面上调过的容量会回到班级人数口径
    ("teaching_tasks",
     "UPDATE teaching_tasks t SET t.capacity = ("
     "SELECT COALESCE(SUM(c.student_count), 0) FROM teaching_task_classes tc "
     "JOIN classrooms c ON c.id = tc.class_id WHERE tc.task_id = t.id) "
     "WHERE EXISTS (SELECT 1 FROM teaching_task_classes tc2 WHERE tc2.task_id = t.id) "
     "AND t.capacity <> ("
     "SELECT COALESCE(SUM(c.student_count), 0) FROM teaching_task_classes tc "
     "JOIN classrooms c ON c.id = tc.class_id WHERE tc.task_id = t.id)"),
    # 选课限制仍是按班型生成的默认文案、且班级人数已维护的教学任务：
    # 换成按开课班级生成的「仅限 学习方式+班级名称 选课」（与表单自动生成口径一致）
    ("teaching_tasks",
     "UPDATE teaching_tasks t SET t.restriction = CONCAT('仅限 ', ("
     "SELECT GROUP_CONCAT("
     "CASE WHEN c.study_mode IN ('全日制', '非全日制') "
     "AND c.name NOT LIKE CONCAT('%', c.study_mode, '%') "
     "THEN CONCAT(c.study_mode, c.name) ELSE c.name END "
     "ORDER BY tc.id SEPARATOR '、') "
     "FROM teaching_task_classes tc JOIN classrooms c ON c.id = tc.class_id "
     "WHERE tc.task_id = t.id), ' 选课') "
     "WHERE t.restriction IN ('仅限全日制工程管理选课', '仅限非全MEM周末班选课', "
     "'仅限非全MEM集中班选课') "
     "AND EXISTS (SELECT 1 FROM teaching_task_classes tc3 "
     "JOIN classrooms c3 ON c3.id = tc3.class_id "
     "WHERE tc3.task_id = t.id AND c3.student_count > 0)"),
]

# 用 ADD COLUMN 补的列默认不带外键，这里补齐（缺失会导致删除主表记录后残留孤儿数据）
FOREIGN_KEY_PATCHES: list[tuple[str, str, str]] = [
    ("schedule_slots", "class_id",
     "ALTER TABLE schedule_slots ADD FOREIGN KEY (class_id) "
     "REFERENCES classrooms(id) ON DELETE SET NULL"),
    ("schedule_slots", "sheet_id",
     "ALTER TABLE schedule_slots ADD FOREIGN KEY (sheet_id) "
     "REFERENCES schedule_sheets(id) ON DELETE CASCADE"),
    # 教室三级化：building_id 指向楼栋，删除楼栋时其下教室一并删除
    ("venues", "building_id",
     "ALTER TABLE venues ADD FOREIGN KEY (building_id) "
     "REFERENCES buildings(id) ON DELETE CASCADE"),
    # 时间模板外键
    ("classrooms", "time_profile_id",
     "ALTER TABLE classrooms ADD FOREIGN KEY (time_profile_id) "
     "REFERENCES schedule_time_profiles(id) ON DELETE SET NULL"),
    ("programs", "time_profile_id",
     "ALTER TABLE programs ADD FOREIGN KEY (time_profile_id) "
     "REFERENCES schedule_time_profiles(id) ON DELETE SET NULL"),
]

# 已存在表新增的索引（用于导入数据与按人群查询）
INDEX_PATCHES: list[tuple[str, str, str]] = [
    ("teaching_tasks", "ix_task_section",
     "ALTER TABLE teaching_tasks ADD INDEX ix_task_section (semester, course_id, section_no)"),
    ("teaching_tasks", "uq_task_term_course_class_scheme",
     "ALTER TABLE teaching_tasks ADD UNIQUE INDEX uq_task_term_course_class_scheme "
     "(semester, scheme_id, course_id, section_no, class_id)"),
    ("schedule_slots", "ix_slot_day",
     "ALTER TABLE schedule_slots ADD INDEX ix_slot_day (semester, day_of_week, start_period)"),
    ("teaching_tasks", "uq_task_term_course_section_scheme",
     "ALTER TABLE teaching_tasks ADD UNIQUE KEY uq_task_term_course_section_scheme "
     "(semester, course_id, section_no, scheme_id)"),
    # 课序号迁到教学任务后，课程号恢复唯一
    ("courses", "uq_courses_code",
     "ALTER TABLE courses ADD UNIQUE INDEX uq_courses_code (code)"),
    # 班级排课：按「学期 + 班级」查某班级的课表
    ("schedule_slots", "ix_slot_class",
     "ALTER TABLE schedule_slots ADD INDEX ix_slot_class (semester, class_id)"),
    # 排课单：按排课单取排课记录
    ("schedule_slots", "ix_slot_sheet",
     "ALTER TABLE schedule_slots ADD INDEX ix_slot_sheet (sheet_id)"),
    # 教室三级化：按「所属楼栋 + 房间号」定位教室
    ("venues", "ix_venue_building_room",
     "ALTER TABLE venues ADD INDEX ix_venue_building_room (building_id, room_no)"),
]


def _table_exists(conn, table: str) -> bool:
    return (
        conn.execute(
            text(
                "SELECT COUNT(*) FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t"
            ),
            {"t": table},
        ).scalar()
        or 0
    ) > 0


def table_exists(engine, table: str) -> bool:
    """供启动流程判断表是否存在（如一次性数据迁移的触发条件）。"""
    with engine.connect() as conn:
        return _table_exists(conn, table)


def _column_exists(conn, table: str, column: str) -> bool:
    return (
        conn.execute(
            text(
                "SELECT COUNT(*) FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t AND COLUMN_NAME = :c"
            ),
            {"t": table, "c": column},
        ).scalar()
        or 0
    ) > 0


def _index_exists(conn, table: str, index: str) -> bool:
    return (
        conn.execute(
            text(
                "SELECT COUNT(*) FROM information_schema.STATISTICS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t AND INDEX_NAME = :i"
            ),
            {"t": table, "i": index},
        ).scalar()
        or 0
    ) > 0


def _foreign_key_exists(conn, table: str, column: str) -> bool:
    return (
        conn.execute(
            text(
                "SELECT COUNT(*) FROM information_schema.KEY_COLUMN_USAGE "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t "
                "AND COLUMN_NAME = :c AND REFERENCED_TABLE_NAME IS NOT NULL"
            ),
            {"t": table, "c": column},
        ).scalar()
        or 0
    ) > 0


def cleanup_legacy_schedule_schemes(engine) -> None:
    """一次性清理旧「排课方案」机制的数据（仅首次升级到排课单时执行）。

    按需求：旧排课数据直接删除；教学任务上的 scheme_id 置空并解除外键；
    旧 schedule_schemes 表整表移除。
    """
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM schedule_slots"))
        conn.execute(text("UPDATE teaching_tasks SET scheme_id = NULL"))
        # 找到 teaching_tasks -> schedule_schemes 的外键并解除，否则无法删表
        fk_names = [
            row[0] for row in conn.execute(text(
                "SELECT CONSTRAINT_NAME FROM information_schema.KEY_COLUMN_USAGE "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'teaching_tasks' "
                "AND COLUMN_NAME = 'scheme_id' AND REFERENCED_TABLE_NAME = 'schedule_schemes'"
            )).fetchall()
        ]
        for name in fk_names:
            conn.execute(text(f"ALTER TABLE teaching_tasks DROP FOREIGN KEY {name}"))
        conn.execute(text("DROP TABLE IF EXISTS schedule_schemes"))


def migrate_venue_hierarchy(conn) -> None:
    """把旧的「校区 / 楼栋 / 教室名称」拆成 campuses / buildings / venues 三级。

    迁移成功后才删除 venues 的 campus / building / name 旧列；只要有一步做不了
    （新表还没建好、新列还没加、旧库没有这些列），就整体放弃并保留旧列，
    下次启动继续重试——绝不能出现「没迁移却把旧列删了」的数据丢失。
    """
    if not _table_exists(conn, "venues"):
        return
    cols = {c["name"] for c in inspect(conn).get_columns("venues")}
    old_cols = {"campus", "building", "name"} & cols
    if not old_cols:
        return  # 已经是三级结构（或全新库）
    # 前置条件：新表与新列都必须就绪，缺一不动
    for table in ("campuses", "buildings"):
        if not _table_exists(conn, table):
            return
    if not {"building_id", "room_no"} <= cols:
        return

    room_expr = "v.name" if "name" in cols else "''"
    bname = "IF(v.building IS NULL OR v.building = '', '未分楼栋', v.building)"

    # 1) 旧校区文本 -> campuses
    conn.execute(text(
        "INSERT INTO campuses (name, created_at, updated_at) "
        "SELECT DISTINCT v.campus, NOW(), NOW() FROM venues v "
        "WHERE v.campus IS NOT NULL AND v.campus <> ''"
    ))
    # 2) 旧「校区 + 楼栋」-> buildings（楼栋为空归入「未分楼栋」）
    conn.execute(text(
        "INSERT INTO buildings (campus_id, name, short_name, created_at, updated_at) "
        f"SELECT c.id, {bname}, '', NOW(), NOW() FROM venues v "
        "JOIN campuses c ON c.name = v.campus "
        "WHERE v.campus IS NOT NULL AND v.campus <> '' "
        f"GROUP BY c.id, {bname}"
    ))
    # 3) 回填教室的所属楼栋与房间号
    conn.execute(text(
        "UPDATE venues v JOIN buildings b "
        "ON b.campus_id = (SELECT id FROM campuses WHERE name = v.campus) "
        f"AND b.name = {bname} "
        f"SET v.building_id = b.id, v.room_no = {room_expr}"
    ))
    # 4) 仍有楼栋为空的行，统一挂到默认校区下的「未分楼栋」
    leftover = conn.execute(
        text("SELECT COUNT(*) FROM venues WHERE building_id IS NULL")
    ).scalar() or 0
    if leftover:
        conn.execute(text(
            "INSERT INTO campuses (name, created_at, updated_at) "
            "SELECT :c, NOW(), NOW() FROM DUAL WHERE NOT EXISTS "
            "(SELECT 1 FROM campuses WHERE name = :c)"
        ), {"c": DEFAULT_CAMPUS})
        conn.execute(text(
            "INSERT INTO buildings (campus_id, name, short_name, created_at, updated_at) "
            "SELECT c.id, '未分楼栋', '', NOW(), NOW() FROM campuses c "
            "WHERE c.name = :c AND NOT EXISTS "
            "(SELECT 1 FROM buildings WHERE campus_id = c.id AND name = '未分楼栋')"
        ), {"c": DEFAULT_CAMPUS})
        conn.execute(text(
            "UPDATE venues v JOIN buildings b "
            "JOIN campuses c ON c.id = b.campus_id AND c.name = :c "
            "SET v.building_id = b.id, v.room_no = " + room_expr + " "
            "WHERE v.building_id IS NULL"
        ), {"c": DEFAULT_CAMPUS})

    # 5) 数据已全部搬入新表，这时才删旧列
    for col in sorted(old_cols):
        conn.execute(text(f"ALTER TABLE venues DROP COLUMN {col}"))


def merge_duplicate_courses(conn) -> None:
    """课序号从课程迁到教学任务的一次性数据迁移（幂等）。

    旧模型里「课程号 + 课序号」唯一定位一门课；新模型课程只按课程号唯一，
    课序号记在教学任务上。此处把同一课程号的多行课程合并为一行：
    被合并行的课序号写给引用它的教学任务（任务自身课序号为空时），
    最后删除被合并行。
    """
    if not _table_exists(conn, "courses") or not _column_exists(conn, "courses", "section_no"):
        return
    dups = conn.execute(text(
        "SELECT code FROM courses GROUP BY code HAVING COUNT(*) > 1"
    )).fetchall()
    for (code,) in dups:
        rows = conn.execute(text(
            "SELECT id, section_no FROM courses WHERE code = :c ORDER BY id"
        ), {"c": code}).fetchall()
        keeper_id, keeper_section = rows[0][0], rows[0][1] or ""

        def _fill_task(course_id: int, section: str) -> None:
            if not section:
                return
            # 该课程下已占用该课序号的学期（避免填出重复）
            taken = {
                r[0] for r in conn.execute(text(
                    "SELECT semester FROM teaching_tasks "
                    "WHERE course_id = :cid AND section_no = :s"
                ), {"cid": course_id, "s": section}).fetchall()
            }
            # 引用该课程、自身课序号为空的任务逐条填写；同一学期只填一个
            for tid, semester in conn.execute(text(
                "SELECT id, semester FROM teaching_tasks "
                "WHERE course_id = :cid AND (section_no IS NULL OR section_no = '') "
                "ORDER BY id"
            ), {"cid": course_id}).fetchall():
                if semester in taken:
                    continue
                conn.execute(text(
                    "UPDATE teaching_tasks SET section_no = :s WHERE id = :tid"
                ), {"s": section, "tid": tid})
                taken.add(semester)

        _fill_task(keeper_id, keeper_section)
        for cid, section in rows[1:]:
            _fill_task(cid, section or "")
            conn.execute(text("DELETE FROM courses WHERE id = :cid"), {"cid": cid})


def apply_patches() -> None:
    with engine.begin() as conn:
        # ---- 先确保 schedule_time_profiles 表存在 ----
        if not _table_exists(conn, "schedule_time_profiles"):
            conn.execute(text(
                "CREATE TABLE schedule_time_profiles ("
                "id INT PRIMARY KEY AUTO_INCREMENT, "
                "name VARCHAR(64) NOT NULL UNIQUE, "
                "description TEXT NULL, "
                "allowed_weekdays JSON NOT NULL, "
                "allowed_slot_ranges JSON NOT NULL, "
                "default_weeks VARCHAR(32) NOT NULL DEFAULT '', "
                "is_system_default INT NOT NULL DEFAULT 0, "
                "sort_order INT NOT NULL DEFAULT 0, "
                "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, "
                "updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP, "
                "extra JSON NULL"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            ))
        # ---- 学生档案（新建表） ----
        if not _table_exists(conn, "students"):
            conn.execute(text(
                "CREATE TABLE students ("
                "id INT PRIMARY KEY AUTO_INCREMENT, "
                "student_no VARCHAR(32) NOT NULL, "
                "name VARCHAR(32) NOT NULL, "
                "department VARCHAR(64) NOT NULL DEFAULT '', "
                "major VARCHAR(64) NOT NULL DEFAULT '', "
                "study_mode VARCHAR(16) NOT NULL DEFAULT '', "
                "admission_type VARCHAR(32) NOT NULL DEFAULT '', "
                "is_foreign INT NOT NULL DEFAULT 0, "
                "enroll_date VARCHAR(16) NOT NULL DEFAULT '', "
                "mentor_name VARCHAR(32) NOT NULL DEFAULT '', "
                "mentor_id INT NULL, "
                "remark TEXT NULL, "
                "extra JSON NULL, "
                "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, "
                "updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP, "
                "UNIQUE KEY uq_student_no (student_no), "
                "KEY idx_student_no (student_no), "
                "KEY idx_student_name (name), "
                "KEY idx_student_major (major), "
                "KEY idx_student_mentor (mentor_id), "
                "CONSTRAINT fk_student_mentor FOREIGN KEY (mentor_id) REFERENCES teachers(id) ON DELETE SET NULL"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            ))
        for table, column, ddl in PATCHES:
            if not _table_exists(conn, table) or _column_exists(conn, table, column):
                continue
            conn.execute(text(ddl))
            # 校区顺序号首次补列时按 id 回填，保持既有顺序；之后页面编辑不再被覆盖
            if (table, column) == ("campuses", "sort_order"):
                conn.execute(text("UPDATE campuses SET sort_order = id"))
        # 结构性数据迁移：教室三级化，需在删旧列之前把数据搬进新表
        migrate_venue_hierarchy(conn)
        # 结构性数据迁移：课序号从课程迁到教学任务，需在删 courses.section_no 列之前执行
        merge_duplicate_courses(conn)
        # 已废弃的列：模型不再使用，直接删掉
        for table, column in COLUMN_DROPS:
            if not _table_exists(conn, table) or not _column_exists(conn, table, column):
                continue
            conn.execute(text(f"ALTER TABLE {table} DROP COLUMN {column}"))
        # 数据迁移：条件本身幂等，重复执行无副作用
        for table, dml in DATA_PATCHES:
            if not _table_exists(conn, table):
                continue
            conn.execute(text(dml))
        # 先删旧索引，再建新索引（唯一约束变更需要先放开）
        for table, index in INDEX_DROPS:
            if not _table_exists(conn, table) or not _index_exists(conn, table, index):
                continue
            conn.execute(text(f"DROP INDEX {index} ON {table}"))
        for table, index, ddl in INDEX_PATCHES:
            if not _table_exists(conn, table) or _index_exists(conn, table, index):
                continue
            conn.execute(text(ddl))
        # 补齐后加列时缺失的外键约束（否则删除主表记录会留下孤儿数据）
        for table, column, ddl in FOREIGN_KEY_PATCHES:
            if not _table_exists(conn, table) or not _column_exists(conn, table, column):
                continue
            if _foreign_key_exists(conn, table, column):
                continue
            conn.execute(text(ddl))
        # 预置排课时间模板 + 回填班级默认模板（幂等）
        seed_time_profiles(conn)


def seed_time_profiles(conn) -> None:
    """插入 3 条默认时间模板并回填现有班级的 time_profile_id。

    第一次启动时 create_all 会建好 schedule_time_profiles 表，
    这里负责插入数据 + 关联。后续重启幂等，不影响已手动设置模板的班级。
    """
    if not _table_exists(conn, "schedule_time_profiles"):
        return

    defaults = [
        # name, allowed_weekdays, allowed_slot_ranges, default_weeks, is_system_default, sort_order
        ("全日制", "[1,2,3,4,5]", "[[1,2],[3,4],[5,6],[7,8]]", "1-16", 1, 1),
        ("非全日制周末班", "[6,7]", "[[1,2],[3,4],[5,6],[7,8]]", "1-16", 1, 2),
        ("非全日制集中班", "[4,5,6,7]", "[[1,2],[3,4],[5,6],[7,8]]", "1-16", 1, 3),
    ]
    for name, weekdays, slot_ranges, weeks, is_sys, sort in defaults:
        # 先查是否已存在
        exists = conn.execute(
            text("SELECT COUNT(*) FROM schedule_time_profiles WHERE name = :n"),
            {"n": name}
        ).scalar() or 0
        if exists:
            continue
        conn.execute(text(
            "INSERT INTO schedule_time_profiles "
            "(name, description, allowed_weekdays, allowed_slot_ranges, "
            "default_weeks, is_system_default, sort_order, created_at) "
            "VALUES (:n, '系统预置模板', :w, :s, :dw, :isd, :so, NOW())"
        ), {"n": name, "w": weekdays, "s": slot_ranges, "dw": weeks, "isd": is_sys, "so": sort})

    # 回填：classrooms / programs 按 class_form 关联默认模板
    # 注：不能直接 JOIN（新表 collation 与 classrooms 表不一致时会报 1267 错误），
    # 改用 Python 侧映射做 UPDATE ... WHERE class_form = :form 的批量更新
    profiles = {
        row[0]: row[1] for row in conn.execute(
            text("SELECT name, id FROM schedule_time_profiles")
        ).fetchall()
    }
    if _table_exists(conn, "classrooms") and _column_exists(conn, "classrooms", "class_form"):
        for form in ("全日制", "非全日制周末班", "非全日制集中班"):
            pid = profiles.get(form)
            if not pid:
                continue
            conn.execute(text(
                "UPDATE classrooms SET time_profile_id = :pid "
                "WHERE (time_profile_id IS NULL OR time_profile_id = 0) "
                "AND class_form = :f"
            ), {"pid": pid, "f": form})
    if _table_exists(conn, "programs") and _column_exists(conn, "programs", "class_form"):
        for form in ("全日制", "非全日制周末班", "非全日制集中班"):
            pid = profiles.get(form)
            if not pid:
                continue
            conn.execute(text(
                "UPDATE programs SET time_profile_id = :pid "
                "WHERE (time_profile_id IS NULL OR time_profile_id = 0) "
                "AND class_form = :f"
            ), {"pid": pid, "f": form})
