# Phase 3: 贪心自动排课引擎（第一阶段）实施计划

## 一、目标

排课单页面新增「自动排课」：教务老师手动排好部分课程（锚点）→ 勾选待排任务 → 配置约束 → 一键生成排课建议 → 确认后写入课表。排不完的任务给出明确原因清单。

## 二、代码调研结论（核心数据模型）

### 2.1 关键模型与工具（全部复用，不改结构）

| 组件 | 位置 | 说明 |
|------|------|------|
| `TeachingTask` | models/schedule.py:163-243 | `total_hours` 总课时、`weekly_hours` 每周课时、`sessions_per_week` 每周次数、`periods_per_session` 每次连排节数、`week_pattern` 周次位图、`room_type_required` 场地要求、`teacher_id/teacher2_id`、`student_count` |
| `ScheduleSlot` | models/schedule.py:326-383 | 落库结果，**已有 `source` 字段**（manual/auto/import，直接可用）、`locked`（清空时保留） |
| `ScheduleSheetTask` | models/schedule.py:246-263 | 排课单 ↔ 任务关联（勾选任务的数据源） |
| `weeks_from_pattern / pattern_from_range / time_overlap / weeks_overlap / week_set` | services/scheduling/weeks.py | 周次位图解析与"星期+节次+周次"三段重叠判断（单双周可错峰共存） |
| `period_credit / slot_hours` | services/scheduling/timeslots.py:105-115 | 课时口径：第1-6节每节2课时，第7节起1课时 |
| `detect_conflicts(db, candidate, semester, exclude_id)` | services/scheduling/conflicts.py:53-96 | 现成冲突检测：teacher（同教师时间重叠）/ venue（同教室时间重叠）两类；候选 dict 入参可直接复用 |
| `SlotBatchItem / SlotBatchIn` | api/scheduling/slots.py:35-94 | 批量保存入参；`PUT /slots/batch` 已有完整校验（重复排课/超课时/教师教室冲突/时间模板） |
| 时间模板 | Phase 1 产物 | `sheetInfo.time_profile.allowed_weekdays / allowed_slot_ranges` 限定可排时段 |

### 2.2 设计决策

1. **preview + apply 两步走**：`POST /scheduling/auto-schedule/preview` 只算不落库，前端确认后把建议构造成 `SlotBatchIn` 走现有 `PUT /slots/batch` 保存——冲突校验/课时校验/时间模板校验/前端刷新逻辑全部复用，零重复代码
2. **`SlotBatchItem` 加 `source` 字段**（默认 manual）：自动排课的建议落库时标记 `source='auto'`，便于后续识别/筛选/重排
3. **会话模型**：每个任务拆成 `sessions_per_week` 个会话 × `periods_per_session` 连排节，全部会话共享任务的周次（week_pattern/week_type/start_week/end_week）
4. **教室分配（第一版简化）**：可选开关 `auto_assign_venue`，开启时贪心分配"该时段空闲且容量≥学生数"的教室；关闭时 venue_id 留空由教务后续补填
5. **贪心排序（约束紧密度优先）**：学生数多 → 会话数多 → 同教师任务多的任务先排（资源紧张者先行）

## 三、改动清单

### 新建文件（2 个）

| 文件 | 内容 |
|------|------|
| `backend/app/services/scheduling/auto_schedule.py` | 引擎核心：占用收集 → 任务排序 → 会话枚举 → 代价评分 → 建议生成 + 失败清单 |
| `backend/app/api/scheduling/auto.py` | `POST /scheduling/auto-schedule/preview`（算不落库） |
| `frontend/src/components/AutoScheduleDialog.vue` | 弹窗：任务勾选 → 约束配置 → 预览结果（成功表 + 失败清单）→ 应用 |

### 修改文件（3 个，均为小改）

- `backend/app/api/scheduling/slots.py` — `SlotBatchItem` 加 `source: str = "manual"`；save_slot_batch 落库时透传
- `frontend/src/views/ScheduleView.vue` — 工具栏加「自动排课」按钮 + 引入弹窗 + 应用回调走现有保存链路
- `frontend/src/api/index.js` — 加 `schedAutoSchedulePreview` 封装

## 四、引擎算法设计

