<template>
  <el-dialog v-model="visible" title="标注管理" width="1040px" top="5vh" destroy-on-close @open="onOpen">
    <div ref="rootRef" class="mk-dialog">
      <div class="mk-controls">
        <el-select v-model="dSemester" class="ctrl" placeholder="学期">
          <el-option v-for="s in semesters" :key="s" :label="s" :value="s" />
        </el-select>
        <el-select v-model="dTeacher" class="ctrl wide" filterable clearable
          placeholder="选择老师（可按工号 / 姓名筛选）">
          <el-option v-for="o in teacherOptions" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
        <div class="mk-tags">
          <span v-for="t in tagList" :key="t.id" class="mk-legend" :style="{ backgroundColor: t.color }">
            {{ t.label }}
            <button class="mk-tag-del" type="button" title="删除标签" @click="removeTag(t)">×</button>
          </span>
          <el-button size="small" :icon="'Plus'" @click="startAddTag">添加标签</el-button>
        </div>
      </div>

      <!-- 新增标签：名称 + 颜色，保存即入库并出现在上方与格子弹层里 -->
      <div v-if="addingTag" class="mk-tag-form">
        <el-input v-model="newTag.label" size="small" class="mk-tag-input" maxlength="32"
          placeholder="标签名（如 本科课程）" @keyup.enter="saveTag" />
        <el-color-picker v-model="newTag.color" size="small" :predefine="PREDEFINE_COLORS" />
        <el-button size="small" type="primary" :loading="tagBusy" @click="saveTag">保存</el-button>
        <el-button size="small" @click="addingTag = false">取消</el-button>
        <span class="text-soft mk-tag-tip">标签由管理员维护，删除标签不会清掉已画在课表上的色块。</span>
      </div>

      <div class="mk-weeks">
        <span class="mk-label">作用周次</span>
        <WeekPicker v-model="scopePattern" :total="totalWeeks || 24" />
      </div>

      <div class="mk-hint text-soft">
        选定学期与老师后自动展示其完整 7 天压缩课表（含未排课的星期，方便标本科 / 学硕等占用）。
        点击格子，在「作用周次」内加上 / 去掉对应标签；外部导入的「其他」课程在格子弹层里单列，
        可改课程明细 / 星期节次 / 周次，也可删除。标注只是展示层色块，不写排课，
        仅管理员与该老师本人可见。
      </div>

      <div v-loading="loading" class="mk-grid">
        <el-empty v-if="!dTeacher" description="请先选择老师" :image-size="60" />
        <CompactTimetable v-else :items="gridItems" :marks="gridMarks" :timeslots="timeslots" :days="days"
          :class-form="classForm" clickable max-height="46vh" @cell-click="onCellClick" />
      </div>
    </div>

    <!-- 格子 popover：每个标签各自的加 / 删，作用于上方所选周次 -->
    <el-popover :virtual-ref="popRef" virtual-triggering :visible="popOpen" placement="top" :width="350">
      <div class="mk-pop-head">
        <span class="mk-pop-title">{{ cellTitle }}</span>
        <el-button link type="info" :icon="'Close'" @click="popOpen = false" />
      </div>
      <div class="mk-pop-scope text-soft">作用周次：{{ scopeText || '未选择' }}</div>
      <div v-if="!tagList.length" class="text-soft mk-pop-empty">暂无标签，请先在上方「添加标签」。</div>
      <div v-for="t in tagList" :key="t.id" class="mk-pop-row">
        <span class="mk-legend" :style="{ backgroundColor: t.color }">{{ t.label }}</span>
        <span class="mk-pop-weeks text-soft">{{ tagWeeksText(t) || '尚未标注' }}</span>
        <el-button size="small" :type="tagOn(t) ? 'danger' : 'primary'" plain :loading="busy"
          @click="toggleTag(t)">
          {{ tagOn(t) ? '去掉' : '加上' }}
        </el-button>
      </div>
      <!-- 外部导入的「其他」课程：与标签分开列出，课程明细 / 星期节次 / 周次都可改，也可删除 -->
      <div v-if="cellImports.length" class="mk-pop-import">
        <div class="mk-pop-sec">外部导入课程（其他）</div>
        <div v-for="m in cellImports" :key="m.id" class="mk-pop-row mk-pop-imp">
          <span class="mk-legend" :style="{ backgroundColor: m.color }">{{ m.label || '其他' }}</span>
          <div class="mk-pop-weeks">
            <div class="mk-pop-imp-name">{{ m.extra?.course_name || '未命名课程' }}</div>
            <div class="text-soft">{{ importMetaText(m) }}</div>
            <div v-if="m.conflicts && m.conflicts.length" class="mk-pop-conflict"
              :title="m.conflicts.map((c) => c.message).join('；')">与排课冲突</div>
          </div>
          <el-button size="small" plain @click="startEditImport(m)">编辑</el-button>
          <el-button size="small" type="danger" plain :loading="busy" @click="removeImport(m)">删除</el-button>
        </div>
      </div>
    </el-popover>

    <!-- 编辑一条导入课程：课程明细 / 星期节次 / 周次 -->
    <el-dialog v-model="editOpen" title="编辑导入课程" width="480px" append-to-body destroy-on-close>
      <div class="mk-edit">
        <div class="mk-edit-item">
          <span class="mk-edit-label">课程名</span>
          <el-input v-model="edit.course_name" size="small" maxlength="200" placeholder="课程名" />
        </div>
        <div class="mk-edit-item">
          <span class="mk-edit-label">课号 / 课序</span>
          <div class="mk-edit-pair">
            <el-input v-model="edit.course_code" size="small" maxlength="200" placeholder="课号" />
            <el-input v-model="edit.section_no" size="small" maxlength="200" placeholder="课序" />
          </div>
        </div>
        <div class="mk-edit-item">
          <span class="mk-edit-label">星期 / 节次</span>
          <div class="mk-edit-pair">
            <el-select v-model="edit.day_of_week" size="small" class="mk-edit-day">
              <el-option v-for="d in 7" :key="d" :label="DAY_LABELS[d - 1]" :value="d" />
            </el-select>
            <el-select v-model="edit.start_period" size="small" @change="onEditStartChange">
              <el-option v-for="p in periodOptions" :key="p" :label="`第${p}节`" :value="p" />
            </el-select>
            <span class="text-soft">-</span>
            <el-select v-model="edit.end_period" size="small">
              <el-option v-for="p in periodOptions" :key="p" :label="`第${p}节`" :value="p" />
            </el-select>
          </div>
        </div>
        <div class="mk-edit-item">
          <span class="mk-edit-label">周次</span>
          <WeekPicker v-model="edit.week_pattern" :total="editWeeksTotal" />
        </div>
        <div class="mk-edit-item">
          <span class="mk-edit-label">地点</span>
          <el-input v-model="edit.location" size="small" maxlength="200" placeholder="上课地点" />
        </div>
        <div class="mk-edit-item">
          <span class="mk-edit-label">备注</span>
          <el-input v-model="edit.remark" size="small" maxlength="200" placeholder="备注" />
        </div>
      </div>
      <div class="text-soft mk-edit-tip">保存后会重新做教师时间冲突校验；改星期 / 节次 / 周次后色块会移到新的格子。</div>
      <template #footer>
        <el-button @click="editOpen = false">取消</el-button>
        <el-button type="primary" :loading="editBusy" @click="saveImport">保存</el-button>
      </template>
    </el-dialog>
  </el-dialog>
