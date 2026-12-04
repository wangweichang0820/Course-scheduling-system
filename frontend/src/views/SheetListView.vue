<template>
  <div>
    <div class="panel" style="padding-top: 12px">
      <div class="toolbar" style="margin-bottom: 10px">
        <span class="panel-title">{{ classForm ? `排课单（${classForm}）` : '排课单' }}</span>
      </div>
      <!-- 工具条只放控件与按钮；说明文本另起一行，避免长文本把按钮挤到下一行 -->
      <div class="toolbar" style="margin-bottom: 6px">
        <el-select v-if="!fixedClassId" v-model="filterClassId" placeholder="全部班级" clearable filterable
          style="width: 260px" @change="load">
          <el-option v-for="o in classOptions" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
        <el-button :icon="'RefreshLeft'" @click="resetFilters">重置</el-button>
        <div class="grow" />
        <el-button v-if="classForm" :icon="'Download'" :disabled="!rows.length" @click="openExport(null)">导出排课</el-button>
        <el-button v-if="isAdmin" :icon="'CopyDocument'" :disabled="!rows.length" @click="openCopy(null)">复制排课</el-button>
        <el-button v-if="isAdmin" type="primary" :icon="'Plus'" @click="openCreate">新增排课</el-button>
        <el-button v-if="isAdmin" type="danger" plain :icon="'Delete'" :disabled="!selection.length"
          @click="bulkDelete">删除排课</el-button>
      </div>
      <div class="text-soft sheet-hint">
        点排课名称或「排课」可在新标签页打开，可同时打开多张；「编辑」改排课单信息，「复制」选学期并保留同学期排课记录，「清空」删除该单全部排课。
      </div>

      <el-table v-loading="loading" :data="rows" border stripe
        @selection-change="(v) => (selection = v)">
        <el-table-column type="selection" width="46" />
        <el-table-column label="排课名称" min-width="200">
          <template #default="{ row }">
            <el-link type="primary" :href="sheetHref(row)" target="_blank" title="在新标签页打开">{{ row.name }}</el-link>
          </template>
        </el-table-column>
        <el-table-column label="班级" min-width="240" show-overflow-tooltip>
          <template #default="{ row }">{{ classLabel(row.class_id) || row.class_name }}</template>
        </el-table-column>
        <el-table-column prop="semester" label="学期" width="150">
          <template #default="{ row }">{{ row.semester || '未设置' }}</template>
        </el-table-column>
        <el-table-column v-if="classForm === CONCENTRATED_FORM" label="排课周次" width="170" show-overflow-tooltip>
          <template #default="{ row }">
            {{ patternToText(row.week_pattern, { prefix: '第', empty: '未指定' }) }}
          </template>
        </el-table-column>
        <el-table-column prop="task_count" label="已选教学任务" width="120" align="center" />
        <el-table-column prop="slot_count" label="排课记录" width="100" align="center">
          <template #default="{ row }">{{ row.slot_count || 0 }}</template>
        </el-table-column>
        <el-table-column prop="updated_at" label="更新日期" width="170">
          <template #default="{ row }">{{ row.updated_at || '—' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="280" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button link type="primary" tag="a" :href="sheetHref(row)" target="_blank"
              title="在新标签页打开">排课</el-button>
            <el-button link type="primary" @click="openExport(row)">导出</el-button>
            <el-button v-if="isAdmin" link type="primary" @click="openCopy(row)">复制</el-button>
            <el-button v-if="isAdmin" link type="danger"
              :disabled="!row.slot_count" @click="clearSheetSlots(row)">清空排课</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <SheetFormDialog
      v-model="dialogVisible"
      :mode="dialogMode"
      :row="dialogRow"
      :class-options="classOptions"
      :semester-options="semesterOptions"
      :semester-weeks-map="semesterWeeksMap"
      :default-semester="defaultSemester"
      :fixed-class-id="fixedClassId"
      @saved="onSheetSaved"
      @created="onCreated" />

    <SheetCopyDialog
      v-model="copyVisible"
      :sheets="rows"
      :source-id="copySourceId"
      :class-options="classOptions"
      :semester-options="semesterOptions"
      @copied="onCopied" />

    <ScheduleExportDialog
      v-model="exportVisible"
      :sheet-id="exportSheet?.id || null"
      :sheet-name="exportSheet?.name || ''"
      :class-form="classForm"
      :default-semester="exportDefaultSemester"
      :semester-options="exportSemesterOptions" />
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { api } from '@/api'
import SheetFormDialog from '@/components/SheetFormDialog.vue'
import SheetCopyDialog from '@/components/SheetCopyDialog.vue'
import ScheduleExportDialog from '@/components/ScheduleExportDialog.vue'
import { patternToText } from '@/utils/weeks'
import { notifySheetsChanged } from '@/utils/sheetSync'

