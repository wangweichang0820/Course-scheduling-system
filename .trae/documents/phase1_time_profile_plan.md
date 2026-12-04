# Phase 1: 时间模板化（schedule_time_profiles）实施计划

## 一、背景与目标

### 1.1 问题
当前全日制 / 非全日制周末班 / 非全日制集中班三种授课形式的"可用星期/可用节次块"是业务约定俗成的隐式硬编码：
- 前端 `schedule.js` 中 `CLASS_FORM_WEEKDAYS` 写死：全日制 [1-5]、周末班 [6-7]、集中班 [4-7]
- 排课网格按班型过滤星期列、合并节次块
- 新增第四种班型必须改代码

### 1.2 目标
引入 **时间模板（schedule_time_profiles）** 实体，让"什么班型能在什么时间段排课"变成数据库可配置的内容：
- 每张模板定义可用星期 + 可用节次区间 + 适用周次范围
- 模板与 **班级（ClassRoom）** 直接关联（通过 class_form 作为桥接：class_form → 默认 time_profile_id）
- 前端排课网格从模板读取可用星期/节次，而非硬编码
- 预置 3 条默认模板（全日制 / 非全日制周末班 / 非全日制集中班）保证软著快照数据无缝兼容

### 1.3 设计原则
- **平滑过渡**：现有 3 种班型通过预置模板 + class_form 桥接自动获得 time_profile，无需手动操作
- **渐进式迁移**：classroom / program 表先加 time_profile_id 可空字段；排课逻辑优先读 time_profile，缺失时 fallback 到旧硬编码
- **CRUD 零成本**：复用现有 ENTITY_REGISTRY + ModuleView 机制新增模板管理页面

---

## 二、代码调研结论

### 2.1 硬编码分布（需消除）

| 位置 | 文件 | 硬编码内容 | 处理方式 |
|------|------|-----------|---------|
| 后端模型枚举 | backend/app/models/org.py:L9-L14 | CLASS_FORM_OPTIONS = [全日制/非全日制周末班/非全日制集中班] | **保留**（这是业务分类，不是时间配置） |
| 前端核心工具 | frontend/src/utils/schedule.js:L19-L42 | CLASS_FORM_WEEKDAYS 写死三种班型的可用星期 | 改为调 `/api/schedule-time-profiles/{id}` 读取；classroom 关联 time_profile_id |
| 前端核心工具 | frontend/src/utils/schedule.js:L44-L112 | buildDisplayTimeslots 按非全日制班型合并节次行 | 改为读取 time_profile 的 slot_ranges |
| 前端视图 | frontend/src/views/ScheduleView.vue:L258-L295 | 按 sheetInfo.class_form 过滤排课网格星期列 | 改为读取当前 sheet 所属班级的 time_profile |
| 后端服务 | backend/app/services/scheduling/serialize.py:L39-L61 | 按 class_form 过滤教学任务 | **保留**（业务分类过滤，不是时间配置） |
| 后端服务 | backend/app/services/sheets.py:L60-L70 | 判断 class_form 是否集中班 | **保留**（集中班有特殊整单周次逻辑，属于业务分类） |
| 种子数据 | backend/app/services/seed.py:L30-L53 | 8 个班级硬编码 class_form | 新增 time_profile_id 预置值 |

### 2.2 现有实体注册机制（复用）

新增实体只需修改 4 个文件，前后端 CRUD 自动打通：
1. `backend/app/models/` 下新建模型类（继承 Base）
2. `backend/app/services/module_schema.py` 的 `MODULE_SCHEMAS` 加字段定义
3. `backend/app/services/records.py` 的 `ENTITY_REGISTRY` 加一行注册
4. `frontend/src/api/index.js` 的 `ENTITY_PATH` 加 path 映射
5. `frontend/src/router/index.js` 加菜单路由指向 ModuleView.vue

---

## 三、改动清单

### 3.1 新建文件（2 个）

| 文件 | 内容 |
|------|------|
| `backend/app/models/time_profile.py` | ScheduleTimeProfile 模型：id, name, description, allowed_weekdays(JSON), allowed_slot_ranges(JSON), default_weeks, is_system_default, sort_order |
| `backend/app/services/scheduling/time_profile.py` | 时间模板服务层：get_default_for_class_form(), validate_slot_against_profile(), profile_to_frontend_weekdays() |

### 3.2 需修改文件（12 个）

