# Course scheduling system

FastAPI + Vue 3 + MySQL 的研究生课程排课系统，服务于全日制、非全日制周末班、非全日制集中班
三类研究生的排课业务：

```text
学年学期与校历 → 班级 / 任课老师 / 课程 / 教室场地 → 教学任务（多通道导入）→ 排课与课表 → 冲突体检 → 教务格式导出
```

系统与学校教务系统的关系是「任务在下、结果回上」：教务侧下发的教学任务与课表经导入进入本系统，
排课结果按教务模板导出回传。**学生选课与成绩管理不在本系统范围内**，由学校教务系统承担。

## 一、技术选型

| 层 | 技术 | 说明 |
| --- | --- | --- |
| 前端 | Vue 3 + Vite 6 + Element Plus + Pinia + vue-router（hash） | 菜单按角色与班型动态生成；课表网格手机端可横向滑动 |
| 后端 | FastAPI + SQLAlchemy 2 + Pydantic + PyMySQL | 通用 CRUD 引擎 + 排课领域服务；单进程 uvicorn |
| 数据库 | MySQL 8.4（本地开发跑在 WSL Docker，独立端口 3307） | 软著快照 34 张表，utf8mb4；业务表带 JSON 扩展字段 |
| 导出 | 后端 openpyxl / 前端 ExcelJS（动态 import） | 教务 23 列模板；简版与分周 xlsx |
| 鉴权 | bcrypt 口令散列 + JWT（HS256，12 小时） | 角色：admin / teacher / viewer |

## 二、目录结构

```text
Course scheduling system/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── auth.py / deps.py             # 登录、改密、鉴权依赖
│   │   │   ├── teachers.py                   # 教师账号开通 / 重置密码
│   │   │   ├── entities.py                   # 通用 CRUD 路由
│   │   │   ├── import_batches.py             # 模板导入 / 网格识别 / 地点导入批次
│   │   │   ├── messages.py                   # 课表留言板
│   │   │   └── scheduling/                   # 排课接口（按资源拆分）
│   │   │       ├── sheets.py / week_groups.py / slots.py
│   │   │       ├── audits.py                 # 学期冲突体检与确认/忽略
│   │   │       ├── teacher_schedule.py       # 教师课表与逐周标注
│   │   │       ├── exports.py / imports.py   # 教务格式导出、往年排课导入
│   │   │       └── queries.py / timeslots.py # 课表查询、学期与节次
│   │   ├── models/                           # 组织、课程、教学任务、排课、标注、留言、用户
│   │   ├── services/
│   │   │   ├── scheduling/                   # 排课领域：冲突、体检、周次、课表、标注
│   │   │   ├── records.py / module_schema.py # 实体注册表与字段定义（表单/列表/校验/导入导出共用）
│   │   │   ├── data_transfer.py              # 通用 Excel 导入导出
│   │   │   ├── grid_import.py                # 网格课表识别导入
│   │   │   ├── location_import.py            # 上课地点批量回写
│   │   │   ├── schedule_import*.py           # 往年排课 Excel 两种格式解析
│   │   │   ├── schedule_export.py            # 教务 23 列导出
│   │   │   └── seed.py / schema.py           # 预置数据与启动期结构补丁
│   │   └── main.py
│   ├── scripts/smoke_test.py                 # 接口冒烟测试
│   └── requirements.txt
├── frontend/
│   ├── src/views/        # 12 个页面：我的课表、校历、模块页、排课单、排课编辑、冲突校验、
│   │                     # 导入确认、教师课表、留言板等
│   ├── src/components/   # 课表网格、周次选择、导入/导出弹窗、标注弹窗等 28 个组件
│   ├── src/utils/        # 课表渲染、导出、草稿同步、任务配色、周次换算
│   ├── src/composables/  # useIsMobile、useScheduleDraft
│   └── vite.config.js    # /api、/uploads 代理到 8001
├── docker-compose.yml    # 本地 MySQL 容器
└── dev.ps1               # 本地一键启动 / 停止 / 重启
```

## 三、快速启动

### 1. 数据库（WSL Docker）

```powershell
# 首次：起 MySQL 容器
wsl -d Ubuntu-22.04 -- docker compose -f "/mnt/d/project/Course scheduling system/docker-compose.yml" up -d

# 已导入软著申请数据快照
# 源文件：Sch_Clas_MS/backup/anon_db/stuinfo_anon_20261121_171931.sql.gz
```

连接信息在 `backend/.env` 中配置（`DB_HOST / DB_PORT / DB_USER / DB_PASSWORD / DB_NAME`）。
`AUTO_CREATE_TABLES=false`、`AUTO_SEED=false`，避免启动时改写软著快照数据。