/** 非全日制集中班：创建排课单时必须指定排课周次 */
const CONCENTRATED_FORM = '非全日制集中班'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const isAdmin = computed(() => auth.isAdmin)

/** 班级排课子菜单（/schedule/class/:classId）：固定展示该班级的排课单 */
const fixedClassId = computed(() => Number(route.params.classId) || null)
/** 授课形式子菜单（/schedule/full-time 等）：只展示 / 新建该授课形式的排课单 */
const classForm = computed(() => route.meta?.classForm || '')

const rows = ref([])
const loading = ref(false)
const selection = ref([])
const classOptions = ref([])
const filterClassId = ref(null)

const dialogVisible = ref(false)
const dialogMode = ref('blank')
const dialogRow = ref(null)

/** 复制排课单：sourceId 为空时由弹窗内选择源排课单 */
const copyVisible = ref(false)
const copySourceId = ref(null)

/** 导出排课：exportSheet 为空表示按当前班型 + 学期合并导出 */
const exportVisible = ref(false)
const exportSheet = ref(null)
/** 合并导出可选学期：只列当前列表里实际有排课单的学期 */
const exportSemesterOptions = computed(() => [
  ...new Set(rows.value.map((r) => r.semester).filter(Boolean))
].sort().reverse())
const exportDefaultSemester = computed(() => {
  if (exportSheet.value?.semester) return exportSheet.value.semester
  return exportSemesterOptions.value.includes(currentSemester.value)
    ? currentSemester.value
    : exportSemesterOptions.value[0] || ''
})

/** 学期下拉选项 */
const semesterOptions = ref([])
/** 学期总周数（集中班周次选择器上限） */
const semesterWeeksMap = ref({})
/** 当前学期（新建排课单时的默认学期） */
const currentSemester = ref('')
const defaultSemester = computed(() => currentSemester.value || semesterOptions.value[0] || '')

/** 班级显示：直接用下拉选项的完整名称（年级-学习方式-班级名称） */
function classLabel(id) {
  return classOptions.value.find((x) => Number(x.value) === Number(id))?.label || ''
}

function resetFilters() {
  filterClassId.value = null
  load()
}

async function load() {
  loading.value = true
  try {
    const params = {}
    if (fixedClassId.value) params.class_id = fixedClassId.value
    else if (filterClassId.value) params.class_id = filterClassId.value
    // 授课形式子菜单：只加载该形式的排课单（班级筛选已隐含形式时无需再传）
    if (classForm.value && !fixedClassId.value) params.class_form = classForm.value
    const res = await api.schedSheets(params)
    rows.value = res.items
  } finally {
    loading.value = false
  }
}