</template>

<script setup>
/**
 * 标注管理（管理员）：学期 + 老师 + 作用周次 三个条件驱动一张可点击的完整 7 天压缩课表，
 * 点格子在 popover 里对自定义标签做加 / 删。标签由管理员在本弹窗里增删（存独立表）。
 * 加 / 删只改动所选周次：已有交集则从该标签的周次里减去所选周次，否则并入。
 * 任何落库变更后 emit changed，让教师课表页刷新各卡片的标注数与色块。
 */
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api'
import CompactTimetable from '@/components/CompactTimetable.vue'
import WeekPicker from '@/components/WeekPicker.vue'
import { patternToWeeks, weeksToPattern, weeksToText, patternsOverlap, mergePatterns } from '@/utils/weeks'
import { buildDisplayTimeslots } from '@/utils/schedule'
import { slotOnWeek } from '@/utils/compactGrid'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  semester: { type: String, default: '' },
  teacherId: { type: [Number, String], default: '' },
  semesters: { type: Array, default: () => [] },
  teacherOptions: { type: Array, default: () => [] }
})
const emit = defineEmits(['update:modelValue', 'changed'])
const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v)
})

/** 新增标签可选配色：品牌蓝主色 + 若干高区分度实色，和已有两标签拉开 */
const PREDEFINE_COLORS = [
  '#7c3aed', '#0d9488', '#003690', '#2563eb', '#dc2626',
  '#d97706', '#db2777', '#059669', '#64748b'
]