### 2. 后端

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m uvicorn app.main:app --host 0.0.0.0 --port 8001
```

启动时执行结构补丁（`apply_patches`）与必要的节次日/标注同步；不会自动创建表或写入种子账号。
接口文档：<http://127.0.0.1:8001/docs>

### 3. 前端

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev -- --strictPort
```

打开 <http://127.0.0.1:5174>。管理员默认账号 `admin / admin123`；其他虚构角色账号保存在数据库 `users` 表中。

### 4. 一键脚本

```powershell
powershell -ExecutionPolicy Bypass -File .\dev.ps1                 # 启动并等待就绪
powershell -ExecutionPolicy Bypass -File .\dev.ps1 -Action restart # 改后端代码后重启
powershell -ExecutionPolicy Bypass -File .\dev.ps1 -Action status  # 查看端口与健康状态
powershell -ExecutionPolicy Bypass -File .\dev.ps1 -Action stop    # 停止
```

后端不开启 `--reload`（Windows 下 spawn 子进程会静默死亡），修改后端代码后需 `-Action restart`。

## 四、功能模块

左侧菜单：**我的课表 → 学年学期与校历 → 基础信息 → 教学任务 → 排课与课表 → 留言板**。

### 1. 我的课表（登录默认页）

- 管理员看全校班级课表，教师只看本人有课的班级；按班型筛选、按周次过滤
- 课表统一为「星期为列、节次为行」的网格，手机端横向滑动、节次列吸左固定
- 教师视角下他人课程以遮挡块呈现，不暴露课程名与教室

### 2. 学年学期与校历

- 学期滑窗横向浏览全部学期，单击看校历、双击编辑；按月平铺校历卡片
- 工作日 / 周末 / 法定假日 / 调休上班日分别着色，今天高亮，非本学期日期淡化
- 学期标识由「学年 + 季节（秋季/春季/夏季）」自动生成（如 `2026-2027 秋季`），改名时引用记录同步更新
- 节假日维护在弹窗中完成；教师角色只读

### 3. 基础信息

- **班级**：编码、名称、学习方式、授课形式（决定排课可用星期与节次块）、专业、年级、容量、班主任
- **任课老师**：工号、姓名、职称、院系；工号即登录用户名；页内可开通账号、重置密码
- **课程**：课程号、课序号、名称、学分、学时、考核方式；唯一键「课程号 + 课序号」；
  **不设任课教师与学期**——任课关系与学期归属都在教学任务上维护
- **教室场地**：校区 → 楼栋 → 教室三级；楼栋简称用于课表与冲突提示的短文案（如「思源楼 105」）；
  教室可设类型、容量、启用状态

### 4. 教学任务（三个班型 + 导入与确认）

- 按授课形式拆成 **全日制 / 非全日制周末班 / 非全日制集中班** 三个子菜单，只显示本形式数据
- 关键字段：课程、课序号、主讲教师与第二位教师、归属班级（可空，研究生公共课常跨班）、
  总课时 / 周课时、每周次数 / 每次节数、起止周与周次位图、考核方式、选课限制说明、本研分列容量
- 周次用勾选框选择（1-24 周），支持「第1-16周 / 第1-8周 / 第9-16周 / 全选 / 清空」快捷操作，
  保存为位图，列表显示为「第01-08周」
- 新建任务时学期默认填入当前学期的下一学期
- **导入与确认**（仅管理员）：三个导入通道的数据一律先进待确认批次，逐行核对后入库
  - 模板导入：教务导出格式；表头接受等价写法（课程号 / 课程代码、总学时 / 授课总学时…），
    下拉值接受等价取值（是 / 否 → 全日制 / 非全日制）；重复导入按「学期 + 课程 + 课序号 + 授课形式」更新
  - 网格课表识别导入：院系下发的「一格多课」网格课表，按班级区块切分、从单元格文本解析课程/教师/周次/教室，
    待补字段留空并标注
  - 上课地点导入：把排课记录的地点字段批量回写（校内外实践、线上会议等）

### 5. 排课与课表

- 同样按三个班型拆分子菜单，每个子菜单只展示该授课形式的排课单
- **排课单**：一个班级的课表容器，同班级可并存多张（如正式版 / 备选版），绑定学期，集中班另设整单周次；
  支持改名、改归属、整单复制、批量删除
- **周次组**：一张排课单可建多组周次（如「前半学期组」「双周组」），排课时直接套用
- **网格排课**：在星期 × 节次网格上点击即排、再点即改，支持批量保存、拖拽调整、锁定保护与清空未锁定记录
- **冲突校验**：学期全量体检，20 项规则（11 项错误 + 9 项提醒），可逐条确认或忽略并留痕回退
- **教师课表**：以教师为主体看全学期课表，可叠加「本科课程」「开会」等逐周标注，支持批量导出简表（zip）
- **导出**：按教务「排课导入」模板 23 列导出 xlsx；另提供简版与分周版式

