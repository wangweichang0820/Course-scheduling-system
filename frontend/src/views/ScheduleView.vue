<template>
  <div v-loading="refreshing">
    <div class="sheet-context">
      <div><strong>{{ sheetInfo.name || `排课单 ${sheetId}` }}</strong><span class="text-soft">合班课程在其他标签页保存后，本页自动同步</span></div>
      <el-button size="small" :icon="'Refresh'" :disabled="savingGrid || refreshing || dialogOpen" @click="reloadLatest">刷新数据</el-button>
    </div>
    <el-alert v-if="stale || loadError" class="sync-warning" type="warning" :closable="false" show-icon
      :title="loadError || '本排课单已更新'">
      <p>{{ hasDraft ? '未保存草稿已保留。请先刷新最新数据，再重新调整，避免覆盖其他排课单的合班同步结果。' : '请刷新后继续操作，避免使用过期排课数据。' }}</p>
      <el-button size="small" type="warning" :disabled="refreshing || savingGrid || dialogOpen" @click="reloadLatest">{{ hasDraft ? '丢弃草稿并刷新' : '重新加载' }}</el-button>
    </el-alert>
    <div :inert="stale || !!loadError || refreshing || !initialized">
    <!-- 上区：左侧排课周次组 / 右侧已选教学任务（集中班无周次组，直接平铺指定周次）；
         集中班页面该区固定在顶部，不随下方周次课表滚动 -->
    <div ref="topLayoutRef" class="top-layout" :class="{ 'top-sticky': isConcentrated }">
      <!-- 左：排课周次组（全日制 / 非全日制周末班） -->
      <div v-if="!isConcentrated" class="panel side-panel">
        <div class="toolbar wg-toolbar">
          <span class="section-title">排课周次组</span>
          <el-tag size="small" type="info">{{ weekGroups.length }} 个</el-tag>
        </div>
        <!-- 操作行：全选 / 管理 等宽并排，独立成行避免窄侧栏标题行换行 -->
        <div class="wg-actions">
          <el-button size="small" :icon="'Check'"
            :disabled="!weekGroups.length" @click="toggleAllWeekGroups">
            {{ allGroupsSelected ? '取消全选' : '全选' }}
          </el-button>
          <el-button size="small" :icon="'Setting'" @click="weekGroupDialogVisible = true">
            管理周次组
          </el-button>
        </div>
        <div v-if="weekGroups.length" class="week-group-list">
          <div
            v-for="g in weekGroups" :key="g.id"
            class="week-group-item"
            :class="{ active: activeGroupIds.includes(g.id) }"
            @click="toggleWeekGroup(g)">
            {{ g.name }}
          </div>
        </div>
        <div v-else class="side-hint">
          尚未设置周次组。点击上方「管理周次组」按学期周次预设若干组（如第 1-8 周 / 第 9-16 周）。
        </div>
        <div v-if="activeGroups.length" class="active-hint">
          已选 {{ activeGroups.length }} 个周次组（{{ activeGroups.map((g) => g.name).join('、') }}）：
          点击右侧任务的「按组排课」套用这些周次
        </div>
      </div>

      <!-- 右：已选教学任务 -->
      <div class="panel main-panel">
        <div class="toolbar">
          <span class="section-title">已选教学任务</span>
          <el-tag v-if="sheetInfo.class_form" size="small" type="warning">{{ sheetInfo.class_form }}</el-tag>
          <el-tag v-if="sheetInfo.semester" size="small" type="success">{{ sheetInfo.semester }}</el-tag>
          <el-tag v-else-if="sheetInfo.id" size="small" type="info">未设置学期</el-tag>
          <el-tag size="small" type="info">{{ selectedTasks.length }} 个</el-tag>
          <div class="grow" />
          <el-button type="primary" :icon="'Plus'" @click="openTaskPicker">选择教学任务</el-button>
          <el-button v-if="isSheetMode" type="warning" :icon="'MagicStick'"
            :disabled="!selectedTasks.length" @click="autoVisible = true">自动排课</el-button>
          <el-button v-if="isWeekend" type="success" :icon="'Grid'"
            :disabled="!checkedTasks.length || !activeGroups.length" @click="openBatchGrid">
            批量排课{{ checkedTasks.length ? `（${checkedTasks.length}）` : '' }}
          </el-button>
          <el-button v-if="isSheetMode" :icon="'Calendar'" @click="allWeekVisible = true">查看全部周课表</el-button>
          <el-button v-if="isSheetMode" :icon="'Download'" @click="exportVisible = true">导出排课</el-button>
          <el-button v-if="isSheetMode" type="danger" plain :icon="'Delete'"
            :disabled="!slotItems.length" @click="clearSheetSlots">清空排课记录</el-button>
          <el-button v-if="selectedTasks.length" link type="danger" @click="clearSelected">全部清除</el-button>
        </div>
        <div v-if="sheetInfo.id && !sheetInfo.semester" class="side-hint">
          该排课单未设置学期，将列出所有学期的任务；建议在总览页「编辑」补上
        </div>

        <!-- 表头 40px + 5 行 × 约 40px，超出表格内部滚动，给下方课表留空间 -->
        <el-table ref="tasksTableRef" :data="selectedTasks" border stripe
          empty-text="请点击右上角「选择教学任务」开始"
          max-height="241" highlight-current-row row-key="id" :current-row-key="detailTask?.id"
          :row-class-name="isConcentrated ? 'clickable-row' : ''"
          @row-click="onRowClick" @selection-change="checkedTasks = $event">
          <el-table-column v-if="isWeekend" type="selection" width="42" :selectable="() => true" />
          <el-table-column label="课程" min-width="200" show-overflow-tooltip>
            <template #default="{ row }">{{ courseLabel(row) }}</template>
          </el-table-column>
          <el-table-column label="合班" width="70" align="center">
            <template #default="{ row }">
              <el-tooltip
                v-if="(row.open_classes?.length || 0) >= 2"
                :content="'合班课程，开课班级：' + (row.open_class_names || []).join('、')"
                placement="top"
              >
                <el-tag size="small" type="warning" effect="plain">合班</el-tag>
              </el-tooltip>
              <span v-else class="text-soft" style="font-size: 12px">—</span>
            </template>
          </el-table-column>
          <el-table-column prop="teacher_names" label="任课老师" min-width="110" show-overflow-tooltip>
            <template #default="{ row }">{{ row.teacher_names || row.teacher_name || '—' }}</template>
          </el-table-column>
          <el-table-column prop="total_hours" label="总课时数" width="90" align="center">
            <template #default="{ row }">{{ row.total_hours || 0 }}</template>
          </el-table-column>
          <el-table-column prop="scheduled_periods" label="已排课时数" width="100" align="center">
            <template #default="{ row }">{{ row.scheduled_periods || 0 }}</template>
          </el-table-column>
          <el-table-column v-if="!isWeekend" label="已排周次" width="160" show-overflow-tooltip>
            <template #default="{ row }">
              <span v-if="taskWeeksText(row.id)">{{ taskWeeksText(row.id) }}</span>
              <span v-else class="text-soft" style="font-size: 12px">未排</span>
            </template>
          </el-table-column>
          <template v-if="isWeekend">
            <el-table-column label="周六已排周次" min-width="150" show-overflow-tooltip>
              <template #default="{ row }">
                <span v-if="taskWeeksText(row.id, 6)">{{ taskWeeksText(row.id, 6) }}</span>
                <span v-else class="text-soft" style="font-size: 12px">未排</span>
              </template>
            </el-table-column>
            <el-table-column label="周日已排周次" min-width="150" show-overflow-tooltip>
              <template #default="{ row }">
                <span v-if="taskWeeksText(row.id, 7)">{{ taskWeeksText(row.id, 7) }}</span>
                <span v-else class="text-soft" style="font-size: 12px">未排</span>
              </template>
            </el-table-column>
          </template>
          <el-table-column v-if="!isConcentrated" label="按周次组排课" width="170">
            <template #default="{ row }">
              <el-button v-if="activeGroups.length" link type="primary"
                @click="openWeekGridWithGroup(row, previewGroup)">
                {{ activeGroups.length === 1 ? `按「${activeGroups[0].name}」排课` : `按 ${activeGroups.length} 个组排课` }}
              </el-button>
              <span v-else class="text-soft" style="font-size: 12px">先选左侧周次组</span>
            </template>
          </el-table-column>
          <el-table-column v-else label="排课模式" width="140">
            <template #default="{ row }">
              <el-button v-if="gridTask && gridTask.id === row.id" link type="warning"
                @click.stop="gridTask = null">退出排课模式</el-button>
              <el-button v-else link type="primary" @click.stop="enterTaskMode(row)">进入排课模式</el-button>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="70" fixed="right">
            <template #default="{ row }">
              <el-button link type="danger" @click="removeTask(row)">移除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <!-- 课程排课明细：点击上方任务行，在下方展开该课程的全部排课记录 -->
    <div v-if="detailTask" class="panel" style="margin-top: 14px">
      <div class="toolbar">
        <span class="section-title">排课明细</span>
        <el-tag size="small" type="info">{{ courseLabel(detailTask) }}</el-tag>
        <el-tooltip
          v-if="(detailTask.open_classes?.length || 0) >= 2"
          :content="'合班课程，开课班级：' + (detailTask.open_class_names || []).join('、')"
          placement="top"
        >
          <el-tag size="small" type="warning" effect="plain">合班</el-tag>
        </el-tooltip>
        <el-tag size="small" type="success">{{ detailSlots.length }} 条</el-tag>
        <el-tag size="small" :type="detailOverHours ? 'warning' : 'info'">
          已排 {{ detailHours }} / {{ detailTask.total_hours || 0 }} 课时
        </el-tag>
        <div class="grow" />
        <el-button link :icon="'Close'" @click="detailTask = null">关闭</el-button>
      </div>
      <el-table :data="detailSlots" border size="small" empty-text="这门课还没有排课">
        <el-table-column label="星期" width="80" align="center">
          <template #default="{ row }">{{ row.day_label || '—' }}</template>
        </el-table-column>
        <el-table-column label="节次" width="190">
          <template #default="{ row }">{{ periodLabel(row) }}</template>
        </el-table-column>
        <el-table-column label="周次" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">{{ row.weeks_text || '—' }}</template>
        </el-table-column>
        <el-table-column label="上课地点" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="hasLocation(row)">{{ locationText(row) }}</span>
            <el-link v-else type="warning" :underline="false" @click="onLocationEdit(row)">暂未设置</el-link>
          </template>
        </el-table-column>
        <el-table-column label="课时" width="80" align="center">
          <template #default="{ row }">{{ slotHours(row) }}</template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 下区（集中班）：按排课单指定的排课周次平铺展示每周课表；
         点击任务行进入排课模式后，点格子放课、点卡片删课 -->
    <div v-if="isConcentrated" class="panel" style="margin-top: 14px">
      <ConcentratedGrids ref="concentratedEditor"
        :weeks="specifiedWeeks" :slots="slotItems" :timeslots="editTimeslots" :days="editDays"
        :day-offset="dayOffset" :sticky-top="stickyTop"
        :current-task="gridTask" :loading="gridLoading" :saving="savingGrid"
        @save="saveConcentratedGrid" @exit-task="gridTask = null"
        @location-edit="onLocationEdit" />
    </div>

    <!-- 下区（全日制 / 周末班）：周课表（排课表）：点左侧周次组直接预览该组课表，点任务行「按组排课」进入编辑 -->
    <div v-else-if="gridTask || gridTasks.length || previewGroup" class="panel" style="margin-top: 14px">
      <WeekGridEditor ref="weekEditor"
        :slots="gridSlots" :timeslots="editTimeslots" :days="editDays" :day-offset="dayOffset"
        :current-task="gridTask" :tasks="gridTasks" :highlight-task-id="gridTask?.id"
        :week-pattern="gridPattern" :scope-label="gridScopeLabel" :semester-weeks="semesterWeeks"
        :loading="gridLoading" :saving="savingGrid"
        @save="saveWeekGrid" @close="closeWeekGrid"
        @location-edit="onLocationEdit" />
    </div>

    </div>
    <TaskSelectDialog v-model="taskPickerVisible" :tasks="tasks" :selected-ids="selectedTaskIds"
      @confirm="onTasksConfirmed" />

    <WeekTablesDialog v-model="allWeekVisible" :sheet-id="sheetId" :class-id="sheetInfo.class_id"
      :class-form="sheetInfo.class_form" :time-profile="sheetInfo.time_profile"
      :sheet-name="sheetInfo.name" :reload-key="allWeekReloadKey" />

    <!-- 自动排课：预览 + 应用 -->
    <AutoScheduleDialog v-model="autoVisible" :sheet-id="sheetId" :tasks="selectedTasks"
      @apply="applyAutoSchedule" />
    <ScheduleExportDialog v-model="exportVisible" :sheet-id="sheetId" :sheet-name="sheetInfo.name"
      :class-form="sheetInfo.class_form" :default-semester="sheetInfo.semester" :semester-options="[]" />
    <SlotLocationDialog v-model="locVisible" :slot="locSlot" :disabled="stale || !!loadError" @saved="onLocSaved" />
    <WeekGroupDialog v-if="!isConcentrated" v-model="weekGroupDialogVisible" :sheet-id="sheetId" :semester-weeks="semesterWeeks" @saved="loadWeekGroups" />
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { api } from '@/api'
import { notifySheetsChanged, onSheetsChanged } from '@/utils/sheetSync'
import TaskSelectDialog from '@/components/TaskSelectDialog.vue'
import AutoScheduleDialog from '@/components/AutoScheduleDialog.vue'
import WeekGridEditor from '@/components/WeekGridEditor.vue'
import ConcentratedGrids from '@/components/ConcentratedGrids.vue'
import WeekTablesDialog from '@/components/WeekTablesDialog.vue'
import SlotLocationDialog from '@/components/SlotLocationDialog.vue'
import ScheduleExportDialog from '@/components/ScheduleExportDialog.vue'
import WeekGroupDialog from '@/components/WeekGroupDialog.vue'
import { mergePatterns, patternToWeeks, patternsOverlap, sortByWeekRange, weeksToText } from '@/utils/weeks'
import {
  buildDisplayTimeslots, filterVisibleDays, hasLocation, locationText, periodHours,
  CONCENTRATED_FORM, WEEKEND_FORM
} from '@/utils/schedule'

