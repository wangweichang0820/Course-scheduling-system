<template>
  <el-dialog v-model="visible" title="选择教学任务" width="1000px" destroy-on-close
    @opened="restoreSelection">
    <div class="toolbar">
      <el-input v-model="keyword" placeholder="搜索课程 / 教师" clearable style="width: 200px" />
      <el-input v-model="sectionNo" placeholder="课序号" clearable style="width: 110px" />
      <div class="grow" />
      <span class="text-soft" style="font-size: 12px">已选 {{ checkedIds.length }} 个</span>
    </div>

    <el-table ref="tableRef" v-loading="loading" :data="filteredTasks" border stripe height="440"
      @select="onRowSelect" @select-all="onSelectAll" @selection-change="onSelectionChange">
      <el-table-column type="selection" width="46" />
      <el-table-column label="课程" min-width="230" show-overflow-tooltip>
        <template #default="{ row }">{{ courseLabel(row) }}</template>
      </el-table-column>
      <el-table-column prop="teacher_names" label="任课老师" min-width="130" show-overflow-tooltip />
      <el-table-column prop="section_no" label="课序号" width="90" align="center" />
      <el-table-column prop="total_hours" label="总课时数" width="110" align="center">
        <template #default="{ row }">{{ row.total_hours || 0 }}</template>
      </el-table-column>
      <el-table-column prop="restriction" label="选课限制" min-width="160" show-overflow-tooltip />
    </el-table>

    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" @click="confirm">保存</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  /** 该排课单可排的教学任务 */
  tasks: { type: Array, default: () => [] },
  /** 已选中的任务 id，打开时回显勾选 */
  selectedIds: { type: Array, default: () => [] }
})
const emit = defineEmits(['update:modelValue', 'confirm'])

const visible = ref(props.modelValue)
const loading = ref(false)
const keyword = ref('')
const sectionNo = ref('')
const tableRef = ref(null)
/** 勾选的唯一真相（按任务 id 存）：el-table 的勾选状态跟着 :data 重建，扛不住检索 */
const checkedIds = ref([])
/** 表格里当前勾着的 id（只可能是当前检索结果里的行），用来判断哪行需要补勾 / 取消 */
const tableCheckedIds = ref([])

const filteredTasks = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  const section = sectionNo.value.trim().toLowerCase()
  return props.tasks.filter((t) => {
    if (section && !String(t.section_no || '').toLowerCase().includes(section)) return false
    if (!kw) return true
    return [t.course_name, t.course_code, t.section_no, t.teacher_names, t.teacher_name]
      .some((v) => String(v || '').toLowerCase().includes(kw))
  })
})

function courseLabel(t) {
  return `${t.course_code || ''} ${t.course_name || ''}`.trim()
}

watch(() => props.modelValue, (v) => {
  visible.value = v
  if (v) {
    keyword.value = ''
    sectionNo.value = ''
    loading.value = true
  }
})
watch(visible, (v) => emit('update:modelValue', v))

/**
 * selection-change 只用来记录「表格里此刻勾着哪些」，不能当选中全集：
 * el-table 在 :data 实例变化（输入检索词）时会整表清空勾选并触发一次空事件，
 * 拿它覆盖 checkedIds 就会把已选任务变成未勾选。真正改勾选的是下面两个用户事件。
 */
function onSelectionChange(rows) {
  tableCheckedIds.value = rows.map((r) => r.id)
}

function onRowSelect(rows, row) {
  // rows 是这一次点击后的勾选结果，直接据此增删，不依赖事件先后顺序
  const checked = rows.some((r) => r.id === row.id)
  const next = new Set(checkedIds.value)
  if (checked) next.add(row.id)
  else next.delete(row.id)
  checkedIds.value = [...next]
  tableCheckedIds.value = rows.map((r) => r.id)
}

/** 表头全选框：只作用于当前检索结果，其余已选任务保持不动 */
function onSelectAll(rows) {
  const next = new Set(checkedIds.value)
  const ids = filteredTasks.value.map((t) => t.id)
  if (rows.length) ids.forEach((id) => next.add(id))
  else ids.forEach((id) => next.delete(id))
  checkedIds.value = [...next]
}

/** 按 checkedIds 把当前检索结果里的行补勾 / 取消（被筛掉的等筛回来时再补） */
function syncVisibleSelection() {
  const table = tableRef.value
  if (!table) return
  const want = new Set(checkedIds.value)
  const have = new Set(tableCheckedIds.value)
  const next = new Set(have)
  for (const row of filteredTasks.value) {
    const on = want.has(row.id)
    if (on === have.has(row.id)) continue
    table.toggleRowSelection(row, on)
    if (on) next.add(row.id)
    else next.delete(row.id)
  }
  tableCheckedIds.value = [...next]
}

watch(filteredTasks, () => nextTick(syncVisibleSelection))

/** 弹窗完全打开后再回显：此时表格行已渲染，直接 nextTick 可能勾选不生效 */
function restoreSelection() {
  const ids = new Set(props.selectedIds)
  checkedIds.value = props.tasks.filter((t) => ids.has(t.id)).map((t) => t.id)
  tableCheckedIds.value = []
  loading.value = false
  syncVisibleSelection()
}

function confirm() {
  const ids = new Set(checkedIds.value)
  emit('confirm', props.tasks.filter((t) => ids.has(t.id)))
  visible.value = false
}
</script>
