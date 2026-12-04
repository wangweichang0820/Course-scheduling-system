# Phase 4: 用户角色扩展 + 学院数据范围（RBAC 第一版）实施计划

## 一、目标

新增「学院教务员」角色：绑定到某个学院，登录后只能看到/管理本院的排课单与教学任务；管理员可在「用户与角色」页面创建、编辑、重置密码、停用账号。

## 二、设计决策（避免过度设计）

- **角色定义代码化**（`ROLE_PERMISSIONS` 常量），不建 roles 表——新增角色只需改一行代码 + 路由 meta，不动表结构
- **数据范围数据库化**：`users.department_id` 绑定学院，后端列表接口按学院过滤
- **第一版过滤范围**：排课单列表 + 教学任务列表（教务核心场景）；教室/教师/课程等基础信息仍全员可见
- 用户管理做专用页面（密码字段不适合通用实体 CRUD）

## 三、代码调研结论

| 组件 | 现状 | 改动 |
|------|------|------|
| `User` 模型 | role: admin/teacher/viewer，无学院字段 | 加 `department_id` FK |
| `deps.py` | `require_admin`（role=="admin"）、`resolve_teacher` | 加 `require_staff`（admin 或 dept_admin）；dept_admin 专属依赖 |
| `security.py` | hash_password/verify_password 现成 | 复用 |
| 排课单列表 | `services/sheets.py:list_sheets(class_id, class_form, semester)` | 加 `department_id` 参数过滤 |
| 教学任务列表 | `api/scheduling/queries.py` | 同上 |
| ClassRoom / TeachingTask | 均已有 `department_id` | 直接作为过滤字段 |
| 前端 `canSee` | `meta.admin` / `meta.teacher===false` | 加 `meta.deptOk`（学院教务员可访问的业务页标记） |
| 前端 auth store | isAdmin/isTeacher | 加 isDeptAdmin |
| 登录响应 | 返回 role/teacher_id | 加 department_id |

## 四、改动清单

### 新建文件（2 个）

| 文件 | 内容 |
|------|------|
| `backend/app/api/users.py` | 用户管理 API：列表/创建/编辑/重置密码/停用（仅 admin） |
| `frontend/src/views/UserView.vue` | 用户与角色管理页：列表 + 新建/编辑弹窗 + 重置密码 |

### 修改文件（约 7 个，均为小改）

- `backend/app/models/user.py` — 加 department_id
- `backend/app/services/schema.py` — 迁移：users 加列
- `backend/app/api/deps.py` — require_staff 依赖 + dept_admin 语义
- `backend/app/api/auth.py` — 登录响应带 department_id
- `backend/app/api/scheduling/queries.py` — 任务列表按学院过滤
- `backend/app/services/sheets.py` + `api/scheduling/sheets.py` — 排课单列表按学院过滤
- `frontend/src/stores/auth.js` — isDeptAdmin
- `frontend/src/router/index.js` — /users 路由 + 业务页 meta.deptOk + 守卫放行 dept_admin
- `frontend/src/layouts/MainLayout.vue` — 菜单 canSee 扩展 + roleText
- `frontend/src/api/index.js` — users API 封装

## 五、实施步骤

1. **后端模型+迁移**：User.department_id；schema.py 加列 patch
2. **后端鉴权**：deps.py `require_staff`（admin 或 dept_admin）；登录响应带 department_id
3. **后端数据范围**：list_sheets + 任务列表接口接收 current_user，dept_admin 注入本院 department_id 过滤
4. **后端用户管理 API**：users.py（创建账号默认 must_change_password=1，初始密码随机或指定）
5. **前端**：auth store isDeptAdmin → 路由守卫 + canSee（meta.deptOk 业务页）→ UserView 页面 + 路由
6. **冒烟**：创建"学院教务员"账号（绑学院1）→ 登录 → 只看到本院排课单 → 无法访问用户管理 API
7. git commit + push

## 六、校验清单

| # | 场景 | 预期 |
|---|------|------|
| 1 | admin 创建学院教务员（绑学院） | 成功，初始密码 must_change_password=1 |
| 2 | 该账号登录 | 登录响应带 role=dept_admin + department_id；角色显示「学院教务员」 |
| 3 | 该账号打开排课单列表 | 只看到本院班级的排课单 |
| 4 | 该账号打开教学任务 | 只看到本院任务 |
| 5 | 该账号访问 /users 页面 | 前端菜单不显示；直接调 API 返回 403 |
| 6 | 该账号排课/保存 | 正常（require_staff 放行） |
| 7 | admin 用户管理页 | 列表/新建/重置密码/停用全通；不能停用自己 |

## 七、风险与处理

| 风险 | 处理 |
|------|------|
| dept_admin 无学院绑定（department_id 为空） | 视为"未授权教务员"：只能查看，不能写（回落 viewer 语义）并在前端提示 |
| 现有班级数据 department_id 为空 | 学院教务员看不到这些班级的排课单（口径一致：无学院归属=不归任何教务员管）；admin 不受影响 |
| 教师账号与用户管理页交叉 | 用户管理页只管 dept_admin/viewer/admin 账号；教师账号仍走任课老师页开通 |
| 前端路由守卫改动影响现有角色 | meta.deptOk 只增不改；admin/teacher 行为不变 |

## 八、范围外（后续迭代）

- 动态角色表 + 权限勾选 UI
- 教室/教师/课程基础信息的学院过滤
- 学院教务员的操作审计日志
