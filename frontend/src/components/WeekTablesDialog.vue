<template>
  <el-dialog v-model="visible" title="全部周课表"
    :width="compact ? 'min(1440px, 97vw)' : 'min(1080px, 96vw)'" top="4vh">
    <div class="wt-bar">
      <el-input
        v-model="searchText"
        class="wt-search"
        clearable
        placeholder="查询教学任务 / 课程 / 教师"
        :prefix-icon="'Search'"
      />
      <el-button type="primary" :icon="'Download'" :loading="exporting" :disabled="!weeks.length" @click="onExport">
        导出课表
      </el-button>
      <span v-if="searchText.trim()" class="wt-hint">
        命中 <b>{{ matchedCount }}</b> 条排课，已高亮
      </span>
      <span v-else-if="compact && weeks.length" class="wt-hint">
        已把 {{ weeks.length }} 个教学周压缩为一张表
      </span>
      <div class="wt-grow" />
      <el-button :icon="compact ? 'Calendar' : 'Grid'" @click="compact = !compact">
        {{ compact ? '查看分周课表' : '查看简版课表' }}
      </el-button>
    </div>

    <div v-loading="loading" class="wt-wrap">
      <el-empty v-if="!loading && !weeks.length" description="本排课单暂未排课" />

      <!-- 简版：全部周次压缩为一张「节次 × 星期」表 -->
      <div v-else-if="compact" class="wt-compact-wrap">
        <table class="wt-compact">
          <thead>
            <tr>
              <th class="wt-c-corner">节次</th>
              <th v-for="d in visibleDays" :key="d">{{ d }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="p in sortedTimeslots" :key="p.period">
              <th class="wt-c-period">
                <div>{{ p.label }}</div>
                <div>{{ p.start }}-{{ p.end }}</div>
              </th>
              <td v-for="(d, di) in visibleDays" :key="`${p.period}-${di}`" class="wt-c-cell">
                <div v-for="it in compactGrid[`${di + 1 + dayOffset}-${p.period}`] || []" :key="it.key"
                  class="wt-c-item" :class="{ 'is-hi': it.hit, 'is-dim': hasSearch && !it.hit }"
                  :style="itemStyle(it)">
                  <div class="wt-c-name" :style="{ color: taskColor(it.task_id).solid }">
                    {{ it.course_name }}<template v-if="it.teachers"> -{{ it.teachers }}</template><span
                      v-if="it.section_no" class="wt-c-sec"> [{{ it.section_no }}]</span><span
                      v-if="it.is_merged" class="wt-c-merged" :title="'合班课程，开课班级：' + (it.open_class_names || []).join('、')">合班</span>
                  </div>
                  <div class="wt-c-meta">{{ it.weeks_text }}<template v-if="it.location">{{ ' ' + it.location }}</template><span
                      v-else class="wt-c-noloc"> 未设置地点</span></div>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <template v-else>
        <section v-for="w in weeks" :key="w" class="wt-block">
          <div class="wt-title">第 {{ w }} 周</div>
          <TimetableGrid :timeslots="displayTimeslots" :days="visibleDays" :day-offset="dayOffset"
            :slots="slotsByWeek[w] || []" stacked
            :highlight-task-id="highlightTaskId" :search-text="searchText" :editable="false" simple />
        </section>
      </template>
    </div>
  </el-dialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import TimetableGrid from '@/components/TimetableGrid.vue'
import { taskColor, slotMatches } from '@/utils/taskColor'
import { exportWeeksXlsx, exportCompactXlsx } from '@/utils/exportTimetable'
import { patternToWeeks, weeksToText } from '@/utils/weeks'
import { buildDisplayTimeslots, filterVisibleDays, locationRoom } from '@/utils/schedule'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  /** 排课单 id，决定要展示哪些排课 */
  sheetId: { type: [Number, null], default: null },
  /** 班级 id，用于按班级过滤排课 */
  classId: { type: [Number, null], default: null },
  /** 授课形式：非全日制合并节次行显示 */
  classForm: { type: String, default: '' },
  /** 时间模板（优先于 class_form 决定可见星期/节次） */
  timeProfile: { type: Object, default: null },
  /** 高亮（色块提醒）的教学任务 id */
  highlightTaskId: { type: Number, default: null },
  /** 排课单名称：导出文件名与首行标题都用它 */
  sheetName: { type: String, default: '' },
  /** 父级在编辑后改变此值，触发本弹窗重新拉取数据 */
  reloadKey: { type: [Number, String], default: 0 }
})
const emit = defineEmits(['update:modelValue'])

const visible = ref(props.modelValue)
const loading = ref(false)
const timeslots = ref([])
const days = ref([])
const slots = ref([])
/** 教学任务检索关键词（同时用于网格高亮与导出着色） */
const searchText = ref('')
const exporting = ref(false)
/** 简版课表：把全部周次压缩到一张「节次 × 星期」表 */
const compact = ref(false)
const hasSearch = computed(() => !!searchText.value.trim())