const rootRef = ref(null)
const dSemester = ref('')
const dTeacher = ref('')
const scopePattern = ref('')
const days = ref([])
const timeslots = ref([])
const totalWeeks = ref(0)
const teacher = ref(null)
const dMarks = ref([])
const loading = ref(false)
const busy = ref(false)

const tagList = ref([])
const addingTag = ref(false)
const tagBusy = ref(false)
const newTag = reactive({ label: '', color: '#2563eb' })

const popOpen = ref(false)
const popRef = ref(null)
const cell = ref(null)

const scopeWeeks = computed(() => patternToWeeks(scopePattern.value))
const scopeText = computed(() => weeksToText(scopeWeeks.value, { prefix: '第' }))
// 标注弹窗固定展示完整 7 天 + 全日制节次行：要标的正是「没排课的星期」，
// 不能按老师班型把周末 / 周中列裁掉（班型为空 => filterVisibleDays 返回全部星期）。
const classForm = computed(() => '')

/** 显示行行号映射：真实节次 -> 压缩表行 period */
const rowPeriodOf = computed(() => {
  const map = new Map()
  for (const p of buildDisplayTimeslots(timeslots.value, classForm.value)) {
    for (let n = Number(p.periodStart ?? p.period); n <= Number(p.periodEnd ?? p.period); n++) {
      map.set(n, Number(p.period))
    }
  }
  return map
})

/** 课表只展示作用周次内的课；未选周次时展示全部 */
const gridItems = computed(() => {
  const items = teacher.value?.items || []
  const sw = scopeWeeks.value
  if (!sw.length) return items
  return items.filter((s) => sw.some((w) => slotOnWeek(s, w)))
})
/** 标注只展示与作用周次有交集的；未选周次时展示全部 */
const gridMarks = computed(() => {
  if (!scopeWeeks.value.length) return dMarks.value
  return dMarks.value.filter((m) => patternsOverlap(m.week_pattern, scopePattern.value))
})

const cellTitle = computed(() => {
  if (!cell.value) return ''
  const d = days.value[cell.value.day - 1] || `周${cell.value.day}`
  const s = cell.value.periodStart
  const e = cell.value.periodEnd
  return `${d} 第${s === e ? s : `${s}-${e}`}节`
})

// ---- 外部导入的「其他」课程：格子弹层里单列，可编辑 / 删除（不参与标签加删） ----
const DAY_LABELS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']

/** 导入来源的标注（extra.source = import，导入确认时由服务端写入） */
function isImportMark(m) {
  return m?.extra?.source === 'import'
}
/** 真实节次 -> 压缩表行号（与格子渲染同口径） */
function rowOf(m) {
  return rowPeriodOf.value.get(Number(m.start_period)) || Number(m.start_period)
}
/** 当前格子里的导入课程（同一格可能有多条，按节次、id 排序） */
const cellImports = computed(() => {
  if (!cell.value) return []
  return dMarks.value
    .filter((m) => isImportMark(m) && Number(m.day_of_week) === cell.value.day && rowOf(m) === cell.value.period)
    .sort((a, b) => Number(a.start_period) - Number(b.start_period) || a.id - b.id)
})
function importMetaText(m) {
  const code = [m.extra?.course_code, m.extra?.section_no].filter(Boolean).join(' ')
  const parts = []
  if (code) parts.push(code)
  parts.push(weeksToText(patternToWeeks(m.week_pattern), { prefix: '第' }) || '未选周次')
  if (m.extra?.location) parts.push(m.extra.location)
  if (m.remark) parts.push(m.remark)
  return parts.join(' · ')
}

