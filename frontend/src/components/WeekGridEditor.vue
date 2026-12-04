<template>
  <div>
    <div class="toolbar" style="margin-bottom: 10px">
      <span class="panel-title">周课表 · {{ scopeLabel }}</span>
      <el-tag v-if="!isMulti" size="small" type="primary">
        当前放置：{{ activeTask ? activeTask.course_name : '先在上方点一个任务的「周次」' }}
      </el-tag>
      <div class="grow" />
      <el-button size="small" @click="emit('close')">关闭</el-button>
      <el-button size="small" type="primary" :icon="'Check'" :loading="saving"
        :disabled="!dirty" @click="emit('save', buildPayload())">保存并关闭</el-button>
    </div>

    <!-- 多任务批量模式：点击空格一次放入全部勾选任务，无需切换放置 -->
    <ScheduleLegend>
      {{ isMulti
        ? '拖动卡片调整上课时间；点击卡片修改星期 / 节次 / 周次 / 地点或删除；点击空格一次放入全部勾选任务（同课程同时间自动合并周次）'
        : '拖动卡片调整上课时间；点击卡片修改星期 / 节次 / 周次 / 地点或删除；排课模式下点击格子（或其他课程卡片）放入当前任务，同课程同时间自动合并周次' }}
      <template v-if="scopeHint">；{{ scopeHint }}</template>
    </ScheduleLegend>

    <div v-loading="loading">
      <ScheduleGrid
        :days="days" :day-offset="dayOffset" :timeslots="timeslots" :draft="draft"
        :highlight-task-id="isMulti ? null : activeTaskIdForGrid" :editable="editable" :loading="loading"
        empty-text="尚未配置作息节次"
        @cell-click="toggleCell" @card-click="onCardClick" @card-drop="onCardDrop" @loc-click="openLoc" />
    </div>

    <SlotLocationDialog v-model="locVisible" :slot="locItem" @saved="onLocSaved" />
    <SlotQuickEditDialog v-model="quickEditVisible" :card="quickEditCard"
      :timeslots="timeslots" :days="days" :day-offset="dayOffset" :total-weeks="semesterWeeks"
      @confirm="onQuickConfirm" @remove="onQuickRemove" @location-edit="openLoc" />
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import ScheduleGrid from '@/components/ScheduleGrid.vue'
import ScheduleLegend from '@/components/ScheduleLegend.vue'
import SlotLocationDialog from '@/components/SlotLocationDialog.vue'
import SlotQuickEditDialog from '@/components/SlotQuickEditDialog.vue'
import { useScheduleDraft } from '@/composables/useScheduleDraft'
import { patternsOverlap } from '@/utils/weeks'

const props = defineProps({
  /** 该周次区间的已保存排课（后端 serialize_slot 输出） */
  slots: { type: Array, default: () => [] },
  /** 节次作息 [{ period, label, start, end }] */
  timeslots: { type: Array, default: () => [] },
  days: { type: Array, default: () => [] },
  /** 星期列起始偏移：周末班只显示周六、周日时传 5 */
  dayOffset: { type: Number, default: 0 },
  /** 单任务模式：当前放置的教学任务（点击周次那一行） */
  currentTask: { type: Object, default: null },
  /** 多任务模式：在同一张周课表内可切换放置的若干教学任务 */
  tasks: { type: Array, default: () => [] },
  /** 显式指定的高亮教学任务 id（单任务模式，默认用 currentTask.id） */
  highlightTaskId: { type: Number, default: null },
  scopeLabel: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  saving: { type: Boolean, default: false },
  /** 是否允许点击「暂未设置上课地点」打开编辑（管理员可编辑，教师/只读关闭） */
  editable: { type: Boolean, default: true },
  /** 显式指定的周次位图：优先级高于 currentTask.week_pattern（如来自周次组） */
  weekPattern: { type: String, default: '' },
  /** 学期总周数（快捷编辑框周次勾选上限） */
  semesterWeeks: { type: Number, default: 24 }
})
const emit = defineEmits(['save', 'close', 'location-edit'])

/** 多任务模式：传入 tasks 数组时启用，一张表内切换放置任务 */
const isMulti = computed(() => props.tasks.length > 0)

/** 周次组口径提示：网格只加载与当前组周次相交的记录，避免误以为其他周次的排课「消失」 */
const scopeHint = computed(() => props.scopeLabel
  ? `本表仅显示与周次组「${props.scopeLabel}」相交的排课记录，其他周次的记录请切换周次组或「查看全部周课表」查看`
  : '')