/** 命中检索关键词的排课条数 */
const matchedCount = computed(() => {
  const kw = searchText.value.trim()
  if (!kw) return 0
  return slots.value.filter((s) => slotMatches(s, kw)).length
})

watch(() => props.modelValue, (v) => {
  visible.value = v
  if (v) {
    searchText.value = ''
    load()
  }
})
watch(visible, (v) => emit('update:modelValue', v))
watch(() => props.reloadKey, () => { if (visible.value) load() })

/** 拉取本排课单全部排课 + 作息节次 */
async function load() {
  loading.value = true
  try {
    const [ts, res] = await Promise.all([
      api.schedTimeslots(),
      api.schedTimetable('', 'class', props.classId, props.sheetId)
    ])
    timeslots.value = ts.timeslots || []
    days.value = ts.days || []
    slots.value = res.items || []
  } finally {
    loading.value = false
  }
}

/** 已排课周（从各排课的周次位图里汇总出现过的位置） */
const weeks = computed(() => {
  const set = new Set()
  for (const s of slots.value) {
    for (const w of patternToWeeks(s.week_pattern)) set.add(w)
  }
  return [...set].sort((a, b) => a - b)
})

/** 按周分组后的排课，逐周交给 TimetableGrid 渲染 */
const slotsByWeek = computed(() => {
  const map = {}
  for (const w of weeks.value) map[w] = []
  for (const s of slots.value) {
    for (const w of patternToWeeks(s.week_pattern)) {
      if (map[w]) map[w].push(s)
    }
  }
  return map
})

/** 按班型过滤可见星期列：全日制周一~五 / 周末班周六日 / 集中班周四~日 */
const visibleDays = computed(() => filterVisibleDays(days.value, props.classForm, props.timeProfile))
/** 首个可见列对应的真实星期几偏移（周六为 5） */
const dayOffset = computed(() => {
  const first = visibleDays.value[0]
  const idx = first ? days.value.indexOf(first) : -1
  return idx > 0 ? idx : 0
})

/** 简版课表的节次行（按节次序号升序） */
const displayTimeslots = computed(() => buildDisplayTimeslots(timeslots.value, props.classForm, props.timeProfile))
const sortedTimeslots = computed(() =>
  [...displayTimeslots.value].sort((a, b) => (a.period || 0) - (b.period || 0))
)
/** 实际节次 -> 显示行行号（合并行时多对一） */
const rowPeriodOf = computed(() => {
  const map = new Map()
  for (const p of displayTimeslots.value) {
    for (let n = p.periodStart; n <= p.periodEnd; n++) map.set(n, p.period)
  }
  return map
})

/**
 * 简版课表条目：同一教学任务、同一格子、同一地点的多条排课合并为一条，
 * 周次取并集（如分别排 1-8 周和 10-16 周时显示为「1-8、10-16周」）。
 */
const compactItems = computed(() => {
  const kw = searchText.value.trim()
  const map = new Map()
  for (const s of slots.value) {
    const day = Number(s.day_of_week)
    const startPeriod = Number(s.start_period)
    if (!day || !startPeriod) continue
    const period = rowPeriodOf.value.get(startPeriod) || startPeriod
    const location = locationRoom(s) // 周课表只显示房间号，校区/教学楼全文不占格子
    const key = `${day}-${period}-${s.task_id}-${location}`
    let item = map.get(key)
    if (!item) {
      item = {
        key,
        task_id: s.task_id,
        day,
        period,
        course_name: s.course_name || s.task_name || '未命名课程',
        teachers: String(s.teacher_names || s.teacher_name || '').replaceAll('、', ' -'),
        section_no: s.section_no || '',
        location,
        is_merged: !!s.is_merged,
        open_class_names: s.open_class_names || [],
        weekSet: new Set(),
        hit: false
      }
      map.set(key, item)
    }
    const ws = patternToWeeks(s.week_pattern)
    if (ws.length) {
      for (const w of ws) item.weekSet.add(w)
    } else {
      const start = Number(s.start_week) || 1
      const end = Number(s.end_week) || start
      for (let w = start; w <= end; w++) item.weekSet.add(w)
    }
    if (kw && slotMatches(s, kw)) item.hit = true
  }
  return [...map.values()].map((it) => ({
    ...it,
    weeks_text: weeksToText([...it.weekSet], { prefix: '', unit: '周' })
  }))
})

/** 条目最早出现的教学周（无周次信息的排最前） */
function firstWeek(it) {
  let min = Infinity
  for (const w of it.weekSet) if (w < min) min = w
  return min === Infinity ? 0 : min
}

