<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">学年学期与校历</h2>
        <div class="page-subtitle">
          {{ readonly
            ? '查看学期周数与节假日校历（只读）'
            : '维护学年学期、节假日与校历周次；长假期可在「周次维护」里顺延周次（假期不计教学周次）' }}
        </div>
      </div>
      <div style="display: flex; gap: 8px; align-items: center">
        <el-button :icon="'Aim'" @click="backToCurrentMonth">回到本月</el-button>
        <!-- 节假日按年份维护、周次顺延按学期维护，入口统一放页面右上角 -->
        <el-button v-if="!readonly" :icon="'Clock'" @click="openWeeksPanel">周次维护</el-button>
        <el-button v-if="!readonly" :icon="'Calendar'" @click="openHolidayPanel">节假日维护</el-button>
        <el-button v-if="!readonly" type="primary" :icon="'Plus'" @click="openCreate">新增学期</el-button>
      </div>
    </div>

    <div class="panel cal-panel">
      <!-- 学期滑窗：可左右滑动查看全部学期（教师只读，双击不进入编辑） -->
      <SemesterSlider ref="sliderRef" :semesters="semesterRows" :active-code="semester" :readonly="readonly"
        @select="switchSemester" @edit="openEdit" />

      <!-- 校历：学期内所有月份平铺展示，当前月高亮 -->
      <MonthCalendarGrid ref="gridRef" :months="months" :loading="loading" :readonly="readonly" />
    </div>

    <!-- 学期编辑弹窗 -->
    <el-dialog v-model="dialogVisible" :title="editing ? '编辑学期' : '新增学期'" width="520px">
      <el-form :model="form" label-width="92px">
        <el-form-item label="学年" required>
          <el-input v-model="form.academic_year" placeholder="如 2026-2027" />
        </el-form-item>
        <el-form-item label="季节" required>
          <el-radio-group v-model="form.term_name">
            <el-radio-button v-for="s in SEASONS" :key="s" :value="s">{{ s }}</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="学期标识">
          <el-input :model-value="codePreview" disabled />
          <div class="text-soft" style="font-size: 12px">由学年与季节自动生成</div>
        </el-form-item>
        <el-form-item label="总周数" required>
          <el-input-number v-model="form.weeks" :min="1" :max="30" style="width: 100%" />
        </el-form-item>
        <el-form-item label="开学日期">
          <el-date-picker v-model="form.start_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
          <div class="text-soft" style="font-size: 12px">
            用于换算周次对应日期与校历，建议填某周的周一；不填则无法显示周次
          </div>
        </el-form-item>
        <el-form-item label="结束日期">
          <el-date-picker v-model="form.end_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
          <div class="text-soft" style="font-size: 12px">建议覆盖完整教学周期（含考试周）；不填则无法判定「当前学期」</div>
        </el-form-item>
        <el-form-item label="设为当前">
          <el-switch v-model="form.is_current" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div style="display: flex; justify-content: space-between; align-items: center">
          <el-button v-if="editing" type="danger" :icon="'Delete'" @click="removeSem">删除学期</el-button>
          <span v-else />
          <div style="display: flex; gap: 10px">
            <el-button @click="dialogVisible = false">取消</el-button>
            <el-button type="primary" :loading="saving" @click="submit">保存</el-button>
          </div>
        </div>
      </template>
    </el-dialog>

    <HolidayManagerDialog ref="holidayRef" v-model="holidayVisible" @changed="loadCalendar" />
    <WeeksMaintDialog v-model="weeksVisible" :semester="semester" @saved="onWeeksSaved" />
  </div>
</template>

<style scoped>
/* 滑窗与校历收进同一张卡片，与系统其它页面的容器风格一致 */
.cal-panel { padding: 16px 16px 10px; }
@media (max-width: 768px) {
  .cal-panel { padding: 12px 10px 8px; }
}
</style>

<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api'
import { useAuthStore } from '@/stores/auth'
import SemesterSlider from '@/components/SemesterSlider.vue'
import MonthCalendarGrid from '@/components/MonthCalendarGrid.vue'
import HolidayManagerDialog from '@/components/HolidayManagerDialog.vue'
import WeeksMaintDialog from '@/components/WeeksMaintDialog.vue'

const SEASONS = ['秋季', '春季', '夏季']

const auth = useAuthStore()
/** 教师角色只读：学期与节假日由管理员维护 */
const readonly = computed(() => auth.isTeacher)

const loading = ref(false)
const saving = ref(false)
const semesterRows = ref([])
const semester = ref('')
const months = ref([])

const sliderRef = ref(null)
const gridRef = ref(null)
const holidayRef = ref(null)

const dialogVisible = ref(false)
const editing = ref(false)
const form = ref({})
const holidayVisible = ref(false)
const weeksVisible = ref(false)

