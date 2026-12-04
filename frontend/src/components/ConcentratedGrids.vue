<template>
  <div>
    <!-- 长页面下滑时保持可见：跟随上方吸顶任务区的下沿 -->
    <div class="toolbar sticky-head" :style="{ top: stickyTop ? `${stickyTop - 16}px` : '0px' }">
      <span class="panel-title">排课周次 · {{ weeksText }}</span>
      <el-tag v-if="currentTask" size="small" type="primary" closable @close="emit('exit-task')">
        当前放置：{{ currentTask.course_name }}
      </el-tag>
      <el-tag v-else size="small" type="info">浏览模式：拖卡片调时间 / 点卡片改周次，点上方任务可放新课</el-tag>
      <div class="grow" />
      <el-button size="small" type="primary" :icon="'Check'" :loading="saving"
        :disabled="!dirty" @click="emit('save', buildPayload())">保存修改</el-button>
    </div>

    <ScheduleLegend>
      拖动卡片到其他格子（可跨周）调整上课时间；点击卡片修改星期 / 节次 / 周次 / 地点或删除；
      排课模式下点击格子（或其他课程卡片）放入当前任务，同一时间可排多门课程
    </ScheduleLegend>

    <div v-loading="loading">
      <!-- 平铺展示所有指定排课周次：每周一张独立周课表 -->
      <div v-for="w in weeks" :key="w" class="week-block">
        <div class="week-head">第 {{ w }} 周</div>
        <ScheduleGrid
          :week="w" :days="days" :day-offset="dayOffset" :timeslots="timeslots" :draft="draft"
          :highlight-task-id="activeTaskId" :editable="editable" :loading="loading"
          @cell-click="toggleCell" @card-click="onCardClick" @card-drop="onCardDrop" @loc-click="openLoc" />
      </div>
      <div v-if="!weeks.length" class="tt-empty">该排课单未指定排课周次，请在总览页「编辑」中指定</div>
    </div>

    <SlotLocationDialog v-model="locVisible" :slot="locItem" @saved="onLocSaved" />
    <SlotQuickEditDialog v-model="quickEditVisible" :card="quickEditCard"
      :timeslots="timeslots" :days="days" :day-offset="dayOffset"
      :total-weeks="maxWeek" :allowed-weeks="weeks"
      @confirm="onQuickConfirm" @remove="onQuickRemove" @location-edit="openLoc" />
  </div>
</template>

<script setup>
/**
 * 非全日制集中班排课网格：按排课单指定的排课周次，平铺展示每周一张周课表。
 *
 * 与 WeekGridEditor 的差异：周次来自排课单 week_pattern，新增排课固定写入单周位图；
 * 判重 / 教师 / 教室冲突仅在同一周内成立，课时占用由后端跨周合并计算。
 */
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import ScheduleGrid from '@/components/ScheduleGrid.vue'
import ScheduleLegend from '@/components/ScheduleLegend.vue'
import SlotLocationDialog from '@/components/SlotLocationDialog.vue'
import SlotQuickEditDialog from '@/components/SlotQuickEditDialog.vue'
import { useScheduleDraft } from '@/composables/useScheduleDraft'
import { weeksToText } from '@/utils/weeks'

const props = defineProps({
  /** 排课单指定的排课周次列表（来自 sheet.week_pattern 位图展开） */
  weeks: { type: Array, default: () => [] },
  /** 该排课单的全部已保存排课（后端 serialize_slot 输出） */
  slots: { type: Array, default: () => [] },
  timeslots: { type: Array, default: () => [] },
  days: { type: Array, default: () => [] },
  /** 星期列起始偏移：周末班只显示周六、周日时传 5 */
  dayOffset: { type: Number, default: 0 },
  /** 排课模式下的当前任务；null = 浏览模式（只读） */
  currentTask: { type: Object, default: null },
  /** 上方吸顶任务区的高度（px）：本工具条在其下沿继续吸顶，0 表示直接吸在滚动容器顶部 */
  stickyTop: { type: Number, default: 0 },
  loading: { type: Boolean, default: false },
  saving: { type: Boolean, default: false },
  editable: { type: Boolean, default: true }
})
const emit = defineEmits(['save', 'exit-task', 'location-edit'])

const weeksText = computed(() => weeksToText(props.weeks, { prefix: '第', empty: '未指定' }))
/** 周次勾选上限：取排课单指定周次的最大值 */
const maxWeek = computed(() => Math.max(...props.weeks.map(Number), 1))

const {
  draft, dirty, activeTaskId, toggleCell, removeCard, moveCard, updateCard, applyLocation, buildPayload
} = useScheduleDraft({
  mode: 'weeks',
  slots: () => props.slots,
  weeks: () => props.weeks,
  currentTask: () => props.currentTask,
  browseHint: '请先点击上方教学任务进入排课模式，再放置新课'
})

/** 卡片快捷编辑弹窗（浏览 / 排课模式都可用） */
const quickEditVisible = ref(false)
const quickEditCard = ref(null)

/** 点卡片：排课模式下点其他任务的卡片仍是放入当前任务；其余弹快捷编辑框 */
function onCardClick(week, day, period, endPeriod, card) {
  const t = props.currentTask
  if (t && Number(card.task_id) !== Number(t.id)) {
    toggleCell(week, day, period, endPeriod)
    return
  }
  quickEditCard.value = card
  quickEditVisible.value = true
}

/** 拖动落格：改星期 / 节次，跨周拖动时源周移走、剩余周次保留 */
function onCardDrop(week, day, start, end, card) {
  moveCard(card, week, day, start, end)
}

function onQuickConfirm(changes) {
  if (updateCard(quickEditCard.value, changes)) quickEditVisible.value = false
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
  if (props.currentTask && Number(item.task_id) !== Number(props.currentTask.id)) {
    ElMessage.warning('只能编辑当前正在编辑的教学任务的上课地点')
    return
  }
  if (item.id) {
    emit('location-edit', item)
  } else {
    locItem.value = item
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
/* 吸顶工具条：负外边距 + 内边距盖住面板留白，下滑时背景不透底 */
.sticky-head {
  position: sticky;
  z-index: 29;
  background: var(--card);
  margin: -16px -16px 10px;
  padding: 16px 16px 0;
}
.week-block { margin-bottom: 18px; }
.week-head {
  font-weight: 600; font-size: 13px; margin-bottom: 6px;
  padding: 4px 10px; border-radius: 4px;
  background: var(--el-color-primary-light-9); color: var(--el-color-primary);
  display: inline-block;
}
.tt-empty { padding: 30px 0; text-align: center; color: var(--text-soft); font-size: 13px; }
</style>