/** 节次下拉：真实节次 1..上限（与导入审核页同口径） */
const periodOptions = computed(() => {
  const nums = new Set()
  for (const p of timeslots.value || []) {
    for (let n = Number(p.periodStart ?? p.period); n <= Number(p.periodEnd ?? p.period); n++) {
      if (n >= 1) nums.add(n)
    }
  }
  return (nums.size ? [...nums] : Array.from({ length: 12 }, (_, i) => i + 1)).sort((a, b) => a - b)
})

const editing = ref(null)
const editOpen = ref(false)
const editBusy = ref(false)
const edit = reactive({
  course_name: '', course_code: '', section_no: '', location: '', remark: '',
  day_of_week: 1, start_period: 1, end_period: 1, week_pattern: ''
})
/** 周次选择器上限：总周数，但已存周次超出时放宽，避免旧数据被裁掉 */
const editWeeksTotal = computed(() =>
  Math.max(totalWeeks.value || 24, ...patternToWeeks(edit.week_pattern), 24)
)

function startEditImport(m) {
  editing.value = m
  Object.assign(edit, {
    course_name: m.extra?.course_name || '',
    course_code: m.extra?.course_code || '',
    section_no: m.extra?.section_no || '',
    location: m.extra?.location || '',
    remark: m.remark || '',
    day_of_week: Number(m.day_of_week) || 1,
    start_period: Number(m.start_period) || 1,
    end_period: Number(m.end_period) || Number(m.start_period) || 1,
    week_pattern: m.week_pattern || ''
  })
  editOpen.value = true
}
function onEditStartChange() {
  if (Number(edit.end_period) < Number(edit.start_period)) edit.end_period = Number(edit.start_period)
}

/** 保存导入课程：明细整体覆盖（清空字段也能生效），时间位置变化由服务端重做冲突校验 */
async function saveImport() {
  const m = editing.value
  if (!m) return
  if (!patternToWeeks(edit.week_pattern).length) return ElMessage.warning('请至少选择一个周次')
  editBusy.value = true
  try {
    await api.updateTeacherMark(m.id, {
      semester: m.semester,
      teacher_id: m.teacher_id,
      label: m.label || '其他',
      color: m.color,
      preset: m.preset || 'import',
      day_of_week: Number(edit.day_of_week),
      start_period: Number(edit.start_period),
      end_period: Number(edit.end_period),
      week_pattern: edit.week_pattern,
      remark: edit.remark || '',
      extra: {
        ...(m.extra || {}),
        course_name: edit.course_name.trim(),
        course_code: edit.course_code.trim(),
        section_no: edit.section_no.trim(),
        location: edit.location.trim()
      }
    })
    editOpen.value = false
    popOpen.value = false
    await loadMarks()
    emit('changed')
    ElMessage.success('导入课程已更新')
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '导入课程保存失败')
  } finally {
    editBusy.value = false
  }
}

async function removeImport(m) {
  try {
    await ElMessageBox.confirm(
      `删除导入课程「${m.extra?.course_name || '未命名课程'}」？只删除这条标注，不影响排课数据。`,
      '删除导入课程', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch { return }
  busy.value = true
  try {
    await api.deleteTeacherMark(m.id)
    await loadMarks()
    // 网格重渲染后重新锚定 popover 到同一格
    popRef.value = rootRef.value?.querySelector(`[data-cell="${cell.value.day}-${cell.value.period}"]`) || popRef.value
    emit('changed')
    ElMessage.success('已删除导入课程')
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '导入课程删除失败')
  } finally {
    busy.value = false
  }
}

function onOpen() {
  dSemester.value = props.semester || props.semesters[0] || ''
  dTeacher.value = props.teacherId || ''
  popOpen.value = false
  addingTag.value = false
  cell.value = null
  loadTags()
  if (dSemester.value && dTeacher.value) reload()
}

watch([dSemester, dTeacher], ([s, t]) => {
  popOpen.value = false
  if (s && t) reload()
  else { teacher.value = null; dMarks.value = [] }
})

async function loadTags() {
  try {
    const res = await api.listTeacherMarkTags()
    tagList.value = res.items || []
  } catch { tagList.value = [] }
}

function startAddTag() {
  newTag.label = ''
  newTag.color = '#2563eb'
  addingTag.value = true
}

async function saveTag() {
  const label = newTag.label.trim()
  if (!label) return ElMessage.warning('请填写标签名')
  tagBusy.value = true
  try {
    await api.createTeacherMarkTag({ label, color: newTag.color })
    addingTag.value = false
    await loadTags()
    ElMessage.success(`已添加标签「${label}」`)
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '标签添加失败')
  } finally {
    tagBusy.value = false
  }
}

