<template>
  <div class="tq">
    <div class="panel">
      <div class="toolbar wrap">
        <el-tag size="small" type="success" class="mine-tag">我的课表</el-tag>

        <el-select v-model="semester" class="ctrl" placeholder="学期" @change="reload">
          <el-option v-for="s in semesters" :key="s" :label="s" :value="s" />
        </el-select>

        <!-- 班型筛选：默认全部班型，一次列出本学期所有班级 -->
        <el-select v-model="classFormSel" class="ctrl" placeholder="班型" @change="reload">
          <el-option v-for="o in FORM_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>

        <span v-if="!loading" class="text-soft stat">共 {{ classes.length }} 个班级 · {{ totalWeeks }} 周</span>

        <div class="grow" />
        <!-- 教师：本学期本人开课班级 + 我的标注课程聚合进单个 .xlsx（一个班级一张工作表） -->
        <el-button
          v-if="auth.isTeacher"
          :icon="'Download'"
          :loading="exporting"
          :disabled="!classes.length && !marks.length"
          @click="exportMine"
        >
          导出课表
        </el-button>
        <!-- 批量导出班级课表：管理员专用，教师只看到本人相关的遮盖块，导出去没有意义 -->
        <el-button
          v-if="auth.isAdmin"
          :icon="'Download'"
          :loading="zipping"
          :disabled="!classes.length"
          @click="exportZip"
        >
          批量导出班级课表（zip）
        </el-button>
        <!-- 留言板入口：教师看本人留言与回复，管理员看待回复条数 -->
        <el-badge v-if="auth.isTeacher" :is-dot="hasNewReply" type="danger" class="board-badge">
          <el-button :icon="'ChatDotSquare'" plain @click="goBoard">留言板</el-button>
        </el-badge>
        <el-badge v-else-if="boardWaiting > 0" :value="boardWaiting" type="danger" class="board-badge">
          <el-button :icon="'ChatDotSquare'" plain @click="goBoard">留言板</el-button>
        </el-badge>
        <el-button v-else :icon="'ChatDotSquare'" plain @click="goBoard">留言板</el-button>
      </div>
      <div class="text-soft hint-text" :class="{ 'hint-clamp': isMobile && !hintOpen }">
        <template v-if="auth.isTeacher">
          顶部「我的标注课程」单独列出管理员给你加的「本科课程」等占用标注，以及从外部课表导入、带「其他」标识的课程（星期 / 节次 / 周次 / 地点）；
          下方列出本学期本人有课的全部班级，每张表把全部周次压缩成一份简版课表；他人课程只以色块标识时段，不含课程与教师信息。
          标注只有你和管理员可见，不影响排课，且只在顶部「我的标注课程」表显示，不叠加进下方班级课表。工具条「导出课表」把本页全部班级与「我的标注课程」聚合进一个 .xlsx（一个班级一张工作表），与页面看到的一致。
        </template>
        <template v-else>
          默认列出本学期全部班级的简版课表（节次 × 星期，周次已压缩）；点右上角「查看完整课表」按周次逐周展开，「导出简表」下载该班级一份 .xlsx，
          工具条右侧「批量导出班级课表（zip）」把当前学期 + 班型下所有班级一次性打成一个 zip。
          「教师课表」页可按老师查看并在任意时段标注「本科课程」等色块，标注只在课表上叠加，不进入排课数据，但会随简表一起导出。
        </template>
      </div>
      <el-button v-if="isMobile" link type="primary" size="small" class="hint-toggle" @click="hintOpen = !hintOpen">
        {{ hintOpen ? '收起说明' : '展开说明' }}
      </el-button>
    </div>

    <!-- 教师专属：标注课程周次表。标注挂在「教师 + 时段 + 周次」上、不关联班级，
         单独成表放在班级课表上方，且是标注的唯一展示位置（班级简表 / 完整课表不再叠加） -->
    <div v-if="auth.isTeacher && marks.length" class="panel class-card">
      <div class="class-head">
        <div class="class-title">
          <span class="class-name">我的标注课程</span>
          <el-tag size="small" type="warning" effect="plain">{{ marks.length }} 条标注</el-tag>
        </div>
        <span class="text-soft mark-hint">管理员添加的「本科课程」等占用标注，以及带「其他」标识的外部导入课程，不属于排课数据；仅在本表显示，不叠加进下方班级课表与完整课表</span>
      </div>
      <CompactTimetable class="class-body" :items="[]" :marks="marks" :timeslots="timeslots"
        :days="days" max-height="340px" />
    </div>

    <el-empty v-if="!loading && !classes.length" :description="emptyText" />

    <div v-loading="loading" class="class-list">
      <div v-for="cls in classes" :key="cls.class_id" class="panel class-card">
        <div class="class-head">
          <div class="class-title">
            <span class="class-name">{{ cls.class_label }}</span>
            <el-tag v-if="cls.class_form" size="small" effect="plain">{{ cls.class_form }}</el-tag>
            <el-tag size="small" type="info" effect="plain">{{ cls.session_count }} 节课</el-tag>
            <el-tag v-if="auth.isTeacher" size="small" type="success" effect="plain">
              本人 {{ cls.own_count }} 节
            </el-tag>
            <el-tag v-if="cls.student_count" size="small" type="warning" effect="plain">
              {{ cls.student_count }} 人
            </el-tag>
          </div>
          <el-button type="primary" plain size="small" :icon="'Grid'" @click="openFull(cls)">
            查看完整课表
          </el-button>
          <el-button
            v-if="auth.isAdmin"
            plain size="small" :icon="'Download'"
            :disabled="!cls.items?.length"
            @click="exportOne(cls)"
          >
            导出简表
          </el-button>
        </div>
        <!-- 标注只在顶部「我的标注课程」独立表显示，班级简表不叠加 -->
        <CompactTimetable class="class-body" :items="cls.items" :marks="[]" :timeslots="timeslots"
          :days="days" :class-form="cls.class_form" max-height="340px" />
      </div>
    </div>

    <FullTimetableDialog v-model="fullOpen" :info="fullInfo" :items="fullItems" :marks="[]"
      :timeslots="timeslots" :days="days" :total-weeks="totalWeeks" :is-teacher="auth.isTeacher" />
  </div>