const APP_TITLE = 'Course scheduling system'
const route = useRoute()
const auth = useAuthStore()
const isAdmin = computed(() => auth.isAdmin)

/** 排课单编辑模式：/schedule/sheet/:sheetId，所有操作只作用于该排课单 */
const sheetId = computed(() => Number(route.params.sheetId) || null)
const isSheetMode = computed(() => isAdmin.value && !!sheetId.value)
/** 自动排课弹窗 */
const autoVisible = ref(false)
const sheetInfo = ref({})
/** 导出排课弹窗（单张排课单） */
const exportVisible = ref(false)

/** 非全日制集中班：排课单创建时已指定排课周次，排课页去掉周次组、平铺展示所有指定周次 */
const isConcentrated = computed(() => sheetInfo.value.class_form === CONCENTRATED_FORM)
/** 非全日制周末班：支持多任务勾选后在同一张周课表内批量排课 */
const isWeekend = computed(() => sheetInfo.value.class_form === WEEKEND_FORM)
/** 排课单指定的排课周次列表（位图展开） */
const specifiedWeeks = computed(() => patternToWeeks(sheetInfo.value.week_pattern))

/** 集中班：测量吸顶任务区的高度，供下方「排课周次」工具条在其下沿继续吸顶 */
const topLayoutRef = ref(null)
const stickyTop = ref(0)
let topResizeObserver = null
watch(isConcentrated, async (v) => {
  topResizeObserver?.disconnect()
  topResizeObserver = null
  if (!v) {
    stickyTop.value = 0
    return
  }
  await nextTick()
  if (!topLayoutRef.value) return
  topResizeObserver = new ResizeObserver((entries) => {
    for (const e of entries) stickyTop.value = Math.ceil(e.contentRect.height)
  })
  topResizeObserver.observe(topLayoutRef.value)
})
onBeforeUnmount(() => topResizeObserver?.disconnect())

