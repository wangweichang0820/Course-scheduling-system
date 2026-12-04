<template>
  <el-dialog v-model="visible" title="导入外部课表" width="1180px" top="4vh" destroy-on-close @open="onOpen">
    <!-- 第一步：选文件（文件名主干 = 教师工号，可多选） -->
    <div v-if="step === 'select'" class="mi-select">
      <el-upload drag multiple accept=".xlsx" :auto-upload="false" :limit="200" v-model:file-list="uploadList"
        :on-exceed="onExceed" class="mi-upload">
        <el-icon class="el-icon--upload"><UploadFilled /></el-icon>
        <div class="el-upload__text">把课表文件拖到这里，或 <em>点击选择</em>（可多选 .xlsx）</div>
        <template #tip>
          <div class="el-upload__tip">
            文件名即教师工号（如 1078.xlsx）；文件为教务系统导出的教师课表：
            首行标题含学年学期，表头为星期，首列为「第N节 + 时间」，课程格含课号 / 课程名 / 周次 / 地点。
          </div>
        </template>
      </el-upload>
      <div class="text-soft mi-hint">
        导入的课程以「其他」标签存为教师周次标注，集中显示在教师端「我的课表 → 我的标注课程」里；
        不写入教学任务与排课数据，但会与系统排课单做教师时间冲突校验（老师不能同时在两个班级授课）。
        解析后先审核编辑，确认后才落库。
      </div>
    </div>

    <!-- 第二步：审核确认 -->
    <div v-else class="mi-review">
      <div class="mi-files">
        <div v-for="f in filesMeta" :key="f.file_index" class="mi-file"
          :class="{ 'mi-file-bad': f.errors.length }">
          <span class="mi-file-name">{{ f.file }}</span>
          <el-tag size="small" :type="f.teacher_id ? 'success' : 'danger'" effect="plain">
            {{ f.teacher_id ? `${f.teacher_name}（${f.teacher_no}）` : `工号 ${f.teacher_no} 未匹配` }}
          </el-tag>
          <el-tag size="small" type="info" effect="plain">{{ f.semester_guess || '学期待指定' }}</el-tag>
          <span class="text-soft mi-file-count">{{ rowCountOf(f.file_index) }} 条课程</span>
          <span v-for="(err, ei) in f.errors" :key="ei" class="mi-file-err">{{ err }}</span>
        </div>
      </div>

      <div class="mi-toolbar">
        <span class="mi-conflict-count">时间冲突 {{ conflictCount }} 条</span>
        <span class="text-soft mi-file-count">工号未匹配 {{ unmatchedCount }} 条</span>
        <el-button size="small" type="danger" plain :disabled="!unmatchedCount" @click="removeUnmatched">
          一键删除未匹配（{{ unmatchedCount }}）
        </el-button>
      </div>

      <el-table :data="rows" size="small" border max-height="48vh" :row-class-name="rowClass">
        <el-table-column label="教师" width="150">
          <template #default="{ row }">
            <el-select v-model="row.teacher_id" size="small" filterable placeholder="选择教师">
              <el-option v-for="o in teacherOptions" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="学期" width="140">
          <template #default="{ row }">
            <el-select v-model="row.semester" size="small" placeholder="学期">
              <el-option v-for="s in semesters" :key="s" :label="s" :value="s" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="课程名" min-width="130">
          <template #default="{ row }">
            <el-input v-model="row.course_name" size="small" placeholder="课程名" />
          </template>
        </el-table-column>
        <el-table-column label="课号" width="104">
          <template #default="{ row }">
            <el-input v-model="row.course_code" size="small" placeholder="课号" />
          </template>
        </el-table-column>
        <el-table-column label="课序号" width="76">
          <template #default="{ row }">
            <el-input v-model="row.section_no" size="small" placeholder="序号" />
          </template>
        </el-table-column>
        <el-table-column label="星期" width="86">
          <template #default="{ row }">
            <el-select v-model="row.day_of_week" size="small">
              <el-option v-for="d in 7" :key="d" :label="DAY_LABELS[d - 1]" :value="d" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="节次" width="130">
          <template #default="{ row }">
            <div class="mi-periods">
              <el-select v-model="row.start_period" size="small" @change="onStartChange(row)">
                <el-option v-for="p in periodOptions" :key="p" :label="`第${p}节`" :value="p" />
              </el-select>
              <span class="text-soft">-</span>
              <el-select v-model="row.end_period" size="small">
                <el-option v-for="p in periodOptions" :key="p" :label="`第${p}节`" :value="p" />
              </el-select>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="周次" width="120">
          <template #default="{ row }">
            <el-popover trigger="click" :width="330" placement="left">
              <template #reference>
                <el-button size="small" :type="row.week_pattern ? 'default' : 'danger'"
                  :plain="!row.week_pattern" class="mi-week-btn">
                  {{ weeksTextOf(row) || '选择周次' }}
                </el-button>
              </template>
              <WeekPicker v-model="row.week_pattern" :total="weeksTotalOf(row)" />
            </el-popover>
          </template>
        </el-table-column>
        <el-table-column label="地点" min-width="150">
          <template #default="{ row }">
            <el-input v-model="row.location" size="small" placeholder="上课地点" />
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tooltip v-if="rowConflicts(row)" placement="top"
              :content="row.conflicts.map((c) => c.message).join('；')">
              <el-tag size="small" type="danger" effect="dark">冲突</el-tag>
            </el-tooltip>
            <el-tag v-else-if="row.duplicate" size="small" type="warning" effect="plain"
              title="同学期同教师同时段同课程已存在「其他」标注，继续导入会产生重复">重复</el-tag>
            <el-tooltip v-else-if="rowInvalid(row)" :content="invalidReason(row)" placement="top">
              <el-tag size="small" type="danger" effect="plain">待完善</el-tag>
            </el-tooltip>
            <el-tag v-else size="small" type="success" effect="plain">就绪</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="64" fixed="right">
          <template #default="{ $index }">
            <el-button size="small" link type="danger" @click="rows.splice($index, 1)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div class="text-soft mi-hint">
        导入后统一打「其他」标签（琥珀色），课程名 / 课号 / 周次 / 地点随标注显示在教师课表与「我的标注课程」表里；
        标「冲突」的行与系统排课教师时间重叠（同星期/节次/周次），须调整周次/节次/教师或删除后才能导入；
        标「重复」的行建议删除，标「待完善」的行需补齐后才能导入；
        工号未匹配的行可点「一键删除未匹配」批量清除，只保留能匹配到教师的数据。
      </div>
    </div>

    <template #footer>
      <template v-if="step === 'select'">
        <el-button @click="visible = false">取消</el-button>
        <el-button type="primary" :loading="parsing" :disabled="!uploadList.length" @click="parse">
          解析预览（{{ uploadList.length }} 个文件）
        </el-button>
      </template>
      <template v-else>
        <el-button :disabled="importing" @click="step = 'select'">上一步</el-button>
        <span class="text-soft mi-foot-stat">{{ rows.length }} 条 · 就绪 {{ readyCount }} 条</span>
        <el-button type="primary" :loading="importing" :disabled="!rows.length" @click="confirm">
          确认导入（{{ rows.length }}）
        </el-button>
      </template>
    </template>
  </el-dialog>