```text
输入: sheet_id, task_ids(空=全部), options{
  auto_assign_venue: bool,     # 自动分配教室
  avoid_periods: [7,8],        # 避开节次（软约束）
  max_teacher_daily: 2,        # 同教师每天最多会话数（软约束）
}

1. 收集占用 occupancy:
   - 该 sheet 内所有已保存 slots（锚点，含手动排的）
   - 同学期其他 sheet 中同教师/同教室的 slots（detect_conflicts 同款口径）
   - 时间模板 allowed_weekdays / allowed_slot_ranges（班级关联，Phase 1 产物）

2. 待排任务 = 勾选任务中"已排课时 < 总课时"的，按 (student_count desc, 会话数 desc, 同教师任务数 desc) 排序

3. 对每个任务:
   needs = sessions_per_week（若 weekly_hours×周数 > total_hours 则按 total_hours 收缩）
   for session in range(needs):
     candidates = 所有 (day, start_period) 组合:
       - day ∈ 模板 allowed_weekdays
       - [start_period, start+periods_per_session-1] ⊆ 某个 allowed_slot_range
       - 会话与任务已有会话不同天（硬约束）
       - detect_conflicts(会话) = 空且同任务无重复（硬约束）
       - 若 auto_assign_venue: 找空闲教室（无 venue 冲突，容量≥student_count 优先）
       代价 = 教师当天会话数×10 + 同班同天会话数×5
            + (day/period ∈ avoid_periods ? 8 : 0)
            + 教室容量过剩惩罚（可选）
     if candidates 非空: 选代价最低 → 加入 occupancy
     else: 该会话记入 failures（原因: 无可用时段/教师冲突/教室不足）

4. 返回 { suggestions: [{task_id, task_name, day_of_week, start_period, end_period,
          week_pattern, venue_id, score}], failures: [{task_id, task_name, placed, expected, reason}] }
```

## 五、实施步骤

1. **后端引擎** `auto_schedule.py`：occupancy 收集 → SlotGroup 贪心 → 建议与失败输出
2. **后端 API** `auto.py`：preview 路由 + 注册到 main.py（在 entities 之前）
3. **slots.py 加 source 透传**
4. **前端弹窗** `AutoScheduleDialog.vue`：三步式（勾任务 → 配约束 → 看结果）
5. **ScheduleView 接入**：工具栏按钮 + 应用回调构造 SlotBatchIn 走现有保存
6. **冒烟**：拿现有全日制排课单实测（手动留 2 个任务不排 → 自动排 → 校验无冲突 + 失败原因合理）
7. git commit + push

## 六、校验清单

| # | 场景 | 预期 |
|---|------|------|
| 1 | 排课单有 2 个未排任务，点自动排课 | 预览返回每个任务 sessions_per_week 条建议，无教师/教室/时间模板冲突 |
| 2 | 全日制班级自动排课 | 建议全部落在周一~周五、允许节次区间内（时间模板生效） |
| 3 | 同任务的两个会话 | 不同天（硬约束） |
| 4 | 已手动排好的课 | 不被移动（作为锚点占用） |
| 5 | 资源耗尽场景（把模板改成只允许1天） | 部分会话进 failures，原因明确 |
| 6 | 应用建议 | 走 PUT /slots/batch 落库，source='auto'，网格刷新可见 |
| 7 | 单双周任务 | 周次位图正确继承任务自身 week_type/week_pattern |

## 七、风险与处理

| 风险 | 处理 |
|------|------|
| 课时口径不一致（weekly_hours×周数 ≠ total_hours）导致触发"超课时"拦截 | 引擎按 total_hours 收缩会话数；应用走现有保存链路，若仍拦截会给出后端明确报错 |
| detect_conflicts 逐条调用性能（任务×会话×slot 枚举） | 会话枚举前先批量预载占用到内存集合，候选筛选用集合运算，detect_conflicts 仅做最终兜底 |
| 教室分配复杂度 | 第一版可选开关，默认关闭；开启时只做"空闲+容量"贪心，不做楼宇偏好 |
| 前端弹窗复杂度高 | 拆三步（el-steps），预览表格分成功/失败两个 tab |

## 八、范围外（后续迭代）

- 全局最优（回溯/模拟退火）——第一版贪心已满足"辅助排课"定位
- 教师个体偏好配置界面（现用全局 avoid_periods 代替）
- 跨排课单的整体优化