**后端模型 & 迁移**
- `backend/app/models/__init__.py` — 导出新模型
- `backend/app/services/schema.py` — apply_patches 中：新建 schedule_time_profiles 表；classrooms / programs 加 time_profile_id 可空外键；插入 3 条默认模板；回填现有 classroom 的 time_profile_id
- `backend/app/models/org.py` — ClassRoom / Program 加 time_profile_id 字段 + relationship

**后端实体注册**
- `backend/app/services/module_schema.py` — MODULE_SCHEMAS 加 schedule_time_profiles 的字段定义
- `backend/app/services/records.py` — ENTITY_REGISTRY 注册新实体
- `backend/app/services/sheets.py` — 排课单列表新增 profile 过滤（可选增强）

**后端排课校验（可选增强）**
- `backend/app/services/scheduling/conflicts.py` — 保存时读取 time_profile，对超出可用时段的排课返回"超出时间模板限制"校验错误

**前端实体注册**
- `frontend/src/api/index.js` — ENTITY_PATH 加 schedule_time_profiles 映射
- `frontend/src/router/index.js` — "基础信息"下新增"时间模板"子菜单（entity: 'schedule_time_profiles'）

**前端核心逻辑**
- `frontend/src/utils/schedule.js` — 移除 CLASS_FORM_WEEKDAYS 硬编码，新增 getProfileForClassroom() 异步方法从 API 读取；buildDisplayTimeslots 改为读 profile
- `frontend/src/views/ScheduleView.vue` — 进入页面时加载当前 sheet 所属班级的 time_profile，传给排课网格

---

## 四、实施步骤

### Step 1: 后端 — 模型 + 迁移 + 预置数据
1. 新建 `backend/app/models/time_profile.py`，定义 ScheduleTimeProfile 模型
2. 更新 `backend/app/models/__init__.py` 导出
3. 在 `backend/app/services/schema.py` 的 apply_patches 中：
   - CREATE TABLE schedule_time_profiles
   - ALTER TABLE classrooms / programs ADD time_profile_id
   - INSERT 3 条默认模板（全日制 [1-5], 非全日制周末班 [6-7], 非全日制集中班 [4-7]）
   - UPDATE classrooms SET time_profile_id 按 class_form 回填
4. ClassRoom / Program 模型加 time_profile_id + relationship
5. 新建 `backend/app/services/scheduling/time_profile.py` 服务层

### Step 2: 后端 — 实体注册（CRUD 自动化）
1. `module_schema.py` 加 schedule_time_profiles 字段定义
2. `records.py` 加 ENTITY_REGISTRY 条目
3. 重启后端，验证 GET /api/schemas/schedule-time-profiles 返回字段 schema
4. 验证 POST /api/schedule-time-profiles 可创建新模板

### Step 3: 前端 — 实体注册（CRUD 自动化）
1. `frontend/src/api/index.js` 加 ENTITY_PATH 映射
2. `frontend/src/router/index.js` 加"基础信息 → 时间模板"子菜单路由
3. 启动前端，验证菜单出现、列表页可打开、CRUD 正常

### Step 4: 前端 — 替换硬编码为动态读取
1. `frontend/src/utils/schedule.js`：
   - 移除 CLASS_FORM_WEEKDAYS 常量
   - 新增 async function getProfileForClassroom(classroomId) 调 `/api/classrooms/{id}` 拿 time_profile_id 再调 `/api/schedule-time-profiles/{id}`
   - 暴露 profile.weekdays / profile.slot_ranges 给排课网格
2. `frontend/src/views/ScheduleView.vue`：
   - 进入页面时调用 getProfileForClassroom(sheetInfo.classroom_id)
   - 排课网格组件接收 profile 作为 prop

### Step 5: 后端 — 排课校验增强（超出模板时段拦截）
1. `backend/app/services/scheduling/conflicts.py` 的 slot 保存校验中：
   - 读取当前 slot 所属班级的 time_profile
   - 检查 weekday 是否在 allowed_weekdays 内，slot range 是否在 allowed_slot_ranges 内
   - 超出则返回 400 + "超出时间模板限制：当前时段不在该班型的可用时间范围内"

### Step 6: 重启 + 验证 + 提交
1. 重启后端 + 前端
2. 冒烟：现有全日制/周末班/集中班排课页面正常打开、网格正确显示可用星期列
3. 冒烟：创建新模板 → 把某班级指向新模板 → 排课网格变化
4. 冒烟：后端 slot 保存校验拦截 + 错误信息
5. git commit + push

---

## 五、数据迁移设计

