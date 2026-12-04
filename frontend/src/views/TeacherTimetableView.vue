<template>
  <div class="tt-page">
    <div class="tt-bar">
      <div class="toolbar wrap">
        <el-tag size="small" type="warning">教师课表</el-tag>

        <el-select v-model="semester" class="ctrl" placeholder="学期" @change="onSemesterChange">
          <el-option v-for="s in semesters" :key="s" :label="s" :value="s" />
        </el-select>

        <el-select v-model="classForm" class="ctrl" placeholder="班型" @change="query">
          <el-option v-for="o in FORM_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>

        <el-select v-model="picked" class="ctrl wide" multiple filterable collapse-tags clearable
          :max-collapse-tags="2" placeholder="全部有课老师（可按工号 / 姓名筛选）">
          <el-option v-for="o in teacherOptions" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>

        <el-button type="primary" :icon="'Search'" :loading="loading" @click="query">查询</el-button>
        <el-button :icon="'Download'" :loading="zipping" :disabled="!teachers.length" @click="exportZip">
          批量导出简表（zip）
        </el-button>
        <el-button :icon="'PriceTag'" @click="markDialogOpen = true">标注管理</el-button>
        <el-button :icon="'Upload'" @click="importDialogOpen = true">导入外部课表</el-button>

        <span v-if="!loading" class="text-soft stat">
          {{ teachers.length }} 位老师 · {{ marks.length }} 处标注 · 共 {{ totalWeeks }} 周
        </span>
      </div>
    </div>
    <div class="text-soft hint-text">
      按老师查看本学期课表（跨班级合并成一张简表）。点顶部「标注管理」选学期 / 老师 / 周次后，
      在完整 7 天压缩课表上点格子加自定义标签色块（标签可由管理员增删）：只有管理员和这位老师本人可见，
      不写入排课、不参与冲突校验，但会随简表一起导出。「导入外部课表」可批量导入教务系统的教师课表（文件名=工号），
      解析审核后以「其他」标签存为标注，同样不污染排课数据；导入的「其他」课程可在「标注管理」里逐条修改明细 / 周次或删除。
    </div>

    <el-empty v-if="!loading && !teachers.length" description="该学期没有匹配的排课，换个学期或清空老师筛选再看看" />

    <div v-loading="loading" class="teacher-list">
      <div v-for="t in teachers" :key="t.teacher_id" class="panel teacher-card">
        <div class="teacher-head">
          <div class="teacher-title">
            <span class="teacher-name">{{ t.teacher_name }}</span>
            <el-tag size="small" type="info" effect="plain">{{ t.teacher_no }}</el-tag>
            <el-tag size="small" effect="plain">{{ t.session_count }} 节课</el-tag>
            <el-tag v-for="c in t.classes" :key="c.class_id" size="small" type="success" effect="plain">
              {{ c.class_label }}
            </el-tag>
            <span v-for="g in markGroupsOf(t)" :key="g.key" class="mark-chip" :style="{ backgroundColor: g.color }"
              :title="`${g.label}：${g.count} 处标注`">
              {{ g.label }}<template v-if="g.count > 1"> ×{{ g.count }}</template>
            </span>
          </div>
          <div class="teacher-ops">
            <el-button size="small" plain :icon="'Grid'" @click="openFull(t)">查看完整课表</el-button>
            <el-button size="small" plain :icon="'Download'" @click="exportOne(t)">导出简表</el-button>
          </div>
        </div>
        <CompactTimetable class="teacher-body" :items="t.items" :marks="marksOf(t)" :timeslots="timeslots"
          :days="days" max-height="380px" />
      </div>
    </div>

    <!-- 标注管理：顶部共有按钮打开，弹窗内选条件 + 点格子增删标签 -->
    <TeacherMarkDialog v-model="markDialogOpen" :semester="semester" :semesters="semesters"
      :teacher-options="teacherOptions" @changed="loadMarks" />

    <!-- 外部课表导入：多选 xlsx 解析 → 审核编辑 → 落「其他」标注，不写排课数据 -->
    <TeacherMarkImportDialog v-model="importDialogOpen" :semesters="semesters"
      :teacher-options="teacherOptions" :timeslots="timeslots" @changed="onImported" />

    <FullTimetableDialog v-model="fullOpen" :info="fullInfo" :items="fullItems" :marks="fullMarks"
      :timeslots="timeslots" :days="days" :total-weeks="totalWeeks" />
  </div>
</template>

<script setup>
/**
 * 教师课表（管理员专用）：按老师查看本学期课表，并在任意时段叠「本科课程」等色块标注。
 *
 * 数据来源：
 * - /scheduling/teacher-timetables：一次取回多位老师的课（跨班级合并，不重算冲突）；
 * - /scheduling/teacher-marks：本学期的标注；教师账号调用时后端只返回本人那部分。
 * 标注与排课完全解耦 —— 只在这张表和「我的课表」上叠加显示，不写排课记录。
 * 批量导出：每位老师一份 .xlsx 简表（含标注），打成一个 zip。
 */
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import CompactTimetable from '@/components/CompactTimetable.vue'
import FullTimetableDialog from '@/components/FullTimetableDialog.vue'
import TeacherMarkDialog from '@/components/TeacherMarkDialog.vue'
import TeacherMarkImportDialog from '@/components/TeacherMarkImportDialog.vue'
import { CONCENTRATED_FORM, WEEKEND_FORM } from '@/utils/schedule'
import { buildTeacherTimetableZip, teacherCompactXlsx } from '@/utils/exportTeacherBatch'
import { downloadXlsxBuffer } from '@/utils/exportTimetable'