</template>

<script setup>
/**
 * 外部课表导入（管理员）：两步走 ——
 * 1. 多选 .xlsx（文件名主干=教师工号），后端统一解析成预览行；
 * 2. 表格里逐行审核：教师 / 学期 / 课程明细 / 星期节次 / 周次 / 地点都可改，可删行，
 *    确认后批量落「其他」标注（课程明细存 extra JSON），不写任何排课数据。
 */
import { computed, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { UploadFilled } from '@element-plus/icons-vue'
import { api } from '@/api'
import WeekPicker from '@/components/WeekPicker.vue'
import { patternToWeeks, weeksToText } from '@/utils/weeks'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  semesters: { type: Array, default: () => [] },
  teacherOptions: { type: Array, default: () => [] },
  /** 页面当前学期的节次配置（节次下拉用） */
  timeslots: { type: Array, default: () => [] }
})
const emit = defineEmits(['update:modelValue', 'changed'])
const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v)
})

const DAY_LABELS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']

const step = ref('select')
const uploadList = ref([])
const parsing = ref(false)
const importing = ref(false)
const filesMeta = ref([])
const rows = ref([])
/** 学期 code -> 总周数（周次选择器上限用） */
const semesterWeeks = ref({})

const periodOptions = computed(() => {
  const nums = (props.timeslots || []).map((t) => Number(t.period)).filter((n) => n >= 1)
  return nums.length ? nums.sort((a, b) => a - b) : [1, 2, 3, 4, 5, 6, 7]
})
const readyCount = computed(() => rows.value.filter((r) => !rowInvalid(r) && !rowConflicts(r)).length)
const unmatchedCount = computed(() => rows.value.filter((r) => !Number(r.teacher_id)).length)
const conflictCount = computed(() => rows.value.filter(rowConflicts).length)