</template>

<script setup>
/**
 * 我的课表：默认一次列出本学期所有班级的简版课表（节次 × 星期，全部周次压缩在一张表里）。
 * 数据来自 /scheduling/timetables（后端按班级分组，一次返回）：
 * - 教师：后端强制本人视角，只保留本人有课的班级，他人课程仅返回时间位置（masked，画成色块）；
 * - 管理员：列出该学期全部班级。
 * 班型（全日制 / 非全日制周末班 / 非全日制集中班）作为筛选条件，默认「全部班型」；
 * 星期列与节次合并由每个班级自己的班型决定，所以同一页可以同时放不同班型的表。
 * 每张卡片右上角「查看完整课表」打开弹窗，把该班级本学期按教学周逐周展开成多张网格。
 * 工具条右侧另有「留言板」入口：教师在这里提排课要求/意见，教师只看到本人留言与管理员回复。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { useIsMobile } from '@/composables/useIsMobile'
import { api } from '@/api'
import CompactTimetable from '@/components/CompactTimetable.vue'
import FullTimetableDialog from '@/components/FullTimetableDialog.vue'
import { CONCENTRATED_FORM, WEEKEND_FORM } from '@/utils/schedule'
import { buildClassTimetableZip, downloadClassCompact, downloadMyScheduleXlsx } from '@/utils/exportClassBatch'

/** 班型筛选：__all__ 表示不限制班型（el-select 的选中值不能是空串，否则只显示占位文案） */
const ALL_FORMS = '__all__'
const FORM_OPTIONS = [
  { label: '全部班型', value: ALL_FORMS },
  ...['全日制', WEEKEND_FORM, CONCENTRATED_FORM].map((f) => ({ label: f, value: f }))
]

const auth = useAuthStore()
const router = useRouter()

// ---- 移动端：与桌面同一套网格，手机上横向滑动看星期，节次列固定不动 ----
const isMobile = useIsMobile()
/** 长说明在手机上默认折成两行，点「展开说明」看全文 */
const hintOpen = ref(false)

const semester = ref('')
const classFormSel = ref(ALL_FORMS)
const semesters = ref([])

const classes = ref([])
const timeslots = ref([])
const days = ref([])
const totalWeeks = ref(0)
const loading = ref(false)
const zipping = ref(false)
const exporting = ref(false)
/** 周次标注：后端按角色收敛（教师只返回本人），仅在顶部「我的标注课程」独立表显示 */
const marks = ref([])

async function loadMarks() {
  // 「本科课程」等周次标注：管理员只在「教师课表」页查看，「我的课表」不显示（含导出，保持与页面一致）；
  // 教师本人在「我的课表」可见自己的标注（后端已按角色收敛为仅本人）
  if (!auth.isTeacher) { marks.value = []; return }
  try {
    const res = await api.listTeacherMarks({ semester: semester.value })
    marks.value = res.items || []
  } catch { marks.value = [] }
}

// ---- 完整课表弹窗：直接复用列表里已取到的该班级排课记录 ----
const fullOpen = ref(false)
const fullClass = ref(null)
const fullInfo = computed(() => ({ ...(fullClass.value || {}), semester: semester.value }))
const fullItems = computed(() => fullClass.value?.items || [])

function openFull(cls) {
  fullClass.value = cls
  fullOpen.value = true
}

// ---- 留言板入口：教师显示「有新回复」红点，管理员显示待回复条数 ----
const boardWaiting = ref(0)
const hasNewReply = ref(false)

