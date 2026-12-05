<template>
  <div>
    <div class="panel" style="padding-top: 12px">
      <div class="toolbar">
        <template v-if="isTeachingTask">
          <el-select v-model="taskFilters.semester" placeholder="学期" clearable filterable
            style="width: 180px" @change="reload">
            <el-option v-for="o in taskSemesters" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
          <el-input v-model="taskFilters.course_keyword" placeholder="课程名称/代码" clearable
            style="width: 180px" @keyup.enter="reload" @clear="reload" />
          <el-input v-model="taskFilters.section_no" placeholder="课序号" clearable
            style="width: 110px" @keyup.enter="reload" @clear="reload" />
          <el-select v-model="taskFilters.teacher_id" placeholder="授课老师" clearable filterable
            style="width: 190px" @change="reload">
            <el-option v-for="o in taskTeachers" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </template>
        <template v-else>
          <el-input v-model="keyword" placeholder="输入关键词搜索" clearable style="width: 220px"
            @keyup.enter="reload" @clear="reload" />
          <el-select v-for="f in filterFields" :key="f.key" v-model="filters[f.key]" :placeholder="f.label"
            clearable filterable style="width: 170px" @change="reload"
            @visible="(opened) => opened && ensureFilterOptions(f)">
            <el-option v-for="o in optionsOf(f)" :key="o.value ?? o" :label="o.label ?? o" :value="o.value ?? o" />
          </el-select>
        </template>
        <el-button :icon="'Search'" @click="reload">查询</el-button>
        <el-button :icon="'RefreshLeft'" @click="resetFilters">重置</el-button>
        <div class="grow" />
        <el-button v-if="isAdmin" type="primary" :icon="'Plus'" @click="openCreate">新增</el-button>
        <!-- 教学任务的 Excel 导入统一在「教学任务 → 导入与确认」页（三个班型共用一个入口），子菜单页不再放导入 -->
        <el-button v-if="isAdmin && entity !== 'teaching_task'" :icon="'Upload'"
          @click="importVisible = true">导入 Excel</el-button>
        <el-button :icon="'Download'" :loading="exporting" @click="exportExcel">导出 Excel</el-button>
        <el-button v-if="isAdmin" type="danger" plain :icon="'Delete'" :disabled="!selection.length"
          @click="bulkDelete">批量删除</el-button>
      </div>

      <el-table v-loading="loading" :data="rows" border stripe
        :height="isMobile ? 'calc(100vh - 320px)' : 'calc(100vh - 240px)'"
        :class="{ 'tt-table': isTeachingTask, 'wrap-table': entity === 'student' }"
        @selection-change="(v) => (selection = v)">
        <el-table-column v-if="isAdmin" type="selection" width="46" />
        <el-table-column v-for="c in columns" :key="c.prop" :label="c.label" :min-width="c.minWidth"
          :align="c.align || 'left'" :show-overflow-tooltip="!c.wrap" :class-name="c.wrap ? 'cell-wrap' : ''">
          <template #default="{ row, $index }">
            <!-- 教学任务专属排版：学期紧凑两行、课程号+名称、选课限制软标签、备注完整多行 -->
            <div v-if="c.kind === 'semester'" class="tt-semester">
              <span class="tt-term">{{ semParts(row.semester).term }}</span>
              <span v-if="semParts(row.semester).season" class="tt-season">{{ semParts(row.semester).season }}</span>
            </div>
            <div v-else-if="c.kind === 'course'" class="tt-course">
              <span v-if="row.course_code" class="tt-course-code">{{ row.course_code }}</span>
              <span class="tt-course-name">{{ row.course_name || '—' }}</span>
            </div>
            <div v-else-if="c.kind === 'teachers'" class="tt-teachers">
              <span class="tt-teacher-main">{{ row.teacher_name || '—' }}</span>
              <span v-if="row.teacher2_name" class="tt-teacher-co">{{ row.teacher2_name }}</span>
            </div>
            <span v-else-if="c.kind === 'restriction'" class="tt-restriction">{{ row.restriction || '—' }}</span>
            <span v-else-if="c.kind === 'remark'" class="tt-remark">{{ row.remark || '—' }}</span>
            <span v-else-if="c.kind === 'num'" class="tt-num">{{ c.fmt ? c.fmt(row, $index) : (row[c.prop] ?? '') }}</span>
            <template v-else>{{ c.fmt ? c.fmt(row, $index) : (row[c.prop] ?? '') }}</template>
          </template>
        </el-table-column>
        <!-- 教师角色只读：不显示操作列；任课老师页多一个「开通账号 / 重置密码」（用户即任课老师） -->
        <el-table-column v-if="isAdmin" label="操作" :width="entity === 'teacher' ? 210 : 140" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button v-if="entity === 'teacher' && (row.teacher_no || '').trim()" link type="warning"
              @click="resetTeacherPwd(row)">{{ row.has_account ? '重置密码' : '开通账号' }}</el-button>
            <el-button link type="danger" @click="removeOne(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="table-pagination">
        <!-- 手机上只留核心翻页件，去掉每页条数 / 跳页，避免分页条溢出视口 -->
        <el-pagination v-model:current-page="page" v-model:page-size="pageSize" :total="total"
          :page-sizes="[10, 20, 50, 100]" :pager-count="isMobile ? 5 : 7"
          :size="isMobile ? 'small' : 'default'"
          :layout="isMobile ? 'total, prev, pager, next' : 'total, sizes, prev, pager, next, jumper'"
          @change="onPagerChange" />
      </div>
    </div>

    <ModuleFormDialog
      v-model="dialogVisible"
      :entity="entity"
      :path="path"
      :title="title"
      :fields="formFields"
      :editing="editing"
      :row="dialogRow"
      :locked-filter="lockedFilter"
      @saved="load" />

    <ImportExcelDialog v-model="importVisible" :path="path" :title="title" :hint="importHint"
      :class-form="lockedFilter" @done="load" />
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import ModuleFormDialog from '@/components/ModuleFormDialog.vue'
import ImportExcelDialog from '@/components/ImportExcelDialog.vue'
import { useAuthStore } from '@/stores/auth'
import { useIsMobile } from '@/composables/useIsMobile'
import { api, ENTITY_PATH, ENTITY_LABEL } from '@/api'