```sql
-- 1. 建表
CREATE TABLE schedule_time_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,  -- MySQL: AUTO_INCREMENT
    name VARCHAR(64) NOT NULL,
    description VARCHAR(256),
    allowed_weekdays JSON NOT NULL,        -- [1,2,3,4,5]
    allowed_slot_ranges JSON NOT NULL,     -- [[1,2],[3,4]]
    default_weeks VARCHAR(32),             -- "1-16"
    is_system_default BOOLEAN DEFAULT 0,
    sort_order INTEGER DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 2. 加字段
ALTER TABLE classrooms ADD COLUMN time_profile_id INTEGER REFERENCES schedule_time_profiles(id);
ALTER TABLE programs ADD COLUMN time_profile_id INTEGER REFERENCES schedule_time_profiles(id);

-- 3. 预置数据
INSERT INTO schedule_time_profiles (name, allowed_weekdays, allowed_slot_ranges, default_weeks, is_system_default, sort_order) VALUES
('全日制', '[1,2,3,4,5]',  '[[1,2],[3,4],[5,6],[7,8]]', '1-16', 1, 1),
('非全日制周末班', '[6,7]', '[[1,2],[3,4],[5,6],[7,8]]', '1-16', 1, 2),
('非全日制集中班', '[4,5,6,7]', '[[1,2],[3,4],[5,6],[7,8]]', '1-16', 1, 3);

-- 4. 回填
UPDATE classrooms SET time_profile_id = (
    SELECT id FROM schedule_time_profiles WHERE
    (class_form = '全日制' AND name = '全日制') OR
    (class_form = '非全日制周末班' AND name = '非全日制周末班') OR
    (class_form = '非全日制集中班' AND name = '非全日制集中班')
);
```

---

## 六、校验清单

| # | 场景 | 预期结果 |
|---|------|---------|
| 1 | 启动后浏览器打开「基础信息 → 时间模板」 | 菜单出现、列表展示 3 条默认模板 |
| 2 | 点击「编辑」修改全日制模板 allowed_weekdays 为 [1,2,3] 并保存 | 保存成功、刷新后排课网格只剩周一~周三列 |
| 3 | 新建模板"暑期集中班" + 创建新班级指向它 | 班级排课网格按新模板显示可用星期 |
| 4 | 全日制班级尝试在周六排课（前端硬拦截） | 排课网格周六列不可点 / 后端返回 400 |
| 5 | 不关联任何 time_profile 的老班级 | fallback 到旧硬编码逻辑（兼容） |
| 6 | 接口冒烟：GET /api/schemas/schedule-time-profiles 返回字段定义 | 包含 name/allowed_weekdays/allowed_slot_ranges 等 |
| 7 | 接口冒烟：GET /api/schedule-time-profiles 返回 3 条系统默认模板 | is_system_default=true |

---

## 七、风险与处理

| 风险 | 等级 | 处理 |
|------|------|------|
| MySQL JSON 字段读写兼容性（PyMySQL + SQLAlchemy JSON） | 中 | apply_patches 里用 db.execute(raw SQL) 而非模型；Python 端读写统一用 json.dumps/json.loads |
| 前端 ModuleView 对 JSON 类型字段的表单渲染 | 中 | allowed_weekdays / allowed_slot_ranges 在 MODULE_SCHEMAS 中指定 type: 'json' 或 type: 'textarea'，前端用 JSON.parse 做校验；同时提供快捷勾选（星期勾选框 + 节次范围按钮） |
| 软著快照数据中部分班级 class_form 为空字符串 | 低 | apply_patches 回填时跳过空值，保留 NULL → 前端 fallback 到旧硬编码 |
| 后端重启后迁移幂等性 | 低 | apply_patches 中每个 patch 先检查表/列是否存在，已存在则跳过（项目已有此模式） |
| 前端排课网格改动可能破坏现有排课交互体验 | 中 | Step 4 保持 buildDisplayTimeslots 函数签名不变，只替换内部数据源；冒烟测试覆盖 3 种班型排课操作 |

---

## 八、后续 Phase 计划（预告）

本计划完成后，继续按优先级路线推进：
- **Phase 2**：前端筛选维度（学院 → 阶段 → 专业，轻量版，1-2 天）
- **Phase 3**：贪心自动排课（约束引擎 + 贪心算法 + 结果确认 UI，7-10 天）
- **Phase 4**：组织架构字典表 + RBAC（归属绑定 + 角色权限，8-14 天）