async function loadMeta() {
  // 授课形式子菜单：班级下拉只列该形式的班级（避免把排课单建到其它形式下从子菜单消失）
  const filters = classForm.value ? JSON.stringify({ class_form: classForm.value }) : undefined
  classOptions.value = await api.options('classrooms', '', 500, filters).catch(() => [])
  // 班级选项补上班型（授课形式）与学习方式/班级名，新建排课单时带出班型、判断集中班、拼自动名称
  try {
    const res = await api.list('classrooms', { page: 1, page_size: 500, filters: filters || undefined })
    const metaOf = Object.fromEntries((res.items || []).map((c) => [
      c.id,
      { class_form: c.class_form || '', study_mode: c.study_mode || '', name: c.name || '' }
    ]))
    classOptions.value = classOptions.value.map((o) => ({ ...o, ...(metaOf[Number(o.value)] || {}) }))
  } catch { /* 班型展示失败不阻塞页面，仅不显示 */ }
  // 学期下拉：默认当前学期
  try {
    const res = await api.schedSemesters()
    semesterOptions.value = res.items || []
    currentSemester.value = res.current || semesterOptions.value[0] || ''
  } catch { /* 学期加载失败时由提交校验拦截 */ }
  // 各学期总周数（集中班周次选择器上限）：学期模块数据，失败回退 24
  try {
    const res = await api.list('semesters', { page: 1, page_size: 100 })
    semesterWeeksMap.value = Object.fromEntries(
      (res.items || []).map((s) => [s.code, s.weeks || 24])
    )
  } catch { /* 取不到时用缺省 24 */ }
}

function openCreate() {
  dialogMode.value = 'blank'
  dialogRow.value = null
  dialogVisible.value = true
}

function openEdit(row) {
  dialogMode.value = 'edit'
  dialogRow.value = row
  dialogVisible.value = true
}

async function onSheetSaved() {
  if (dialogRow.value?.id) notifySheetsChanged([dialogRow.value.id])
  await load()
}

function openCopy(row) {
  copySourceId.value = row ? row.id : null
  copyVisible.value = true
}

function openExport(row) {
  exportSheet.value = row || null
  exportVisible.value = true
}

async function onCopied() {
  await load()
}

/** 清空该排课单下的排课记录（已选教学任务与周次设置保留；已锁定记录一并删除） */
async function clearSheetSlots(row) {
  const n = row.slot_count || 0
  try {
    await ElMessageBox.confirm(
      `确定清空「${row.name}」的排课记录吗？\n共 ${n} 条（含已锁定的记录），清空后不可恢复。\n已选教学任务与周次设置会保留。`,
      '清空排课记录',
      { type: 'warning', confirmButtonText: '确认清空', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  try {
    // 只按 sheet_id 清：排课记录自身的学期字段可能为空，带上学期会漏删
    const res = await api.schedClearSlots('', null, row.id, false)
    ElMessage.success(`已清空「${row.name}」的 ${res.deleted || 0} 条排课记录`)
    notifySheetsChanged([row.id])
    await load()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function bulkDelete() {
  if (!selection.value.length) return
  const names = selection.value.map((s) => s.name).join('、')
  await ElMessageBox.confirm(
    `确定删除选中的 ${selection.value.length} 张排课单吗？\n「${names}」\n其下全部排课记录将一并删除，删除后不可恢复。`,
    '删除确认',
    { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' }
  )
  const ids = selection.value.map((s) => s.id)
  const res = await api.schedDeleteSheets(ids)
  notifySheetsChanged(ids)
  ElMessage.success(`已删除 ${res.deleted_sheets} 张排课单（含 ${res.deleted_slots} 条排课记录）`)
  await load()
}

function sheetHref(row) {
  return router.resolve(`/schedule/sheet/${row.id}`).href
}

/** 新建后直接在当前标签页进入排课（异步回调里 window.open 会被浏览器拦截） */
function onCreated(created) {
  router.push(`/schedule/sheet/${created.id}`)
}

onMounted(async () => {
  await loadMeta()
  if (fixedClassId.value) filterClassId.value = fixedClassId.value
  await load()
})
</script>

<style scoped>
/* panel-title 走全局工具类 */
/* 操作说明：单独一行、与工具条留一点间距，宽度不够时自然换行不挤按钮 */
.sheet-hint { margin: 0 2px 10px; font-size: 12px; line-height: 1.6; }
</style>