const props = defineProps({
  entity: { type: String, default: '' },
  title: { type: String, default: '' },
  step: { type: [Number, String], default: '' }
})

const route = useRoute()
const auth = useAuthStore()
const isAdmin = computed(() => auth.isAdmin)
/** 移动端：分页精简、表格高度给工具条换行留出空间 */
const isMobile = useIsMobile()

const entity = computed(() => props.entity || route.meta.entity)
const path = computed(() => ENTITY_PATH[entity.value])
/** 授课形式由子菜单锁定时，标题后缀显示（如「教学任务（全日制）」） */
const lockedFilter = computed(() => route.meta?.classForm || '')
const title = computed(() => {
  const base = props.title || ENTITY_LABEL[entity.value] || route.meta.title
  if (!lockedFilter.value || base === lockedFilter.value) return base
  return `${base}（${lockedFilter.value}）`
})
const fields = ref([])
/** 表单只渲染可见字段（form_hidden 的字段由子菜单等上下文决定，不手填） */
const formFields = computed(() => fields.value.filter((f) => !f.form_hidden))
const rows = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const keyword = ref('')
const filters = reactive({})
/** 教学任务使用专用筛选：学期、课程名称/代码、课序号、授课老师（不分 1/2） */
const isTeachingTask = computed(() => entity.value === 'teaching_task')
const taskFilters = reactive({
  semester: '', course_keyword: '', section_no: '', teacher_id: ''
})
const taskSemesters = ref([])
/** 当前学期编码：没有新学期时的默认筛选项 */
const currentSemester = ref('')
/**
 * 默认筛选学期：优先「新学期」（系统里已建记录且晚于当前学期），
 * 没有新学期才回落到当前学期。
 */