function onOpen() {
  step.value = 'select'
  uploadList.value = []
  filesMeta.value = []
  rows.value = []
  loadSemesterWeeks()
}

async function loadSemesterWeeks() {
  try {
    const res = await api.list('semesters', { page: 1, page_size: 100 })
    const map = {}
    for (const s of res.items || []) map[s.code] = Number(s.weeks) || 24
    semesterWeeks.value = map
  } catch { /* 读不到就用位图长度兜底 */ }
}

function onExceed() {
  ElMessage.warning('一次最多选择 200 个文件')
}

/** 批量清除工号未匹配的行：只保留已匹配教师的数据，同时清理无剩余行的未匹配文件摘要 */
async function removeUnmatched() {
  const n = unmatchedCount.value
  if (!n) return
  try {
    await ElMessageBox.confirm(
      `将删除 ${n} 条工号未匹配的课程行，仅保留已匹配教师的数据。是否继续？`,
      '批量删除未匹配',
      { type: 'warning', confirmButtonText: '全部删除', cancelButtonText: '取消' }
    )
  } catch { return }
  rows.value = rows.value.filter((r) => Number(r.teacher_id))
  filesMeta.value = filesMeta.value.filter((f) => f.teacher_id || rowCountOf(f.file_index) > 0)
  ElMessage.success(`已删除 ${n} 条未匹配数据`)
}

function rowCountOf(fi) {
  return rows.value.filter((r) => r.file_index === fi).length
}

async function parse() {
  const files = uploadList.value.map((f) => f.raw).filter(Boolean)
  if (!files.length) return ElMessage.warning('请先选择课表文件')
  parsing.value = true
  try {
    const res = await api.importTeacherMarksPreview(files)
    filesMeta.value = res.files || []
    rows.value = (res.items || []).map((r, i) => ({ ...r, _uid: i }))
    step.value = 'review'
    if (!rows.value.length) ElMessage.warning('没有解析到课程，请检查文件格式或文件摘要里的错误')
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '课表解析失败')
  } finally {
    parsing.value = false
  }
}

function weeksTextOf(row) {
  return weeksToText(patternToWeeks(row.week_pattern), { prefix: '第', unit: '周' })
}

/** 周次上限：优先学期配置，其次位图长度，兜底 24 */
function weeksTotalOf(row) {
  return Math.max(semesterWeeks.value[row.semester] || 0, (row.week_pattern || '').length, 24)
}

function onStartChange(row) {
  if (Number(row.end_period) < Number(row.start_period)) row.end_period = row.start_period
}

function rowInvalid(row) {
  return !Number(row.teacher_id) || !row.semester || !String(row.course_name || '').trim()
    || !patternToWeeks(row.week_pattern).length
    || Number(row.end_period) < Number(row.start_period)
}

/** 与系统排课单的教师时间冲突（预览附载 + 编辑后实时复核） */
function rowConflicts(row) {
  return (row.conflicts || []).length
}