/** 该排课单已选中的教学任务（后端持久化，刷新后仍在） */
const selectedTasks = ref([])
/** 可供勾选的教学任务：按排课单绑定的学期 + 班级授课形式过滤，无任务时放宽到本班全部 */
const tasks = ref([])
const timeslots = ref([])
const days = ref([])

/** 排课网格节次：优先用时间模板的 allowed_slot_ranges，非全日制按连排块合并 */
const editTimeslots = computed(() => buildDisplayTimeslots(timeslots.value, sheetInfo.value.class_form, sheetInfo.value.time_profile))
/** 排课网格星期列：优先用时间模板的 allowed_weekdays，否则按班型过滤 */
const editDays = computed(() => filterVisibleDays(days.value, sheetInfo.value.class_form, sheetInfo.value.time_profile))
const dayOffset = computed(() => {
  const first = editDays.value[0]
  const idx = first ? days.value.indexOf(first) : -1
  return idx > 0 ? idx : 0
})

/** 勾选中的教学任务 id（按勾选顺序） */
const selectedTaskIds = ref([])
const taskPickerVisible = ref(false)
const allWeekVisible = ref(false)

/** 该排课单的全部排课记录：聚合「已排周次」列 */
const slotItems = ref([])
/** 预览的周次组：点左侧周次组（可多选）在下方直接展示所选组并集周次的课表 */
const previewGroup = computed(() => {
  const gs = activeGroups.value
  if (!gs.length) return null
  if (gs.length === 1) return gs[0]
  return {
    id: 'multi',
    name: gs.map((g) => g.name).join('、'),
    week_pattern: mergePatterns(gs.map((g) => g.week_pattern))
  }
})