const defaultSemester = ref('')
const taskTeachers = ref([])
/** 路由 meta 指定并锁定的筛选字段（如教学任务按授课形式分菜单） */
const lockedField = computed(() => (lockedFilter.value ? 'class_form' : ''))
const selection = ref([])
const loading = ref(false)
const exporting = ref(false)
const importVisible = ref(false)

const dialogVisible = ref(false)
const editing = ref(false)
const dialogRow = ref(null)

const columns = computed(() =>
  fields.value.filter((f) => f.in_list && !(isTeachingTask.value && f.key === 'teacher2_id')).map((f) => {
    let prop = f.key
    let fmt = null
    // 学生信息页所有列都允许换行、不隐藏内容
    const alwaysWrap = entity.value === 'student'
    let wrap = alwaysWrap
    let minWidth = f.min_width ?? (f.field_type === 'textarea' ? 200 : f.field_type === 'week_picker' ? 180 : 120)
    if (f.field_type === 'index') {
      // 序号：跨分页连续编号，仅展示，不参与提交
      prop = '_index'
      fmt = (row, i) => (page.value - 1) * pageSize.value + i + 1
      minWidth = 70
    }
    else if (f.field_type === 'teacher_multi') prop = 'teacher_names'
    else if (f.field_type === 'week_picker') prop = 'weeks_text'
    else if (f.field_type === 'ref_multi') {
      // 多对多开课班级：显示班级名列表，允许换行完整展示
      prop = 'open_class_names'
      fmt = (row) => (row.open_class_names || []).join('、')
      wrap = true
      minWidth = 200
    }
    else if (f.field_type === 'ref' && f.ref === 'course') {
      // 课程显示「课程号 课程名」，而不是课程 ID；课序号已有独立列，不再拼进课程名
      prop = 'course_name'
      fmt = (row) => (row.course_name
        ? `${row.course_code || ''} ${row.course_name}`.trim()
        : '')
      wrap = true
      minWidth = 200
    } else if (f.field_type === 'ref' && f.ref === 'teacher') {
      // 任课老师显示教师姓名，而不是教师 ID（任课老师1 / 任课老师2 各自映射）
      prop = f.key === 'teacher2_id' ? 'teacher2_name' : 'teacher_name'
    } else if (f.field_type === 'ref' && f.ref === 'campus') {
      // 楼栋显示所属校区名称，而不是校区 ID
      prop = 'campus_name'
    } else if (f.field_type === 'ref' && f.ref === 'building') {
      // 教室显示所属楼栋名称，而不是楼栋 ID
      prop = 'building_name'
    }
    const col = { prop, label: f.label, fmt, minWidth, wrap, kind: '', align: '' }
    if (isTeachingTask.value) tuneTaskColumn(col, f)
    return col
  })
)

/** 教学任务列表专属排版：长文本列多行完整展示、短列收紧，课程/学期/限制/备注按品牌蓝主题化 */
function tuneTaskColumn(col, f) {
  if (f.key === 'semester') { col.kind = 'semester'; col.wrap = true; col.minWidth = 116 }
  else if (f.field_type === 'ref' && f.ref === 'course') { col.kind = 'course'; col.wrap = true; col.minWidth = 220 }
  else if (f.key === 'open_classes') { col.wrap = true; col.minWidth = 180 }
  else if (f.key === 'section_no') { col.kind = 'num'; col.align = 'center'; col.minWidth = 84 }
  else if (f.key === 'capacity') { col.kind = 'num'; col.align = 'center'; col.minWidth = 92 }
  else if (f.key === 'teacher_id') { col.kind = 'teachers'; col.label = '任课老师'; col.wrap = true; col.minWidth = 120 }
  else if (f.key === 'restriction') { col.kind = 'restriction'; col.wrap = true; col.minWidth = 200 }
  else if (f.key === 'remark') { col.kind = 'remark'; col.wrap = true; col.minWidth = 240 }
}

