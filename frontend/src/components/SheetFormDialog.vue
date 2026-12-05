<template>
  <el-dialog v-model="visible" :title="dialogTitle" width="520px" destroy-on-close>
    <el-form :model="form" label-width="110px">
      <el-form-item label="班级" required>
        <el-select v-model="form.class_id" filterable placeholder="请选择班级"
          style="width: 100%" @change="onClassChange">
          <el-option v-for="o in classOptions" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
      </el-form-item>

      <el-form-item label="班型">
        <span v-if="formClassForm" style="font-weight: 600">{{ formClassForm }}</span>
        <span v-else class="text-soft">选择班级后自动带出（由班级的授课形式决定）</span>
      </el-form-item>

      <el-form-item label="学期" required>
        <el-select v-model="form.semester" filterable placeholder="请选择学期" style="width: 100%"
          @change="onSemesterChange">
          <el-option v-for="s in semesterOptions" :key="s" :label="s" :value="s" />
        </el-select>
        <div class="text-soft" style="font-size: 12px">{{ semesterHint }}</div>
      </el-form-item>

      <el-form-item v-if="formIsConcentrated" label="排课周次" required>
        <WeekPicker v-model="form.week_pattern" :total="formSemesterWeeks" />
        <div class="text-soft" style="font-size: 12px">{{ weekHint }}</div>
      </el-form-item>

      <el-form-item label="排课名称" required>
        <el-input v-model="form.name" placeholder="如 第1版排课" clearable />
        <div class="text-soft" style="font-size: 12px">
          {{ editing ? '同一班级下名称不能重复' : '按「学年-学期序号（秋 1 / 春 2）+ 学习方式 + 班级名」自动生成，如 2026-2027-2 全日制工程管理，可手工修改；同一班级下名称不能重复' }}
        </div>
      </el-form-item>
    </el-form>
    <template #footer>
      <div v-if="editing" style="float: left">
        <el-button link type="danger" :disabled="!row?.slot_count" @click="clearSlots">清空排课</el-button>
      </div>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="saving" @click="submit">
        {{ editing ? '保存' : '创建并进入排课' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api'
import WeekPicker from '@/components/WeekPicker.vue'
import { patternToWeeks } from '@/utils/weeks'
import { sheetNameBase, uniqueSheetName } from '@/utils/sheetName'
import { notifySheetsChanged } from '@/utils/sheetSync'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  /** blank：新增空白排课单；edit：编辑排课单信息 */
  mode: { type: String, default: 'blank' },
  /** 编辑时的排课单行 */
  row: { type: Object, default: null },
  classOptions: { type: Array, default: () => [] },
  semesterOptions: { type: Array, default: () => [] },
  semesterWeeksMap: { type: Object, default: () => ({}) },
  defaultSemester: { type: String, default: '' },
  fixedClassId: { type: Number, default: null }
})
const emit = defineEmits(['update:modelValue', 'saved', 'created', 'cleared'])

const CONCENTRATED_FORM = '非全日制集中班'

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v)
})

const editing = ref(false)
const editingId = ref(null)
const saving = ref(false)
const form = reactive({ class_id: null, name: '', semester: '', week_pattern: '' })

const formClassForm = computed(() =>
  props.classOptions.find((o) => Number(o.value) === Number(form.class_id))?.class_form || ''
)
const formIsConcentrated = computed(() => formClassForm.value === CONCENTRATED_FORM)
const formSemesterWeeks = computed(() => Number(props.semesterWeeksMap[form.semester]) || 24)

const dialogTitle = computed(() => (editing.value ? '编辑排课单信息' : '新增空白排课单'))
const semesterHint = computed(() =>
  editing.value
    ? '修改学期后，已选教学任务仍需与该学期一致才能保存'
    : '排课单绑定学期后，「选择教学任务」只能选该学期的任务'
)
const weekHint = computed(() =>
  editing.value
    ? '缩减周次前需先删除落在被移除周次内的排课'
    : '集中班排课单需指定排课周次，排课页将平铺展示这些周次'
)

watch(() => props.modelValue, (v) => {
  if (v) initForm()
})