/** 周课表编辑：点某行「周次」加载该周次区间，该行任务为当前放置任务 */
const gridTask = ref(null)
/** 周末班批量排课：勾选的多个任务在同一张周课表内切换放置 */
const gridTasks = ref([])
/** 已选教学任务表勾选中的行（周末班批量排课用） */
const checkedTasks = ref([])
const tasksTableRef = ref(null)
const gridSlots = ref([])
const gridLoading = ref(false)
const savingGrid = ref(false)

/** 排课明细：点任务行在下方展开该课程的排课记录表 */
const detailTask = ref(null)

/** 上课地点编辑弹窗 */
const locVisible = ref(false)
const locSlot = ref(null)
/** 全部周课表弹窗的数据重载标记（编辑地点后刷新） */
const allWeekReloadKey = ref(0)

/** 排课周次组：排课单级别预设周次，排课时套用 */
const weekGroups = ref([])
/** 已勾选的周次组 id（支持多选，点组切换选中） */
const activeGroupIds = ref([])
const activeGroups = computed(() => weekGroups.value.filter((g) => activeGroupIds.value.includes(g.id)))
/** 全选按钮文案切换：所有组都在勾选里时显示「取消全选」 */
const allGroupsSelected = computed(() =>
  weekGroups.value.length > 0 && weekGroups.value.every((g) => activeGroupIds.value.includes(g.id))
)
const weekGroupDialogVisible = ref(false)
/** 学期总周数（周次组勾选用，从学期列表取到，回退 24） */
const semesterWeeks = ref(24)

/** 点击任务行：下方展开该课程的排课明细；集中班同时切换排课模式 */
function onRowClick(row, column, event) {
  // 点行内控件（勾选框、移除、按组排课等）不触发展开与模式切换
  if (event && event.target && event.target.closest('button, a, .el-link, .el-checkbox')) return
  detailTask.value = detailTask.value && detailTask.value.id === row.id ? null : row
  if (!isConcentrated.value) return
  if (gridTask.value && gridTask.value.id === row.id) gridTask.value = null
  else gridTask.value = row
}
function enterTaskMode(row) {
  gridTask.value = row
}

/** 集中班保存：一次性提交删除 + 新增，保存后刷新各处数据并退出排课模式（回到浏览态） */
async function saveConcentratedGrid(payload) {
  savingGrid.value = true
  try {
    const result = await submitBatch(payload)
    if (result === null) return
    ElMessage.success(saveSuccessMessage(result))
    notifySheetsChanged([sheetId.value])
    await Promise.all([loadTasks(), loadSelectedTasks(), loadSlots()])
    // 保存即退出排课模式：清空当前放置任务，网格回到只读浏览态
    gridTask.value = null
    syncDetailTask()
    allWeekReloadKey.value++
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    savingGrid.value = false
  }
}

function courseLabel(t) {
  const code = `${t.course_code || ''}${t.section_no ? '-' + t.section_no : ''}`
  return `${code} ${t.course_name || ''}`.trim()
}

/** 拉取该排课单的全部排课记录（供「已排周次」列与明细弹窗） */
async function loadSlots() {
  const token = readToken()
  try {
    const res = await api.schedTimetable('', 'class', sheetInfo.value.class_id, sheetId.value)
    if (isCurrentRead(token)) slotItems.value = res.items || []
  } catch (e) {
    if (isCurrentRead(token)) loadError.value = `读取排课记录失败：${e.message}`
  }
}

/** 某教学任务已排周次的并集文本（多段周次组取并集）；传 day 时只统计该星期（周六=6、周日=7） */
function taskWeeksText(taskId, day = null) {
  const set = new Set()
  for (const s of slotItems.value) {
    if (s.task_id !== taskId) continue
    if (day != null && Number(s.day_of_week) !== day) continue
    const weeks = patternToWeeks(s.week_pattern)
    if (weeks.length) {
      for (const w of weeks) set.add(w)
    } else {
      // 兼容旧数据：无周次位图时按起始周/结束周展开（与后端 week_set 口径一致）
      const sw = Number(s.start_week) || 1
      const ew = Number(s.end_week) || sw
      for (let w = sw; w <= ew; w++) set.add(w)
    }
  }
  return weeksToText([...set])
}

/** 明细行：该任务在本排课单内的全部排课，按星期、节次、起始周排序 */
const detailSlots = computed(() => {
  const t = detailTask.value
  if (!t) return []
  return slotItems.value
    .filter((s) => Number(s.task_id) === Number(t.id))
    .slice()
    .sort((a, b) =>
      Number(a.day_of_week) - Number(b.day_of_week) ||
      Number(a.start_period) - Number(b.start_period) ||
      firstWeek(a) - firstWeek(b)
    )
})

function firstWeek(s) {
  const weeks = patternToWeeks(s.week_pattern)
  return weeks.length ? weeks[0] : Number(s.start_week) || 0
}