/** 简版课表网格：`星期-节次` -> 该格的课程条目 */
const compactGrid = computed(() => {
  const grid = {}
  for (const it of compactItems.value) {
    const key = `${it.day}-${it.period}`
    ;(grid[key] ||= []).push(it)
  }
  for (const list of Object.values(grid)) {
    // 同格课程按时间先后排：先开课的在前，周次相同再按课程名
    list.sort((a, b) =>
      firstWeek(a) - firstWeek(b) ||
      a.course_name.localeCompare(b.course_name, 'zh') ||
      a.section_no.localeCompare(b.section_no, 'zh')
    )
  }
  return grid
})

/** 检索命中的条目用课程色块标注 */
function itemStyle(it) {
  if (!hasSearch.value || !it.hit) return {}
  const c = taskColor(it.task_id)
  return { background: c.bg, boxShadow: `inset 3px 0 0 ${c.solid}` }
}

/** 导出用名称：优先排课单名称，没有排课单上下文时退回「班型 · 全部周课表」 */
const exportName = computed(() =>
  props.sheetName || `${props.classForm ? props.classForm + ' · ' : ''}全部周课表`
)

/** 导出课表：按当前视图导出（简版 / 分周）；文件名与首行标题都是排课单名称，课程按教学任务着色 */
async function onExport() {
  const kw = searchText.value.trim()
  const hiIds = kw
    ? slots.value.filter((s) => slotMatches(s, kw)).map((s) => Number(s.task_id))
    : []
  exporting.value = true
  try {
    if (compact.value) {
      await exportCompactXlsx(exportName.value, {
        timeslots: sortedTimeslots.value,
        days: visibleDays.value,
        dayOffset: dayOffset.value,
        grid: compactGrid.value,
        highlightTaskIds: hiIds,
        title: exportName.value
      })
      return
    }
    await exportWeeksXlsx(exportName.value, {
      timeslots: displayTimeslots.value,
      days: visibleDays.value,
      dayOffset: dayOffset.value,
      weeks: weeks.value.map((w) => ({ week: w, slots: slotsByWeek.value[w] || [] })),
      highlightTaskIds: hiIds,
      title: exportName.value
    })
  } catch (e) {
    ElMessage.error(e.message || '导出失败')
  } finally {
    exporting.value = false
  }
}
</script>

<style scoped>
.wt-bar { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; }
.wt-search { width: 260px; }
.wt-grow { flex: 1; }
.wt-hint { font-size: 12px; color: var(--text-soft); }
.wt-wrap {
  max-height: 78vh;
  overflow-y: auto;
  padding-right: 4px;
}
.wt-block { margin-bottom: 18px; }
.wt-title {
  margin: 4px 0 8px;
  font-size: 14px;
  font-weight: 600;
  color: var(--text-soft);
}
/* 简版课表：全部周次合并为一张表，单元格内逐条列出课程 */
.wt-compact-wrap {
  max-height: 78vh;
  overflow: auto;
}
.wt-compact {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  table-layout: fixed;
}
.wt-compact th,
.wt-compact td {
  border-right: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
}
.wt-compact th:first-child,
.wt-compact td:first-child { border-left: 1px solid var(--border); }
.wt-compact thead th { border-top: 1px solid var(--border); }
.wt-c-corner,
.wt-compact thead th {
  position: sticky;
  top: 0;
  z-index: 3;
  background: #f4f6fa;
  padding: 6px 4px;
  font-size: 12px;
  font-weight: 600;
  text-align: center;
}
.wt-c-corner { left: 0; z-index: 4; width: 88px; }
.wt-c-period {
  position: sticky;
  left: 0;
  z-index: 2;
  width: 88px;
  background: #f4f6fa;
  padding: 6px 4px;
  font-size: 11px;
  font-weight: 600;
  text-align: center;
  white-space: nowrap;
}
.wt-c-period div:last-child {
  margin-top: 2px;
  font-size: 10px;
  font-weight: 400;
  color: var(--text-soft);
}
.wt-c-cell {
  padding: 4px;
  vertical-align: top;
  min-height: 54px;
}
.wt-c-item { padding: 1px 3px; border-radius: 3px; line-height: 1.35; }
.wt-c-item + .wt-c-item { margin-top: 1px; }
.wt-c-name { font-size: 11px; font-weight: 600; word-break: break-all; }
.wt-c-sec { color: #64748b; font-weight: 500; }
.wt-c-merged {
  display: inline-block; margin-left: 3px; padding: 0 3px; vertical-align: middle;
  font-size: 9px; line-height: 1.5; font-weight: 700; white-space: nowrap; cursor: default;
  color: var(--brand); background: var(--brand-soft);
  border: 1px solid var(--el-color-primary-light-7); border-radius: 3px;
}
.wt-c-meta { font-size: 10px; color: var(--text-soft); word-break: break-all; }
.wt-c-noloc { color: #b0b8c4; }
.wt-c-item.is-hi { padding-left: 6px; }
.wt-c-item.is-dim { opacity: 0.5; }
</style>