const ALL_FORMS = '__all__'
const FORM_OPTIONS = [
  { label: '全部班型', value: ALL_FORMS },
  ...['全日制', WEEKEND_FORM, CONCENTRATED_FORM].map((f) => ({ label: f, value: f }))
]

const semester = ref('')
const semesters = ref([])
const classForm = ref(ALL_FORMS)
const picked = ref([])
const teacherOptions = ref([])

const days = ref([])
const timeslots = ref([])
const totalWeeks = ref(0)
const teachers = ref([])
const marks = ref([])
const loading = ref(false)
const zipping = ref(false)

/** 某位老师的标注（原始记录，交给简表 / 弹窗各自换算成色块） */
function marksOf(t) {
  return marks.value.filter((m) => Number(m.teacher_id) === Number(t.teacher_id))
}

/** 标题栏标签汇总：同名同色的标注并成一个色块并计数 */
function markGroupsOf(t) {
  const groups = new Map()
  for (const m of marksOf(t)) {
    const key = `${m.label}|${m.color}`
    const g = groups.get(key)
    if (g) g.count += 1
    else groups.set(key, { key, label: m.label, color: m.color || '#64748b', count: 1 })
  }
  return [...groups.values()]
}

async function loadSemesters() {
  try {
    const res = await api.schedSemesters()
    semesters.value = res.items || []
    // 默认最新学期（后端按学期时间逆序返回）
    semester.value = semesters.value[0] || res.current || ''
  } catch { /* 学期加载失败时保持空态 */ }
}

async function loadTeacherOptions() {
  try {
    teacherOptions.value = await api.options('teachers', '', 500)
  } catch { teacherOptions.value = [] }
}

async function loadMarks() {
  try {
    const res = await api.listTeacherMarks({ semester: semester.value })
    marks.value = res.items || []
  } catch { marks.value = [] }
}

function onSemesterChange() {
  picked.value = []
  query()
}

async function query() {
  if (!semester.value) return ElMessage.warning('请先选择学期')
  loading.value = true
  try {
    const res = await api.schedTeacherTimetables({
      semester: semester.value,
      class_form: classForm.value === ALL_FORMS ? '' : classForm.value,
      teacher_ids: picked.value.join(',')
    })
    days.value = res.days || []
    timeslots.value = res.timeslots || []
    totalWeeks.value = Number(res.total_weeks) || 0
    teachers.value = res.teachers || []
  } catch (e) {
    teachers.value = []
    ElMessage.error(e?.response?.data?.detail || '教师课表读取失败')
  } finally {
    loading.value = false
  }
  loadMarks()
}

// ---- 标注管理（顶部共有按钮 → 弹窗内选条件 + 点格子增删自定义标签） ----
const markDialogOpen = ref(false)

// ---- 外部课表导入（落「其他」标注；只有标注没有排课的老师也会出卡片，故连课表一起刷） ----
const importDialogOpen = ref(false)
function onImported() {
  loadMarks()
  query()
}

// ---- 完整课表弹窗 ----
const fullOpen = ref(false)
const fullTeacher = ref(null)
const fullInfo = computed(() => ({
  class_label: `${fullTeacher.value?.teacher_name || ''} 全学期`,
  class_form: '',
  semester: semester.value
}))
const fullItems = computed(() => fullTeacher.value?.items || [])
const fullMarks = computed(() => (fullTeacher.value ? marksOf(fullTeacher.value) : []))

function openFull(t) {
  fullTeacher.value = t
  fullOpen.value = true
}

// ---- 导出 ----
/** 一位老师：直接下 .xlsx */
async function exportOne(t) {
  const { fileName, buffer } = await teacherCompactXlsx({
    teacher: t,
    semester: semester.value,
    timeslots: timeslots.value,
    days: days.value,
    marks: marksOf(t)
  })
  downloadXlsxBuffer(fileName, buffer)
}

/** 全部（或已勾选）老师：每人一份 .xlsx，打成一个 zip */
async function exportZip() {
  const list = teachers.value
  if (!list.length) return ElMessage.warning('没有可导出的老师')
  zipping.value = true
  try {
    const { blob, fileName, count } = await buildTeacherTimetableZip({
      semester: semester.value,
      teachers: list,
      timeslots: timeslots.value,
      days: days.value,
      marks: marks.value
    })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = fileName
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
    ElMessage.success(`已导出 ${count} 位老师的课表简表`)
  } catch (e) {
    ElMessage.error('批量导出失败')
  } finally {
    zipping.value = false
  }
}

onMounted(async () => {
  await loadSemesters()
  loadTeacherOptions()
  await query()
})
</script>

<style scoped>
/* 顶部功能区冻结：app-main 为滚动容器，往下翻老师卡片时工具条始终可点 */
.tt-bar {
  position: sticky;
  top: 0;
  z-index: 30;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  padding: 12px 16px;
}
.tt-bar .toolbar { margin-bottom: 0; }
.hint-text { font-size: 12px; margin: 10px 2px 0; line-height: 1.6; }
.stat { font-size: 12px; }
.wrap { flex-wrap: wrap; }
.ctrl.wide { width: 320px; }

.teacher-list { margin-top: 14px; min-height: 120px; }
.teacher-card { margin-bottom: 14px; }
.teacher-head {
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px;
}
.teacher-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.teacher-name { font-size: 15px; font-weight: 600; }
.mark-chip {
  display: inline-flex; align-items: center; height: 22px; padding: 0 8px;
  border-radius: 4px; color: #fff; font-size: 12px; font-weight: 600;
}
.teacher-ops { margin-left: auto; display: flex; gap: 6px; flex-wrap: wrap; }
</style>