/** 明细合计课时：单条 = 各节次课时之和 × 周数（与后端总学时校验口径一致） */
const detailHours = computed(() =>
  detailSlots.value.reduce((sum, s) => sum + slotHours(s), 0)
)
const detailOverHours = computed(() => {
  const total = Number(detailTask.value?.total_hours) || 0
  return total > 0 && detailHours.value > total
})

function slotHours(s) {
  const start = Number(s.start_period) || 0
  const end = Number(s.end_period || s.start_period) || start
  let credit = 0
  for (let p = start; p <= end; p++) credit += periodHours(p)
  const weekCount = patternToWeeks(s.week_pattern).length || Math.max(
    1,
    (Number(s.end_week) || Number(s.start_week) || 1) - (Number(s.start_week) || 1) + 1
  )
  return credit * weekCount
}

/** 明细节次文本：第6-7节 19:00-21:50 */
function periodLabel(s) {
  const start = Number(s.start_period)
  const end = Number(s.end_period || s.start_period)
  const label = start === end ? `第${start}节` : `第${start}-${end}节`
  const a = timeslots.value.find((p) => Number(p.period) === start)
  const b = timeslots.value.find((p) => Number(p.period) === end)
  return a && b ? `${label} ${a.start}-${b.end}` : label
}

/** 任务数据刷新后让明细指向新对象（已排课时等字段随之更新） */
function syncDetailTask() {
  if (!detailTask.value) return
  detailTask.value = selectedTasks.value.find((t) => t.id === detailTask.value.id) || null
}

/** 已选教学任务按课程名称排序（同名再按课程号、课序号） */
function sortByCourseName(items) {
  return [...items].sort((a, b) => {
    const na = String(a.course_name || '')
    const nb = String(b.course_name || '')
    if (na !== nb) {
      if (!na) return 1
      if (!nb) return -1
      return na.localeCompare(nb, 'zh-CN', { numeric: true })
    }
    const ca = String(a.course_code || '')
    const cb = String(b.course_code || '')
    if (ca !== cb) return ca.localeCompare(cb, 'zh-CN', { numeric: true })
    return String(a.section_no || '').localeCompare(String(b.section_no || ''), 'zh-CN', { numeric: true })
  })
}

/** 载入该排课单已选中的教学任务（打开页面时回显） */
async function loadSelectedTasks() {
  const token = readToken()
  const res = await api.schedSheetTasks(sheetId.value)
  if (!isCurrentRead(token)) return
  selectedTasks.value = sortByCourseName(res.items || [])
  selectedTaskIds.value = selectedTasks.value.map((t) => t.id)
}

/** 教学任务按「排课单绑定的学期 + 班级授课形式」过滤：只能选该学期、该班型的任务 */
async function loadTasks() {
  const token = readToken()
  const res = await api.schedTasks(
    sheetInfo.value.semester || '', '', isSheetMode.value ? sheetInfo.value.class_id : null
  )
  if (!isCurrentRead(token)) return
  tasks.value = res.items
  // 排课单绑定的学期下没有可排任务时，后端已放宽到本班级全部任务；提示用户核对学期设置
  if (res.semester_fallback) {
    ElMessage.warning(
      `当前排课单学期「${sheetInfo.value.semester}」下没有教学任务，已列出本班级全部任务；请核对排课单绑定的学期是否正确`
    )
  }
}

/** 排课周次组：列出当前排课单的全部组 */
async function loadWeekGroups() {
  if (!sheetId.value) return
  const token = readToken()
  try {
    const res = await api.schedWeekGroups(sheetId.value)
    if (!isCurrentRead(token)) return
    weekGroups.value = sortByWeekRange(res.items || [])
    // 已被删除的组从勾选中剔除
    activeGroupIds.value = activeGroupIds.value.filter((id) => weekGroups.value.some((g) => g.id === id))
  } catch (e) {
    ElMessage.error(e.message)
  }
}

/** 点周次组：切换勾选（可多选），下方直接展示所选组并集周次的课表；全部取消则收起 */
async function toggleWeekGroup(g) {
  const ids = activeGroupIds.value
  activeGroupIds.value = ids.includes(g.id) ? ids.filter((i) => i !== g.id) : [...ids, g.id]
  await applyGroupSelection()
}

/** 全选 / 取消全选周次组：一键套用全部预设周次，再点一次清空选择 */
async function toggleAllWeekGroups() {
  const all = weekGroups.value.map((g) => g.id)
  activeGroupIds.value = allGroupsSelected.value ? [] : all
  await applyGroupSelection()
}

/** 勾选变化后的统一收尾：空选清空下方网格，否则重拉所选组的排课 */
async function applyGroupSelection() {
  if (!activeGroupIds.value.length) {
    gridTask.value = null
    gridTasks.value = []
    gridSlots.value = []
    return
  }
  gridTask.value = null
  gridTasks.value = []
  await loadGridSlots()
}

/**
 * 打开「选择教学任务」弹窗：每次打开都重新拉取，避免导入或删除任务后
 * 仍看到本次进入页面时缓存的旧列表
 */
async function openTaskPicker() {
  await loadTasks()
  taskPickerVisible.value = true
}