function initForm() {
  Object.assign(form, {
    class_id: null, name: '', semester: props.defaultSemester, week_pattern: ''
  })
  editing.value = props.mode === 'edit'
  editingId.value = null
  autoName.value = ''
  knownNames.value = []
  const row = props.row
  if (editing.value) {
    if (!row) return
    editingId.value = row.id
    Object.assign(form, {
      class_id: row.class_id,
      name: row.name,
      semester: row.semester || '',
      week_pattern: row.week_pattern || ''
    })
    return
  }
  form.class_id = props.fixedClassId ?? null
  if (form.class_id) suggestName()
}

/**
 * 排课单名称自动生成：`学年-学期序号 + 空格 + 学习方式 + 班级名称`，
 * 如「2026-2027-2 全日制工程管理」（秋季记 1、春季记 2、夏季记 3，与教务导出编码一致）。
 * 同一班级同一学期重复建单时，才在末尾补「-2」「-3」区分；手工改过名称后不再覆盖。
 */
const autoName = ref('')
const knownNames = ref([])

// 季节 → 学期序号、名称主体、顺延序号统一收在 utils/sheetName.js，
// 与复制排课单弹窗共用同一套规则，避免名称与绑定班级错位。

function selectedClass() {
  return props.classOptions.find((o) => Number(o.value) === Number(form.class_id)) || {}
}

async function suggestName() {
  if (editing.value || !form.class_id || !form.semester) return
  // 手工改过名称就不动了（只在名称为空或仍是自动生成值时刷新）
  if (form.name && form.name !== autoName.value) return
  if (!knownNames.value.length) {
    const res = await api.schedSheets({ class_id: form.class_id }).catch(() => null)
    knownNames.value = (res?.items || []).map((r) => r.name || '')
  }
  const base = sheetNameBase(form.semester, selectedClass())
  // 同名（或已有一批 -2/-3 顺延名）时才补序号，正常一张单子就是干净的「2026-2027-2 全日制工程管理」
  autoName.value = uniqueSheetName(base, knownNames.value)
  form.name = autoName.value
}

function onClassChange() {
  suggestName()
}

function onSemesterChange() {
  suggestName()
}

async function submit() {
  if (!form.class_id) {
    ElMessage.warning('请选择班级')
    return
  }
  if (!form.semester) {
    ElMessage.warning('请选择学期')
    return
  }
  if (!form.name.trim()) {
    ElMessage.warning('请填写排课名称')
    return
  }
  if (formIsConcentrated.value && !patternToWeeks(form.week_pattern).length) {
    ElMessage.warning('集中班排课单需指定排课周次')
    return
  }
  saving.value = true
  try {
    if (editing.value) {
      await api.schedRenameSheet(editingId.value, {
        name: form.name.trim(), class_id: form.class_id, semester: form.semester,
        week_pattern: formIsConcentrated.value ? form.week_pattern : null
      })
      ElMessage.success('保存成功')
      visible.value = false
      emit('saved')
      return
    }
    const created = await api.schedCreateSheet({
      class_id: form.class_id, name: form.name.trim(), semester: form.semester,
      week_pattern: formIsConcentrated.value ? form.week_pattern : ''
    })
    ElMessage.success('创建成功')
    visible.value = false
    emit('created', created)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

/** 编辑模式下清空该排课单的排课记录（已选教学任务与周次设置保留） */
async function clearSlots() {
  const n = props.row?.slot_count || 0
  try {
    await ElMessageBox.confirm(
      `确定清空「${props.row?.name || ''}」的排课记录吗？\n共 ${n} 条（含已锁定的记录），清空后不可恢复。\n已选教学任务与周次设置会保留。`,
      '清空排课记录',
      { type: 'warning', confirmButtonText: '确认清空', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  try {
    const res = await api.schedClearSlots('', null, editingId.value, false)
    ElMessage.success(`已清空 ${res.deleted || 0} 条排课记录`)
    notifySheetsChanged([editingId.value])
    emit('cleared')
  } catch (e) {
    ElMessage.error(e.message)
  }
}
</script>