/** 本地当天日期（YYYY-MM-DD） */
function todayStr() {
  const d = new Date()
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

/** 找出开学/结束日期覆盖今天的学期（两者齐全才算覆盖） */
function findSemesterCoveringToday(rows) {
  const t = todayStr()
  return rows.find((r) => r.start_date && r.end_date && r.start_date <= t && t <= r.end_date) || null
}

const codePreview = computed(() => {
  const year = (form.value.academic_year || '').trim()
  const season = form.value.term_name || ''
  if (!year) return ''
  return season ? `${year} ${season}` : year
})

function switchSemester(code) {
  if (semester.value === code) return
  semester.value = code
  loadCalendar()
}

/** 回到本月：当前学期不含今天时，先自动切到覆盖今天的学期再滚动定位 */
async function backToCurrentMonth() {
  const covering = findSemesterCoveringToday(semesterRows.value)
  if (!covering) {
    ElMessage.info('没有任何学期的开学/结束日期覆盖本月，请先完善学期日期')
    return
  }
  if (covering.code !== semester.value) {
    semester.value = covering.code
    await loadCalendar()
    await nextTick()
  }
  const ok = gridRef.value?.gotoCurrentMonth()
  if (!ok) ElMessage.info('当前月份不在该学期校历范围内')
}

async function loadSemesters() {
  const res = await api.list('semesters', { page: 1, page_size: 100, sort_by: 'code', sort_order: 'asc' })
  // 按开学时间正序展示；未设开学日期的排在最后，开学日期相同再按学期标识排
  semesterRows.value = [...res.items].sort((a, b) => {
    const sa = a.start_date || '9999-12-31'
    const sb = b.start_date || '9999-12-31'
    if (sa !== sb) return sa < sb ? -1 : 1
    return (a.code || '') < (b.code || '') ? -1 : 1
  })
  const codes = res.items.map((r) => r.code).filter(Boolean)
  if (!codes.includes(semester.value)) {
    // 初始默认：优先选覆盖今天的学期，其次标记为「当前」的学期，最后取第一个
    const covering = findSemesterCoveringToday(res.items)
    const cur = res.items.find((r) => r.is_current)
    semester.value = (covering?.code || cur?.code || codes[0]) || ''
  }
}

async function loadCalendar() {
  if (!semester.value) return
  loading.value = true
  try {
    const res = await api.schedCalendar(semester.value)
    // 双保险：剔除整月不在学期范围内的月份
    months.value = (res.months || []).filter((m) => m.days.some((d) => d.in_term))
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editing.value = false
  const y = new Date().getFullYear()
  form.value = {
    academic_year: `${y}-${y + 1}`,
    term_name: '秋季',
    weeks: 20,
    is_current: 0,
    start_date: '',
    end_date: ''
  }
  dialogVisible.value = true
}

function openEdit(row) {
  if (readonly.value) return
  editing.value = true
  form.value = { ...row }
  dialogVisible.value = true
}

async function submit() {
  saving.value = true
  try {
    if (editing.value) await api.update('semesters', form.value.id, form.value)
    else await api.create('semesters', form.value)
    ElMessage.success('保存成功')
    dialogVisible.value = false
    await loadSemesters()
    await loadCalendar()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

async function removeSem() {
  await ElMessageBox.confirm(
    `确定删除学期「${form.value.code}」吗？相关排课数据的学期归属可能失效。`,
    '提示',
    { type: 'warning' }
  )
  await api.remove('semesters', form.value.id)
  ElMessage.success('已删除')
  dialogVisible.value = false
  await loadSemesters()
  await loadCalendar()
}

/** 默认年份取当前学期校历里天数最多的那一年：秋季多在开学年，春季多在结束年 */
function semesterHolidayYear() {
  const days = {}
  for (const m of months.value) {
    days[m.year] = (days[m.year] || 0) + m.days.filter((d) => d.in_term).length
  }
  const best = Object.entries(days).sort((a, b) => b[1] - a[1])[0]
  return best ? Number(best[0]) : new Date().getFullYear()
}

function openHolidayPanel() {
  if (readonly.value) return
  holidayRef.value?.setYear(semesterHolidayYear())
  holidayVisible.value = true
}

/** 周次维护：保存后学期结束日期可能顺延，学期列表与校历都要刷新 */
function openWeeksPanel() {
  if (readonly.value) return
  if (!semester.value) {
    ElMessage.info('请先选择学期')
    return
  }
  weeksVisible.value = true
}

async function onWeeksSaved() {
  await loadSemesters()
  await loadCalendar()
}

onMounted(async () => {
  await loadSemesters()
  await loadCalendar()
  nextTick(() => gridRef.value?.gotoCurrentMonth())
})
</script>