/** 整份保存已选教学任务（选择 / 移除 / 清空都走这里） */
async function persistTasks(ids) {
  if (!ensureCurrent()) return
  try {
    const res = await api.schedSaveSheetTasks(sheetId.value, ids)
    selectedTasks.value = sortByCourseName(res.items || [])
    selectedTaskIds.value = selectedTasks.value.map((t) => t.id)
    syncDetailTask()
    await loadTasks()
    // 移除任务时后端会连带删除其排课记录：同步刷新排课聚合与周课表，
    // 否则课表仍显示已删课程，需手动刷新页面才消失
    await loadSlots()
    if (gridPattern.value) {
      await loadGridSlots()
    } else {
      gridSlots.value = []
    }
    allWeekReloadKey.value++
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function onTasksConfirmed(rows) {
  // 再次选择是追加：保留已选任务，只补充弹窗中新勾选的任务
  const before = new Set(selectedTaskIds.value)
  const ids = [...before, ...rows.map((r) => r.id).filter((id) => !before.has(id))]
  await persistTasks(ids)
  const added = ids.length - before.size
  ElMessage.success(added ? `已新增 ${added} 个，共 ${ids.length} 个教学任务` : `已保存 ${ids.length} 个教学任务`)
}

async function removeTask(row) {
  const scheduled = slotItems.value.some((s) => s.task_id === row.id)
  if (scheduled) {
    try {
      await ElMessageBox.confirm(
        '该任务在本排课单已有排课记录，移除后会一并删除，是否继续？',
        '移除教学任务',
        { type: 'warning', confirmButtonText: '继续移除', cancelButtonText: '取消' }
      )
    } catch {
      return
    }
  }
  if (gridTask.value && gridTask.value.id === row.id) gridTask.value = null
  gridTasks.value = gridTasks.value.filter((t) => t.id !== row.id)
  if (detailTask.value && detailTask.value.id === row.id) detailTask.value = null
  await persistTasks(selectedTaskIds.value.filter((id) => id !== row.id))
}

/** 清空本排课单的排课记录：含已锁定记录一并删除，保留已选教学任务与周次设置 */
async function clearSheetSlots() {
  if (!ensureCurrent() || !slotItems.value.length) return
  try {
    await ElMessageBox.confirm(
      `确定清空「${sheetInfo.value.name || '本排课单'}」的排课记录吗？\n` +
      `共 ${slotItems.value.length} 条（含已锁定的记录），清空后不可恢复。\n` +
      '已选教学任务与周次组会保留；如需连任务一起清空请用「全部清除」。',
      '清空排课记录',
      { type: 'warning', confirmButtonText: '确认清空', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  try {
    const res = await api.schedClearSlots('', null, sheetId.value, false)
    ElMessage.success(`已清空 ${res.deleted || 0} 条排课记录`)
    notifySheetsChanged([sheetId.value])
    gridTask.value = null
    gridTasks.value = []
    checkedTasks.value = []
    tasksTableRef.value?.clearSelection()
    detailTask.value = null
    activeGroupIds.value = []
    gridSlots.value = []
    await Promise.all([loadTasks(), loadSelectedTasks(), loadSlots()])
    allWeekReloadKey.value++
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function clearSelected() {
  if (slotItems.value.length) {
    try {
      await ElMessageBox.confirm(
        '全部清除会同时删除本排课单的所有排课记录，是否继续？',
        '清除已选任务',
        { type: 'warning', confirmButtonText: '全部清除', cancelButtonText: '取消' }
      )
    } catch {
      return
    }
  }
  closeWeekGrid()
  gridTask.value = null
  gridTasks.value = []
  tasksTableRef.value?.clearSelection()
  checkedTasks.value = []
  detailTask.value = null
  await persistTasks([])
}

/** 点「按组排课」：把该组的周次作为排课上下文，在下方打开周课表网格 */
async function openWeekGridWithGroup(task, group) {
  gridTasks.value = []
  gridTask.value = {
    ...task,
    week_pattern: group.week_pattern,
    weeks_text: group.name
  }
  await loadGridSlots()
}

/** 周末班「批量排课」：把勾选的多个任务载入同一张周课表，表内切换放置任务，一次保存 */
async function openBatchGrid() {
  if (!checkedTasks.value.length) {
    ElMessage.warning('请先勾选要排课的教学任务')
    return
  }
  const group = previewGroup.value
  if (!group) {
    ElMessage.warning('请先在左侧选择排课周次组')
    return
  }
  gridTask.value = null
  gridTasks.value = checkedTasks.value.map((t) => ({
    ...t,
    week_pattern: group.week_pattern,
    weeks_text: group.name
  }))
  await loadGridSlots()
}

/** 当前周课表网格的排课周次位图：批量 > 单任务 > 预览组 */
const gridPattern = computed(() => {
  if (gridTasks.value.length) return gridTasks.value[0].week_pattern
  if (gridTask.value) return gridTask.value.week_pattern
  return previewGroup.value?.week_pattern || ''
})

/** 网格标题栏的周次范围文本 */
const gridScopeLabel = computed(() => {
  if (gridTasks.value.length) return gridTasks.value[0].weeks_text
  if (gridTask.value) return gridTask.value.weeks_text
  return previewGroup.value?.name || ''
})

/** 拉取当前上下文（批量任务 / 编辑任务 / 预览周次组）对应的周课表 */
async function loadGridSlots() {
  const pattern = gridPattern.value
  if (!pattern) return
  const token = readToken()
  const request = ++gridRequestSequence
  gridLoading.value = true
  try {
    // 节次配置与课表数据并行拉取，少一跳串行
    const [ts, res] = await Promise.all([
      api.schedTimeslots(),
      api.schedTimetable('', 'class', sheetInfo.value.class_id, sheetId.value)
    ])
    if (!isCurrentRead(token) || request !== gridRequestSequence || pattern !== gridPattern.value) return
    timeslots.value = ts.timeslots || []
    days.value = ts.days || []
    gridSlots.value = (res.items || []).filter((s) => patternsOverlap(s.week_pattern, pattern))
  } catch (e) {
    if (isCurrentRead(token) && request === gridRequestSequence) loadError.value = `读取周课表失败：${e.message}`
  } finally {
    if (request === gridRequestSequence) gridLoading.value = false
  }
}

/** 点击「暂未设置上课地点」：打开地点编辑弹窗 */
function onLocationEdit(slot) {
  locSlot.value = slot
  locVisible.value = true
}

function onLocSaved() {
  notifySheetsChanged([sheetId.value])
  if (hasDraft.value) revision.value++
  else {
    loadGridSlots()
    loadSlots()
    allWeekReloadKey.value++
  }
}

function closeWeekGrid() {
  if (gridTask.value || gridTasks.value.length) {
    // 编辑模式（单任务 / 周末班批量）关闭：回到该周次组的预览课表
    gridTask.value = null
    gridTasks.value = []
    loadGridSlots()
  } else {
    // 预览模式关闭：整块收起并取消周次组勾选
    activeGroupIds.value = []
    gridSlots.value = []
  }
}

function submitWeekGrid(payload, allowOverHours = false) {
  if (!ensureCurrent()) throw new Error('排课单已更新，请刷新后重新调整')
  return api.schedSaveSlotBatch({
    sheet_id: sheetId.value,
    class_id: sheetInfo.value.class_id,
    allow_over_hours: allowOverHours,
    ...payload
  })
}

/** 超总学时：后端拦截后由前端二次确认，确认则带 allow_over_hours 重试
 *  返回 { status:'ok'|'over', merged_sync } / null（用户取消） */
async function submitBatch(payload) {
  try {
    const res = await submitWeekGrid(payload)
    return { status: 'ok', merged_sync: res.merged_sync }
  } catch (e) {
    if (!/超出总课时|已排满/.test(String(e.message || ''))) throw e
    try {
      await ElMessageBox.confirm(
        `${e.message}。仍要保存吗？`,
        '超出计划总学时',
        { type: 'warning', confirmButtonText: '仍要保存', cancelButtonText: '取消' }
      )
    } catch {
      return null
    }
    const res = await submitWeekGrid(payload, true)
    return { status: 'over', merged_sync: res.merged_sync }
  }
}

/** 保存成功提示：超学时 / 合班同步班级数一并带出 */
function saveSuccessMessage(result) {
  let msg = result.status === 'over' ? '已保存，该课程超出计划总学时' : '保存成功'
  const n = result.merged_sync?.classes || 0
  if (n > 0) msg += `，合班已同步 ${n} 个班级`
  return msg
}

/** 自动排课应用：把建议走现有保存链路落库（source=auto）。
 *  成功后刷新任务表 / 课表，与手动保存同一套刷新逻辑 */
async function applyAutoSchedule(suggestions, cb) {
  const payload = {
    create: suggestions.map((s) => ({
      task_id: s.task_id,
      day_of_week: s.day_of_week,
      start_period: s.start_period,
      end_period: s.end_period,
      week_pattern: s.week_pattern,
      venue_id: s.venue_id || null,
      source: 'auto',
    })),
    delete_ids: [],
  }
  try {
    const result = await submitBatch(payload)
    if (result === null) {
      cb?.done?.(false)
      return
    }
    ElMessage.success(`自动排课完成：已写入 ${suggestions.length} 条排课${saveSuccessMessage(result)}`)
    notifySheetsChanged([sheetId.value])
    tasksTableRef.value?.clearSelection()
    checkedTasks.value = []
    await loadTasks()
    await loadSelectedTasks()
    await loadSlots()
    syncDetailTask()
    allWeekReloadKey.value++
    cb?.done?.(true)
  } catch (e) {
    ElMessage.error(e.message)
    cb?.done?.(false)
  }
}

/** 保存周课表：一次性提交删除 + 新增，成功后关闭表格。
 *  预览模式（未进入排课模式）下拖卡片 / 点卡片编辑同样可保存，不再按模式拦截 */
async function saveWeekGrid(payload) {
  savingGrid.value = true
  try {
    const result = await submitBatch(payload)
    if (result === null) return
    ElMessage.success(saveSuccessMessage(result))
    notifySheetsChanged([sheetId.value])
    closeWeekGrid()
    // 批量排课后清空勾选，避免下次进入仍带着旧选中
    tasksTableRef.value?.clearSelection()
    checkedTasks.value = []
    await loadTasks()
    // 保存（含删除排课）后同步刷新「已选教学任务」表的已排次数/课时，
    // 否则表格仍显示保存前的旧值
    await loadSelectedTasks()
    // 同步刷新「已排周次」列的聚合数据
    await loadSlots()
    syncDetailTask()
    allWeekReloadKey.value++
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    savingGrid.value = false
  }
}

const weekEditor = ref(null)
const concentratedEditor = ref(null)
const hasDraft = computed(() => !!(weekEditor.value?.dirty || concentratedEditor.value?.dirty))
const dialogOpen = computed(() => locVisible.value || taskPickerVisible.value || weekGroupDialogVisible.value ||
  weekEditor.value?.locVisible || concentratedEditor.value?.locVisible ||
  weekEditor.value?.quickEditVisible || concentratedEditor.value?.quickEditVisible)
const revision = ref(0)
const appliedRevision = ref(0)
const initialized = ref(false)
const refreshing = ref(false)
const loadError = ref('')
const stale = computed(() => initialized.value && revision.value !== appliedRevision.value)
let disposed = false
let dataEpoch = 0
let gridRequestSequence = 0

const offSheetsChanged = onSheetsChanged((ids) => {
  if (ids.includes(sheetId.value)) revision.value++
})
function onBeforeUnload(event) {
  if (!hasDraft.value && !savingGrid.value) return
  event.preventDefault()
  event.returnValue = ''
}
window.addEventListener('beforeunload', onBeforeUnload)
onBeforeUnmount(() => {
  disposed = true
  offSheetsChanged()
  window.removeEventListener('beforeunload', onBeforeUnload)
  document.title = APP_TITLE
})

function readToken() {
  return { revision: revision.value, epoch: dataEpoch }
}
function isCurrentRead(token) {
  return !disposed && token.revision === revision.value && token.epoch === dataEpoch
}

async function refreshData(discardDraft = false) {
  if (disposed || refreshing.value || savingGrid.value || dialogOpen.value || (hasDraft.value && !discardDraft)) return
  const requestedRevision = revision.value
  dataEpoch++
  gridRequestSequence++
  refreshing.value = true
  loadError.value = ''
  try {
    const [sheetsRes, ts] = await Promise.all([api.schedSheets({}), api.schedTimeslots()])
    const info = (sheetsRes.items || []).find((s) => s.id === sheetId.value)
    if (!info) throw new Error('排课单不存在或已被删除，请关闭此标签页')
    const [selectedRes, tasksRes, slotsRes, groupsRes, semestersRes] = await Promise.all([
      api.schedSheetTasks(sheetId.value),
      api.schedTasks(info.semester || '', '', info.class_id),
      api.schedTimetable('', 'class', info.class_id, sheetId.value),
      info.class_form === CONCENTRATED_FORM ? Promise.resolve({ items: [] }) : api.schedWeekGroups(sheetId.value),
      api.list('semesters', { page: 1, page_size: 100 })
    ])
    // 拉取期间有新的合班提交时，旧快照不能覆盖新版本或本地草稿。
    if (disposed || requestedRevision !== revision.value || (hasDraft.value && !discardDraft) || dialogOpen.value) return
    sheetInfo.value = info
    timeslots.value = ts.timeslots || []
    days.value = ts.days || []
    tasks.value = tasksRes.items || []
    selectedTasks.value = sortByCourseName(selectedRes.items || [])
    selectedTaskIds.value = selectedTasks.value.map((t) => t.id)
    weekGroups.value = sortByWeekRange(groupsRes.items || [])
    activeGroupIds.value = activeGroupIds.value.filter((id) => weekGroups.value.some((g) => g.id === id))
    semesterWeeks.value = Number((semestersRes.items || []).find((s) => s.code === info.semester)?.weeks) || 24
    slotItems.value = slotsRes.items || []
    if (discardDraft) {
      gridTask.value = null
      gridTasks.value = []
    }
    gridSlots.value = gridPattern.value ? slotItems.value.filter((s) => patternsOverlap(s.week_pattern, gridPattern.value)) : []
    syncDetailTask()
    allWeekReloadKey.value++
    appliedRevision.value = requestedRevision
    initialized.value = true
    document.title = `${info.name} - ${APP_TITLE}`
    if (tasksRes.semester_fallback) ElMessage.warning(`「${info.name}」当前学期没有教学任务，已列出本班全部任务`)
  } catch (e) {
    if (!disposed) loadError.value = `读取排课单失败：${e.message}`
  } finally {
    refreshing.value = false
    gridLoading.value = false
    if (!disposed && requestedRevision !== revision.value && !loadError.value) refreshData(discardDraft)
  }
}

function ensureCurrent() {
  if (initialized.value && !stale.value && !loadError.value && !refreshing.value) return true
  ElMessage.warning('请先刷新最新排课数据，再继续操作')
  return false
}

async function reloadLatest() {
  if (hasDraft.value) {
    try {
      await ElMessageBox.confirm('刷新将丢弃本标签页未保存修改，并载入最新排课数据。', '刷新排课单', {
        type: 'warning', confirmButtonText: '丢弃并刷新', cancelButtonText: '保留草稿'
      })
    } catch { return }
  }
  await refreshData(true)
}

watch(revision, () => {
  if (initialized.value) refreshData()
})
watch([hasDraft, dialogOpen, savingGrid], () => {
  if (stale.value && !loadError.value) refreshData()
})
onMounted(() => { if (isSheetMode.value) refreshData() })
</script>

<style scoped>
.sheet-context { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
.sheet-context strong { font-size: 15px; color: var(--brand); }
.sheet-context .text-soft { display: inline-block; margin-left: 16px; font-size: 12px; }
.sync-warning { margin-bottom: 12px; }
/* section-title / grow 走全局工具类 */
/* 集中班：任务行可点击进入排课模式 */
:deep(.clickable-row) { cursor: pointer; }
/* 上区左右分栏：左周次组（固定宽）+ 右教学任务（自适应） */
.top-layout { display: flex; gap: 14px; align-items: stretch; }
/* 集中班：教学任务区固定在顶部（app-main 为滚动容器），周次课表从其下方滚过 */
.top-layout.top-sticky {
  position: sticky;
  top: 0;
  z-index: 30;
  background: var(--bg);
}
.top-layout .panel { padding-top: 12px; }
.side-panel { width: 264px; flex-shrink: 0; display: flex; flex-direction: column; }
.side-panel .wg-toolbar { margin-bottom: 10px; }
/* 周次组操作行：全选 / 管理等宽并排，不挤占标题行 */
.wg-actions { display: flex; gap: 8px; }
.wg-actions .el-button { flex: 1; margin-left: 0; }
.main-panel { flex: 1; min-width: 0; }
/* 周次组竖向列表：最多展示 5 行（5×37px + 4×8px 间距），超出内部滚动 */
.week-group-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 10px;
  flex: 1;
  max-height: 220px;
  overflow-y: auto;
}
.week-group-item {
  padding: 9px 12px;
  border: 1px solid var(--el-border-color);
  border-radius: 6px;
  font-size: 13px;
  cursor: pointer;
  transition: border-color .15s, color .15s, background-color .15s;
}
.week-group-item:hover { border-color: var(--el-color-primary); color: var(--el-color-primary); }
.week-group-item.active {
  border-color: var(--el-color-primary);
  color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
  font-weight: 600;
}
.side-hint { font-size: 12px; line-height: 1.7; margin-top: 10px; color: var(--el-text-color-secondary); }
.active-hint {
  margin-top: 10px;
  padding: 8px 10px;
  border-radius: 6px;
  font-size: 12px;
  line-height: 1.6;
  background: var(--el-color-primary-light-9);
  color: var(--el-color-primary);
}
</style>