/** 多任务模式的当前放置任务 id；单任务模式为 null，由 currentTask 决定 */
const activeTaskId = ref(null)

/** tasks 变化时保证当前选中任务有效（默认第一个） */
watch(
  () => props.tasks,
  (list) => {
    if (!list.length) {
      activeTaskId.value = null
      return
    }
    if (!list.some((t) => Number(t.id) === activeTaskId.value)) {
      activeTaskId.value = Number(list[0].id)
    }
  },
  { immediate: true }
)

/** 当前实际放置的任务：多任务取选中的，否则用单任务 currentTask */
const activeTask = computed(() => {
  if (isMulti.value) {
    return props.tasks.find((t) => Number(t.id) === activeTaskId.value) || props.tasks[0]
  }
  return props.currentTask
})

/** 传给网格高亮当前任务卡片：多任务用 activeTaskId，单任务沿用显式 highlightTaskId */
const activeTaskIdForGrid = computed(() =>
  isMulti.value ? activeTaskId.value : props.highlightTaskId ?? (activeTask.value?.id ?? null)
)

const {
  draft, dirty, activeTaskId: draftActiveTaskId, toggleCell, removeCard, moveCard, updateCard,
  applyLocation, buildPayload
} = useScheduleDraft({
  mode: 'range',
  slots: () => props.slots,
  currentTask: () => activeTask.value,
  batchTasks: () => (isMulti.value ? props.tasks : []),
  highlightTaskId: () => (isMulti.value ? activeTaskId.value : props.highlightTaskId),
  weekPattern: () => props.weekPattern,
  browseHint: '当前为浏览模式：拖卡片 / 点卡片可直接调整；放新课请先在上方教学任务行点「按周次组排课」'
})

/** 卡片快捷编辑弹窗（浏览 / 排课模式都可用） */
const quickEditVisible = ref(false)
const quickEditCard = ref(null)

/** 点卡片：排课模式下点非当前（非勾选）任务的卡片仍是放入；其余弹快捷编辑框 */
function onCardClick(week, day, period, endPeriod, card) {
  if (isMulti.value) {
    const inBatch = props.tasks.some((t) => Number(t.id) === Number(card.task_id))
    if (!inBatch) {
      toggleCell(week, day, period, endPeriod)
      return
    }
  } else if (activeTask.value && Number(card.task_id) !== Number(activeTask.value.id)) {
    toggleCell(week, day, period, endPeriod)
    return
  }
  quickEditCard.value = card
  quickEditVisible.value = true
}

/** 拖动落格：改星期 / 节次，周次位图保持不变 */
function onCardDrop(week, day, start, end, card) {
  moveCard(card, week, day, start, end)
}

function onQuickConfirm(changes) {
  if (!updateCard(quickEditCard.value, changes)) return
  quickEditVisible.value = false
  // 调整后的周次与当前周次组不再相交：保存后本表不再显示该记录，提示切换周次组
  if (props.weekPattern && !patternsOverlap(changes.week_pattern, props.weekPattern)) {
    ElMessage.info(`调整后的周次与周次组「${props.scopeLabel}」不相交，保存后请切换对应周次组或「查看全部周课表」查看该记录`)
  }
}

function onQuickRemove(card) {
  removeCard(card)
}

/** 未保存（草稿）卡片的选教室弹窗状态 */
const locVisible = ref(false)
const locItem = ref(null)

/** 点击「上课地点」：已保存的交父级处理，未保存的就地选教室 */
function openLoc(item) {
  if (!item) return
  if (isMulti.value) {
    const inBatch = props.tasks.some((t) => Number(t.id) === Number(item.task_id))
    if (!inBatch) {
      ElMessage.warning('只能编辑本表勾选教学任务的上课地点')
      return
    }
  } else if (draftActiveTaskId.value != null && Number(item.task_id) !== draftActiveTaskId.value) {
    ElMessage.warning('只能编辑当前正在编辑的教学任务的上课地点')
    return
  }
  if (item.id && !(item._mergedIds || []).length) {
    emit('location-edit', item)
  } else {
    // 合并卡覆盖多条原记录：走草稿路径，保存排课时一并写库
    locItem.value = item.id ? { ...item, id: null } : item
    locVisible.value = true
  }
}

function onLocSaved(updated) {
  applyLocation(updated)
  locItem.value = null
}

defineExpose({ buildPayload, dirty, locVisible, quickEditVisible })
</script>

<style scoped>
/* panel-title 走全局工具类 */
</style>