### 6. 留言板

- 教师提交排课要求与意见，管理员查看全部并回复；教师只见本人相关留言

### 7. 角色与权限

| 能力 | admin | teacher | viewer |
| --- | --- | --- | --- |
| 我的课表 | 全校 | 本人有课班级 | 只读 |
| 学年学期与校历 | 读写 + 节假日维护 | 只读 | 只读 |
| 基础信息 | 读写 + 导入 | 不可见 | 只读 |
| 教学任务 | 读写 + 导入确认 | 本人 | 只读 |
| 排课与课表 | 读写 + 复制 + 导出 | 不可见 | 不可见 |
| 冲突校验 | 执行 + 确认/忽略 | 不可见 | 查看 |
| 教师课表与标注 | 读写（代维护） | 读写（本人） | 只读 |
| 留言板 | 查看 + 回复 | 本人 | 只读 |

前端菜单隐藏只是体验优化，真正的边界在服务端：越权访问返回 403，写操作二次校验。

## 五、排课核心设计

### 1. 数据模型

```text
teaching_tasks ──┐
                 ├─ schedule_sheet_tasks（勾选关系）
schedule_sheets ─┘        │
     │                    └─ schedule_slots（排课记录：星期 + 节次区间 + 周次位图 + 地点）
     └─ schedule_week_groups（周次组：位图 + 排序）
```

排课记录是核心事实表，`semester / task_id / sheet_id / class_id` 分别建索引。

### 2. 周次表示

周次以 **0/1 位图**（`week_pattern`，长度对齐学期总周数）为第一表示，
同时保留 `start_week / end_week / week_type` 兼容历史数据；位图非空时优先。

```text
111111110000000000 = 第1-8周       1010101010101010 = 单周
```

### 3. 保存时冲突校验

对每条提交记录执行三段重叠判定：**星期相等 + 节次区间相交 + 周次集合交集非空**。

| 情形 | 处理 |
| --- | --- |
| 教室占用冲突 | 硬拒绝，返回具体教室与时间（不提供放行开关） |
| 教师时间冲突 | 默认拒绝；前端二次确认后带 `force=true` 重新提交可放行 |
| 超出教学任务总课时 | 默认拒绝；确认后带 `allow_over_hours=true` 可放行 |
| 同一班级同一时段排多门课 | 业务允许，不判冲突 |

### 4. 学期全量体检（20 项）

保存校验只看当前排课单，体检以学期为范围扫描全部排课 + 教师标注：

| 级别 | 规则 |
| --- | --- |
| 错误（11） | 教师时间冲突、标注课程教师时间冲突、教室占用冲突、教学任务重复排课、合班课程时间/地点不一致、周次超出学期、周次缺失、周次码非法、节次或星期非法、集中班周次越界、超出总课时 |
| 提醒（9） | 教室疑似冲突（文本比对）、周末班排在工作日、课时未排满、教室已停用、线上课缺会议链接、学期不一致、排课单未绑定学期、排课未归属排课单、教学任务无任课老师 |

体检只读、不自动修复；每条问题可按「学期 + 问题指纹」确认或忽略，处理记录存档可回退。

### 5. 导出（教务 23 列）

行序为「排课单 → 教学任务 → 星期 → 起始节次」，同一教学班的课程天然成组；
未排课的任务不输出；线上课备注写成 `#腾讯会议：链接`；「是否全日制」由授课形式推导；
多张排课单可合并为一个文件，文件名按「班型_学期」或「班级_排课单_学期」生成。

## 六、导入体系

| 通道 | 入口 | 说明 |
| --- | --- | --- |
| 模板导入 | 教学任务 → 导入与确认 | 教务导出格式，表头与取值自动映射 |
| 网格课表识别 | 教学任务 → 导入与确认 | 按班级区块拆解「一格多课」的课表，生成待补全任务 |
| 地点回写 | 排课与课表 → 上课地点导入 | 批量更新排课记录的地点字段 |
| 往年排课导入 | 排课单列表 / 排课与课表 | 两种来源格式自动识别（见下） |
| 教师标注导入 | 教师课表 → 标注管理 | 导入外部课程，导入前做教师时间冲突校验 |

往年排课 Excel 的两种来源：

| 来源 | 特征 | 解析方式 |
| --- | --- | --- |
| 教务导出的排课表 | 星期 / 节次 / 教室 / 特殊教室各占一列 | 按列解析（`schedule_import.py`） |
| 系统导出的往年课程 | 星期 / 节次 / 地点合并在「上课时间地点」一列 | 逐行文本解析（`schedule_import_v2.py`） |