function goBoard() {
  router.push('/board')
}

async function loadBoardBadge() {
  try {
    const res = await api.boardSummary()
    boardWaiting.value = res.waiting || 0
    // 已读时间与留言板页面共用同一个 localStorage key
    const seen = Number(localStorage.getItem(`board_seen_${auth.user?.username || 'anon'}`) || 0)
    const latest = res.latest_reply_at ? new Date(res.latest_reply_at).getTime() : 0
    hasNewReply.value = auth.isTeacher && latest > seen
  } catch { /* 角标失败不影响课表展示 */ }
}

const emptyText = computed(() =>
  auth.isTeacher
    ? '本学期暂无本人课程的排课，可换个学期或把班型切回「全部班型」再看看'
    : '该学期暂无排课数据'
)

/** 学期下拉：默认最新学期（后端 items 已按学期时间逆序返回，第一项就是最新） */
async function loadSemesters() {
  try {
    const res = await api.schedSemesters()
    semesters.value = res.items || []
    semester.value = semesters.value[0] || res.current || ''
  } catch { /* 学期加载失败时保持空态 */ }
}

/** 一次取回本学期全部班级的课表（后端按班级分组，教师视角已做遮盖与筛选） */
async function reload() {
  loading.value = true
  try {
    const res = await api.schedClassTimetables(
      semester.value,
      classFormSel.value === ALL_FORMS ? '' : classFormSel.value
    )
    classes.value = res.classes || []
    timeslots.value = res.timeslots || []
    days.value = res.days || []
    totalWeeks.value = Number(res.total_weeks) || 0
  } catch {
    classes.value = []
  } finally {
    loading.value = false
  }
  // 标注跟着学期走，课表先到、标注后补：拿不到标注只是少几个色块，不影响课表
  loadMarks()
}

// ---- 批量导出：与页面看到完全一致的班级简表 zip（管理员专用） ----
async function exportZip() {
  if (!classes.value.length) return ElMessage.warning('没有可导出的班级')
  zipping.value = true
  try {
    const { blob, fileName, count } = await buildClassTimetableZip({
      semester: semester.value,
      classes: classes.value,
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
    ElMessage.success(`已导出 ${count} 个班级的课表简表`)
  } catch {
    ElMessage.error('批量导出失败')
  } finally {
    zipping.value = false
  }
}

/** 单个班级 .xlsx 简表下载（管理员） */
async function exportOne(cls) {
  if (!cls?.items?.length) return ElMessage.warning('该班级暂无可导出的排课')
  try {
    await downloadClassCompact({
      cls,
      semester: semester.value,
      timeslots: timeslots.value,
      days: days.value,
      marks: marks.value
    })
  } catch (e) {
    ElMessage.error(e.message || '导出失败')
  }
}

/** 教师导出课表：本页全部班级 + 我的标注课程 → 单个 .xlsx（一个班级一张工作表） */
async function exportMine() {
  if (!classes.value.length && !marks.value.length) return ElMessage.warning('没有可导出的课表')
  exporting.value = true
  try {
    await downloadMyScheduleXlsx({
      semester: semester.value,
      teacherName: auth.user?.full_name || auth.user?.username || '',
      classes: classes.value,
      timeslots: timeslots.value,
      days: days.value,
      marks: marks.value
    })
    ElMessage.success(`已导出 ${classes.value.length} 个班级的课表（单个 Excel）`)
  } catch {
    ElMessage.error('导出课表失败')
  } finally {
    exporting.value = false
  }
}

onMounted(async () => {
  loadBoardBadge()
  await loadSemesters()
  await reload()
})
</script>

<style scoped>
.hint-text { font-size: 12px; margin-top: 8px; line-height: 1.6; }
.stat { font-size: 12px; }
/* 留言板按钮：给角标留出右边距，避免数字贴边 */
.board-badge { margin-right: 8px; }
/* ctrl 宽度走全局 .ctrl（200px） */

/* 班级卡片列表：每个班级一张简版课表 */
.class-list { margin-top: 14px; min-height: 120px; }
.class-card { margin-bottom: 14px; }
.class-head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.class-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-right: auto; }
.class-name { font-size: 15px; font-weight: 600; }
.mark-hint { font-size: 12px; }

/* ---------- 移动端 ---------- */
.hint-clamp {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
}
.hint-toggle { margin-top: 4px; padding: 0; }
@media (max-width: 768px) {
  /* 头部已有页面标题，工具条里的同名标签收起省空间 */
  .mine-tag { display: none; }
  .class-list { margin-top: 10px; }
  .class-card { margin-bottom: 10px; }
  .class-name { font-size: 14px; }
  /* 卡片头部：标题占满一行，操作按钮另起一行靠右 */
  .class-title { margin-right: 0; flex-basis: 100%; }
  .mark-hint { flex-basis: 100%; }
}
</style>