/** 学期编码拆成「学年段 + 季节」，列表里做紧凑两行展示 */
function semParts(s) {
  const v = String(s || '')
  const i = v.indexOf(' ')
  return i > 0 ? { term: v.slice(0, i), season: v.slice(i + 1) } : { term: v, season: '' }
}

/** 筛选下拉：固定选项字段直接列出；关联字段（如教室的所属楼栋）远程取选项 */
const filterFields = computed(() =>
  fields.value.filter(
    (f) => !f.form_hidden && ((f.options || []).length > 0 || f.field_type === 'ref')
  )
)

/** 关联字段（如教室的所属楼栋）的筛选项：随列表一起预先加载 */
const filterRefOptions = reactive({})

function optionsOf(f) {
  if (f.field_type === 'ref') return filterRefOptions[f.key] || []
  return f.options || []
}

/** 已加载过关联筛选项的字段 key（懒加载：下拉首次展开时才请求） */
const filterRefLoaded = reactive({})

/** 筛选下拉首次展开时按需加载关联选项，首屏只保留列表请求 */
function ensureFilterOptions(f) {
  if (f.field_type !== 'ref') return
  if (filterRefLoaded[f.key]) return
  filterRefLoaded[f.key] = true
  const p = ENTITY_PATH[f.ref]
  if (!p) return
  api.options(p, '').then((opts) => { filterRefOptions[f.key] = opts })
}

/** 导入提示：列出可接受的表头写法（含别名），减少格式试错 */
const importHint = computed(() => {
  if (!fields.value.length) return '建议先「导出 Excel」拿到模板再填写'
  const names = fields.value
    .filter((f) => (f.in_list || f.required) && !['index', 'display'].includes(f.field_type))
    .map((f) => {
      const alias = (f.aliases || []).filter((a) => a !== f.label)
      return alias.length ? `${f.label}（也可用：${alias.join('/')}）` : f.label
    })
  const autoNote = entity.value === 'teaching_task'
    ? '；课程 / 教师不存在时会自动创建，开课班级必须提前存在'
    : ''
  return `建议先下载导入模板；表头需与页面字段一致，支持等价写法：${names.join('；')}${autoNote}`
})

/** 当前生效的查询条件（列表与导出共用） */
function activeFilters() {
  if (!isTeachingTask.value) return { ...filters }
  const query = {}
  const semester = (taskFilters.semester || '').trim()
  const courseKeyword = (taskFilters.course_keyword || '').trim()
  const sectionNo = (taskFilters.section_no || '').trim()
  if (semester) query.semester = semester
  if (courseKeyword) query.course_keyword = courseKeyword
  if (sectionNo) query.section_no = sectionNo
  if (taskFilters.teacher_id) query.teacher_id = taskFilters.teacher_id
  return query
}

async function loadTaskFilterOptions() {
  if (!isTeachingTask.value) return
  // 学期列表和「当前学期」由 /scheduling/semesters 一次取回，避免多一个请求
  const [terms, teachers] = await Promise.all([
    api.schedSemesters(),
    api.options('teachers', '', 500)
  ])
  // 教学任务的 semester 存的是学期编码，不是学期 id
  taskSemesters.value = (terms.items || [])
    .filter((code) => code && code !== '')
    .map((code) => ({ value: code, label: code }))
  currentSemester.value = terms.current || ''
  // upcoming = 已建记录的新学期；没有则回落到当前学期
  defaultSemester.value = terms.upcoming || terms.current || ''
  taskTeachers.value = teachers
}

/** 默认筛选：教学任务未手动选学期时先看新学期，没有新学期再看当前学期 */
function applyDefaultSemesterFilter() {
  if (isTeachingTask.value && !taskFilters.semester) taskFilters.semester = defaultSemester.value
}

/** 列表与导出共用的查询条件（含子菜单锁定的筛选项，如授课形式） */
function currentQuery() {
  const query = activeFilters()
  if (lockedField.value) query[lockedField.value] = lockedFilter.value
  return query
}