```text
第01-02, 04-09周 星期日 第4-6节 海淀西校区, 思源东楼, SD201
第14周 星期六 第1-2节 专:实践课堂
第17-18周 星期四 第1-2节 专:腾讯会议：773-9391-2699
```

地点三种形态：`校区, 楼栋, 教室`（线下）、`专:实践课堂`（实践，不占教室）、
`专:腾讯会议：xxx`（线上，写入线上地址）。教学班按「学期 + 课程号 + 课序号」归并，
重复导入只跳过不重复写入。

## 七、常用接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/auth/login` | 登录获取 JWT |
| GET | `/api/schemas/{entity}` | 模块字段定义（表单/列表/校验共用） |
| GET | `/api/{模块}?page=1&page_size=20&keyword=&filters={}` | 通用分页列表 |
| GET / POST / PUT / DELETE | `/api/{模块}`、`/api/{模块}/{id}` | 通用增删改、批量删除 |
| GET | `/api/{模块}/options` | 关联字段下拉选项 |
| GET | `/api/{模块}/export` | 导出 Excel（导出全部匹配记录） |
| GET / POST | `/api/{模块}/import-template`、`/api/{模块}/import` | 下载模板、导入（`?dry_run=true` 仅校验） |
| GET / POST | `/api/import-batches`、`/grid-preview`、`/grid-import`、`/location-template`、`/location-import` | 导入批次、网格识别预览、地点导入 |
| POST | `/api/import-batches/{id}/commit`（及 `skip` / `discard` / `delete-rows`） | 确认入库、跳过、作废、整行删除 |
| GET / POST | `/api/scheduling/sheets`、`/{id}/copy`、`/bulk-delete`、`/{id}/tasks` | 排课单维护、整单复制、勾选任务 |
| GET / POST | `/api/scheduling/sheets/{id}/week-groups`、`/week-groups/{id}` | 周次组 |
| GET / POST / PUT / DELETE | `/api/scheduling/slots`、`/slots/batch`、`/slots/{id}` | 排课记录单条与批量保存、清空未锁定 |
| GET | `/api/scheduling/timetable`、`/timetables`、`/teacher-timetables` | 班级 / 教室 / 教师视角课表 |
| GET | `/api/scheduling/overview`、`/tasks`、`/classes`、`/calendar`、`/weeks` | 概览统计、任务进度、校历与周次 |
| GET / POST / DELETE | `/api/scheduling/conflicts`、`/conflicts/actions` | 学期体检、问题确认/忽略/回退 |
| GET / POST / PUT / DELETE | `/api/scheduling/teacher-marks`、`/presets`、`/teacher-mark-tags`、`/import-preview`、`/import-confirm` | 教师逐周标注与外部课程导入 |
| GET / POST | `/api/scheduling/export`、`/import`、`/imports` | 教务格式导出、往年排课导入与历史 |
| GET / POST | `/api/messages`、`/{id}/reply` | 留言板 |
| POST | `/api/teachers/{id}/reset-password` | 重置教师账号口令 |

通用 CRUD 适用于 `semesters`、`classrooms`、`teachers`、`courses`、`venues`、
`teaching-tasks`、`holidays`（对应 `backend/app/services/records.py` 的 `ENTITY_REGISTRY`）。
列表统一返回 `{ items, total }`，校验失败返回 400 / 409 并在 `detail` 给出中文原因。

## 八、验证

```powershell
# 接口冒烟（需后端已启动）
cd backend
.\.venv\Scripts\python scripts\smoke_test.py

# 前端生产构建
cd frontend
npm run build
```

冒烟覆盖：登录 → 各模块列表与字段定义 → 学期校历 → 排课单 → 排课概览与课表 → 手动排课与删除。

## 九、文档

| 文件 | 说明 |
| --- | --- |
| `docs/系统分析与设计报告.md` / `.docx` | 系统分析与设计报告（业务分析、DFD、数据字典、数据库/接口/界面设计、实施建议） |
| `docs/项目介绍与面试讲解.html` | 项目介绍与面试文案：针对的问题 / 核心功能 / 我的作用 / 口播稿与 12 条追问（浏览器打开，可直接打印） |
| `docs/build_report.py` | 报告的唯一内容源，运行后同时生成 md 与 docx |
| `docs/gen_figures.py` | 生成 10 张插图到 `docs/figures/`（DFD 另出 HD 版） |

```powershell
python docs/gen_figures.py     # 依赖 matplotlib
python docs/build_report.py    # 依赖 python-docx
```