async function removeTag(t) {
  try {
    await ElMessageBox.confirm(
      `删除标签「${t.label}」？已画在课表上的标注色块不会被清掉。`,
      '删除标签', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch { return }
  try {
    await api.deleteTeacherMarkTag(t.id)
    await loadTags()
    ElMessage.success('标签已删除')
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '标签删除失败')
  }
}

async function reload() {
  loading.value = true
  try {
    const res = await api.schedTeacherTimetables({ semester: dSemester.value, teacher_ids: dTeacher.value })
    days.value = res.days || []
    timeslots.value = res.timeslots || []
    totalWeeks.value = Number(res.total_weeks) || 0
    teacher.value = (res.teachers || [])[0] || { teacher_id: dTeacher.value, teacher_name: '', items: [] }
    // 默认作用周次 = 全学期，点开即可标；收窄周次只影响展示与加删范围
    scopePattern.value = weeksToPattern(Array.from({ length: totalWeeks.value }, (_, i) => i + 1), totalWeeks.value)
    await loadMarks()
  } catch (e) {
    teacher.value = null
    ElMessage.error(e?.response?.data?.detail || '教师课表读取失败')
  } finally {
    loading.value = false
  }
}

async function loadMarks() {
  try {
    const res = await api.listTeacherMarks({ semester: dSemester.value, teacher_id: dTeacher.value })
    dMarks.value = res.items || []
  } catch { dMarks.value = [] }
}

function onCellClick(payload) {
  if (!scopeWeeks.value.length) return ElMessage.warning('请先在上方选择作用周次')
  cell.value = payload
  popRef.value = payload.el
  popOpen.value = true
}

/** 该标签在当前格子的全部标注（同一格同标签可能有多条，按并集处理）；导入的「其他」单独编辑，不参与标签加删 */
function marksAtCell(t) {
  if (!cell.value) return []
  return dMarks.value.filter((m) =>
    m.label === t.label &&
    !isImportMark(m) &&
    Number(m.day_of_week) === cell.value.day &&
    rowOf(m) === cell.value.period
  )
}
function tagWeeks(t) {
  return patternToWeeks(mergePatterns(marksAtCell(t).map((m) => m.week_pattern)))
}
function tagWeeksText(t) {
  return weeksToText(tagWeeks(t), { prefix: '第' })
}
/** 作用周次与该标签已有周次有交集 => 显示「去掉」，否则「加上」 */
function tagOn(t) {
  const have = new Set(tagWeeks(t))
  return scopeWeeks.value.some((w) => have.has(w))
}

async function toggleTag(t) {
  if (!cell.value || !scopeWeeks.value.length) return
  const at = marksAtCell(t)
  const have = new Set(tagWeeks(t))
  const on = tagOn(t)
  const next = new Set(have)
  if (on) scopeWeeks.value.forEach((w) => next.delete(w))
  else scopeWeeks.value.forEach((w) => next.add(w))
  const pattern = weeksToPattern([...next], totalWeeks.value)
  const base = {
    semester: dSemester.value,
    teacher_id: dTeacher.value,
    label: t.label,
    color: t.color,
    preset: t.key,
    day_of_week: cell.value.day,
    start_period: cell.value.periodStart,
    end_period: cell.value.periodEnd,
    remark: '',
    // 多条合并重建时保留首条的课程明细（导入的「其他」标注），后端 update 路径也会自动保留
    ...(at[0]?.extra ? { extra: at[0].extra } : {})
  }
  busy.value = true
  try {
    if (!next.size) {
      for (const m of at) await api.deleteTeacherMark(m.id)
    } else if (at.length === 1) {
      await api.updateTeacherMark(at[0].id, { ...base, week_pattern: pattern })
    } else {
      for (const m of at) await api.deleteTeacherMark(m.id)
      await api.createTeacherMark({ ...base, week_pattern: pattern })
    }
    await loadMarks()
    // 网格重渲染后重新锚定 popover 到同一格
    popRef.value = rootRef.value?.querySelector(`[data-cell="${cell.value.day}-${cell.value.period}"]`) || popRef.value
    emit('changed')
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '标注保存失败')
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.mk-dialog { display: flex; flex-direction: column; gap: 10px; }
.mk-controls { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.ctrl.wide { width: 300px; }
.mk-tags { display: flex; align-items: center; gap: 6px; margin-left: auto; flex-wrap: wrap; }
.mk-legend {
  display: inline-flex; align-items: center; gap: 4px; padding: 2px 8px; border-radius: 4px;
  color: #fff; font-size: 12px; font-weight: 600; white-space: nowrap;
}
.mk-tag-del {
  border: 0; background: rgba(255, 255, 255, 0.25); color: #fff; cursor: pointer;
  width: 15px; height: 15px; line-height: 1; border-radius: 50%; font-size: 12px;
  display: inline-flex; align-items: center; justify-content: center; padding: 0;
  opacity: 0.7; transition: opacity 0.12s, background 0.12s;
}
.mk-tag-del:hover { opacity: 1; background: rgba(0, 0, 0, 0.28); }
.mk-tag-form {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  padding: 8px 10px; border: 1px dashed var(--brand-soft); border-radius: 6px;
  background: var(--brand-softer);
}
.mk-tag-input { width: 200px; }
.mk-tag-tip { font-size: 12px; }
.mk-weeks { display: flex; align-items: flex-start; gap: 10px; }
.mk-label { font-size: 13px; font-weight: 600; padding-top: 4px; white-space: nowrap; }
.mk-hint { font-size: 12px; line-height: 1.6; }
.mk-grid { min-height: 160px; }

.mk-pop-head { display: flex; align-items: center; justify-content: space-between; }
.mk-pop-title { font-size: 13px; font-weight: 600; }
.mk-pop-scope { font-size: 12px; margin: 4px 0 8px; }
.mk-pop-empty { font-size: 12px; padding: 4px 0; }
.mk-pop-row { display: flex; align-items: center; gap: 8px; padding: 4px 0; }
.mk-pop-weeks { flex: 1; font-size: 12px; }
/* 导入的「其他」课程：与标签行分隔，逐条列出课程明细 + 编辑 / 删除 */
.mk-pop-sec {
  margin: 8px 0 2px; padding-top: 6px; border-top: 1px dashed var(--border);
  font-size: 12px; font-weight: 600;
}
.mk-pop-imp { align-items: flex-start; }
.mk-pop-imp .mk-legend { flex: none; margin-top: 1px; }
.mk-pop-imp-name { font-size: 12px; font-weight: 600; word-break: break-all; }
.mk-pop-conflict { color: #f56c6c; font-size: 11px; cursor: help; }

/* 编辑导入课程对话框 */
.mk-edit { display: flex; flex-direction: column; gap: 10px; }
.mk-edit-item { display: flex; align-items: flex-start; gap: 8px; }
.mk-edit-label { flex: none; width: 64px; padding-top: 4px; font-size: 13px; font-weight: 600; }
.mk-edit-item > .el-input { flex: 1; }
.mk-edit-item > .week-picker { flex: 1; }
.mk-edit-pair { flex: 1; display: flex; align-items: center; gap: 6px; }
.mk-edit-pair .el-select { width: 92px; }
.mk-edit-pair .el-input { flex: 1; }
.mk-edit-tip { margin-top: 8px; font-size: 12px; line-height: 1.6; }
</style>