// 审核页编辑教师/学期/星期/节次/周次后防抖 600ms 复核冲突；
// 结果无变化不写回，避免 deep watch 自激循环
let conflictTimer = null
watch(rows, () => {
  if (step.value !== 'review' || !rows.value.length) return
  clearTimeout(conflictTimer)
  conflictTimer = setTimeout(recheckConflicts, 600)
}, { deep: true })

async function recheckConflicts() {
  if (step.value !== 'review' || !rows.value.length) return
  try {
    const res = await api.checkTeacherMarkConflicts(rows.value.map((r) => ({
      teacher_id: Number(r.teacher_id) || 0,
      semester: r.semester || '',
      day_of_week: Number(r.day_of_week) || 1,
      start_period: Number(r.start_period) || 1,
      end_period: Number(r.end_period) || 1,
      week_pattern: r.week_pattern || ''
    })))
    const lists = res.conflicts || []
    rows.value.forEach((r, i) => {
      const next = lists[i] || []
      if (JSON.stringify(next) !== JSON.stringify(r.conflicts || [])) r.conflicts = next
    })
  } catch { /* 复核失败不阻断审核，确认导入时服务端兜底校验 */ }
}

function invalidReason(row) {
  if (!Number(row.teacher_id)) return '未指定教师'
  if (!row.semester) return '未指定学期'
  if (!String(row.course_name || '').trim()) return '课程名为空'
  if (!patternToWeeks(row.week_pattern).length) return '未选择周次'
  return '结束节次小于开始节次'
}

function rowClass({ row }) {
  if (rowInvalid(row)) return 'mi-row-bad'
  return rowConflicts(row) ? 'mi-row-conflict' : ''
}

async function confirm() {
  const bad = rows.value.filter(rowInvalid)
  if (bad.length) {
    return ElMessage.warning(`还有 ${bad.length} 行信息不完整（标「待完善」），请补齐或删除后再导入`)
  }
  const conf = rows.value.filter(rowConflicts)
  if (conf.length) {
    return ElMessage.warning(`还有 ${conf.length} 行与系统排课存在教师时间冲突（标「冲突」），请调整周次/节次/教师或删除后再导入`)
  }
  importing.value = true
  try {
    const items = rows.value.map((r) => ({
      teacher_id: Number(r.teacher_id),
      semester: r.semester,
      course_name: String(r.course_name || '').trim(),
      course_code: String(r.course_code || '').trim(),
      section_no: String(r.section_no || '').trim(),
      day_of_week: Number(r.day_of_week),
      start_period: Number(r.start_period),
      end_period: Number(r.end_period),
      week_pattern: r.week_pattern,
      location: String(r.location || '').trim(),
      remark: String(r.remark || '').trim(),
      source_file: r.file || ''
    }))
    const res = await api.importTeacherMarksConfirm(items)
    ElMessage.success(`已导入 ${res.count} 条「其他」标注课程`)
    emit('changed')
    visible.value = false
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '导入失败')
  } finally {
    importing.value = false
  }
}
</script>

<style scoped>
.mi-select { display: flex; flex-direction: column; gap: 10px; }
.mi-upload { width: 100%; }
.mi-hint { font-size: 12px; line-height: 1.7; }
.mi-review { display: flex; flex-direction: column; gap: 10px; }
.mi-toolbar { display: flex; align-items: center; justify-content: flex-end; gap: 10px; }
.mi-conflict-count { font-size: 12px; color: #f56c6c; font-weight: 600; }
.mi-files { display: flex; flex-direction: column; gap: 6px; }
.mi-file {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: #f8fafc;
}
.mi-file-bad { border-color: #fca5a5; background: #fef2f2; }
.mi-file-name { font-size: 13px; font-weight: 600; }
.mi-file-count { font-size: 12px; }
.mi-file-err { font-size: 12px; color: #dc2626; }
.mi-periods { display: flex; align-items: center; gap: 4px; }
.mi-periods .el-select { width: 76px; }
.mi-week-btn { width: 100%; }
.mi-foot-stat { font-size: 12px; margin: 0 10px; }
:deep(.mi-row-bad) { background: #fef2f2; }
:deep(.mi-row-conflict) { background: #fff1f0; }
</style>