/** 一次查询的完整签名：页码 + 每页条数 + 全部筛选条件 */
function querySignature() {
  return JSON.stringify([page.value, pageSize.value, keyword.value, currentQuery()])
}

/** 已发起的最近一次查询签名 + 请求序号：用于分页事件去重、丢弃迟到的旧响应 */
let lastQuery = ''
let loadSeq = 0

async function load() {
  lastQuery = querySignature()
  const seq = ++loadSeq
  loading.value = true
  try {
    const res = await api.list(path.value, {
      page: page.value, page_size: pageSize.value,
      keyword: isTeachingTask.value ? '' : keyword.value,
      filters: JSON.stringify(currentQuery())
    })
    // 期间又发过新请求（切了学期 / 翻了页）时丢弃这份旧结果，列表以最新条件为准
    if (seq !== loadSeq) return
    rows.value = res.items
    total.value = res.total
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

function reload() {
  page.value = 1
  load()
}

/**
 * 分页变化：页码是筛选时程序化重置的（条件与刚发起的查询一致）就不再重复请求，
 * 保证改完学期后列表只按新条件加载一次，翻页不会把结果刷掉。
 */
function onPagerChange() {
  if (querySignature() === lastQuery) return
  load()
}

function resetFilters() {
  if (isTeachingTask.value) {
    for (const k of Object.keys(taskFilters)) taskFilters[k] = ''
    // 重置回到默认视图：新学期优先，没有新学期才回到当前学期（需要看全部学期时清空学期下拉）
    taskFilters.semester = defaultSemester.value
  } else {
    keyword.value = ''
    for (const k of Object.keys(filters)) delete filters[k]
  }
  reload()
}

function openCreate() {
  editing.value = false
  dialogRow.value = null
  dialogVisible.value = true
}

function openEdit(row) {
  editing.value = true
  dialogRow.value = row
  dialogVisible.value = true
}

async function removeOne(row) {
  await ElMessageBox.confirm(`确定删除「${row.name || row.code || title}」吗？`, '提示', { type: 'warning' })
  await api.remove(path.value, row.id)
  ElMessage.success('已删除')
  load()
}

async function bulkDelete() {
  await ElMessageBox.confirm(`确定删除选中的 ${selection.value.length} 条记录吗？`, '提示', { type: 'warning' })
  await api.bulkRemove(path.value, selection.value.map((r) => r.id))
  ElMessage.success('已删除')
  load()
}

/** 任课老师页行内操作：开通账号 / 重置密码（用户即任课老师，账号按工号对应） */
async function resetTeacherPwd(row) {
  const label = `${row.teacher_no} ${row.name || ''}`.trim()
  if (row.has_account) {
    await ElMessageBox.confirm(
      `确定把「${label}」的密码重置为工号吗？重置后该教师首次登录会提示修改密码。`,
      '重置密码', { type: 'warning' }
    )
  } else {
    await ElMessageBox.confirm(
      `「${label}」还没有登录账号，开通后用户名和初始密码均为工号，该教师首次登录会提示修改密码。`,
      '开通账号', { type: 'warning' }
    )
  }
  const res = await api.resetTeacherPassword(row.id)
  ElMessage.success(res.message || '操作完成')
  load()
}

async function exportExcel() {
  exporting.value = true
  try {
    // 与列表一致：包含当前学期等筛选条件和子菜单锁定的授课形式
    const { blob, filename } = await api.exportEntity(path.value, {
      keyword: isTeachingTask.value ? '' : keyword.value, filters: JSON.stringify(currentQuery())
    })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    ElMessage.success('导出完成')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    exporting.value = false
  }
}

/** 实体字段定义缓存：同一会话内切换子菜单 / 再次进入不再重复请求 */
const schemaCache = new Map()

async function loadSchema() {
  if (schemaCache.has(entity.value)) {
    fields.value = schemaCache.get(entity.value)
    return
  }
  const res = await api.schema(entity.value)
  fields.value = res.fields
  schemaCache.set(entity.value, res.fields)
}

onMounted(async () => {
  // 筛选项的关联下拉改为懒加载（首次展开才请求），首屏只剩 schema + 列表两个请求
  const schemaReady = loadSchema()
  if (isTeachingTask.value) {
    // 教学任务要先拿到学期选项并默认新学期，再发首个列表请求，避免「先全部再刷新」
    try {
      await loadTaskFilterOptions()
    } finally {
      // 学期选项异常时也要继续加载列表，只是没有默认学期
      applyDefaultSemesterFilter()
    }
    await Promise.all([schemaReady, load()])
    await fallbackWhenNewSemesterIsEmpty()
  } else {
    await Promise.all([schemaReady, load()])
  }
})

/**
 * 刚建好新学期、任务还没导入时，默认学期会让首屏看起来是空表。
 * 这种「默认学期一条都没有」的情况自动切回当前学期并提示一次；
 * 用户手动选过学期（值已不等于默认学期）时不干预。
 */
async function fallbackWhenNewSemesterIsEmpty() {
  if (total.value) return
  const isNewSemesterOnly = defaultSemester.value && defaultSemester.value !== currentSemester.value
  if (!isNewSemesterOnly || taskFilters.semester !== defaultSemester.value) return
  if (!currentSemester.value) return
  const empty = defaultSemester.value
  taskFilters.semester = currentSemester.value
  page.value = 1
  await load()
  ElMessage.info(`「${empty}」暂无教学任务，已切到「${currentSemester.value}」`)
}
</script>

<style scoped>
/* 教学任务列表：长文本完整多行展示 + 品牌蓝主题化排版（仅 .tt-table 生效，不影响其它实体页） */
.tt-table :deep(.el-table__cell) {
  vertical-align: top;
}
.tt-table :deep(.cell-wrap .cell) {
  line-height: 1.6;
  word-break: normal;
  overflow-wrap: anywhere;
}

/* 学期：学年段（等宽淡色）+ 季节品牌小标签，紧凑两行 */
.tt-semester {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
}
.tt-term {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-soft);
  letter-spacing: 0.2px;
}
.tt-season {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 6px;
  background: var(--brand-soft);
  color: var(--brand);
  font-size: 12px;
  font-weight: 600;
}

/* 课程：课程号作眉题（等宽淡色），课程名加粗完整换行 */
.tt-course {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.tt-course-code {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-soft);
  letter-spacing: 0.3px;
}
.tt-course-name {
  font-weight: 600;
  color: var(--text);
  line-height: 1.45;
}

/* 任课老师：主教师在上、第二教师淡色在下，合并为一列 */
.tt-teachers {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.tt-teacher-main {
  color: var(--text);
  font-weight: 500;
}
.tt-teacher-co {
  color: var(--text-soft);
  font-size: 12.5px;
}

/* 选课限制：品牌浅底软标签，长文本完整换行 */
.tt-restriction {
  display: inline-block;
  padding: 4px 10px;
  border-radius: 8px;
  background: var(--brand-softer);
  border: 1px solid var(--brand-soft);
  color: var(--brand-800);
  font-size: 12.5px;
  line-height: 1.6;
}

/* 备注：淡色完整多行，空值占位 */
.tt-remark {
  color: var(--text-soft);
  font-size: 12.5px;
  line-height: 1.7;
}

/* 课序号 / 课程容量：等宽数字居中 */
.tt-num {
  font-family: var(--font-mono);
  color: var(--text);
}

/* 学生信息列表：所有列内容完整换行显示，不做 tooltip 隐藏 */
.wrap-table :deep(.cell-wrap .cell) {
  line-height: 1.55;
  word-break: normal;
  overflow-wrap: anywhere;
  white-space: normal;
  display: block;
  padding: 6px 8px;
}

/* 表内滚动条走品牌色，与侧边栏一致 */
.tt-table :deep(.el-scrollbar__thumb) {
  background: var(--brand-light);
  opacity: 0.5;
}
.tt-table :deep(.el-scrollbar__thumb:hover) {
  opacity: 0.8;
}
</style>

