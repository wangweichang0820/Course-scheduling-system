<template>
  <el-dialog v-model="visible" :title="dialogTitle" width="720px" top="5vh" destroy-on-close>
    <el-form :model="formData" label-width="110px" class="compact-form">
      <el-form-item v-for="f in visibleFields" :key="f.key" :label="f.label" :required="f.required">
        <el-select v-if="f.field_type === 'select'" v-model="formData[f.key]" clearable filterable allow-create
          :placeholder="f.placeholder || `请选择${f.label}`" style="width: 100%">
          <el-option v-for="o in selectOptions(f)" :key="o" :label="o" :value="o" />
        </el-select>
        <el-select v-else-if="f.field_type === 'semester'" v-model="formData[f.key]" clearable filterable
          :placeholder="f.placeholder || `请选择${f.label}`" style="width: 100%">
          <el-option v-for="s in semesterOptions" :key="s" :label="s" :value="s" />
        </el-select>
        <el-select v-else-if="f.field_type === 'ref'" v-model="formData[f.key]" clearable filterable
          remote reserve-keyword :remote-method="(q) => loadRef(f, q)" @focus="loadRef(f, '')"
          :placeholder="f.placeholder || `请选择${f.label}`" style="width: 100%">
          <el-option v-for="o in refOptions[f.key] || []" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
        <el-select v-else-if="f.field_type === 'ref_multi'" v-model="formData[f.key]" multiple
          clearable filterable collapse-tags collapse-tags-tooltip remote reserve-keyword
          :remote-method="(q) => loadRef(f, q)" @focus="loadRef(f, '')"
          :placeholder="f.placeholder || `请选择${f.label}`" style="width: 100%">
          <el-option v-for="o in refOptions[f.key] || []" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
        <TeacherPicker v-else-if="f.field_type === 'teacher_multi'" v-model="formData[f.key]"
          :max="f.max_teachers || 0" />
        <WeekPicker v-else-if="f.field_type === 'week_picker'" v-model="formData[f.key]" />
        <el-date-picker v-else-if="f.field_type === 'date'" v-model="formData[f.key]" type="date"
          value-format="YYYY-MM-DD" :placeholder="f.placeholder || `请选择${f.label}`" style="width: 100%" />
        <el-input-number v-else-if="f.field_type === 'number'" v-model="formData[f.key]"
          :min="0" :step="f.step || 1" :precision="f.precision || 0" style="width: 100%" />
        <el-switch v-else-if="f.field_type === 'switch'" v-model="formData[f.key]" />
        <el-input v-else-if="f.field_type === 'textarea' || f.field_type === 'json'" v-model="formData[f.key]" type="textarea"
          :rows="f.field_type === 'json' ? 3 : 2" :placeholder="f.placeholder" clearable />
        <el-input v-else v-model="formData[f.key]" :placeholder="f.placeholder" clearable />
        <!-- 字段说明：el-form-item 没有 help 属性，需自行渲染 -->
        <div v-if="f.help" class="field-help">{{ f.help }}</div>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="saving" @click="submit">保存</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import TeacherPicker from '@/components/TeacherPicker.vue'
import WeekPicker from '@/components/WeekPicker.vue'
import { api, ENTITY_PATH } from '@/api'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  entity: { type: String, default: '' },
  path: { type: String, default: '' },
  /** 实体名称（用于弹窗标题） */
  title: { type: String, default: '' },
  /** 表单可见字段定义（后端 schema） */
  fields: { type: Array, default: () => [] },
  editing: { type: Boolean, default: false },
  /** 编辑时的原始行 */
  row: { type: Object, default: null },
  /** 子菜单锁定的授课形式（如「全日制」） */
  lockedFilter: { type: String, default: '' },
  /** 新增时写入并隐藏的字段（如教室页树上下文里的 building_id / campus_id） */
  presets: { type: Object, default: () => ({}) },
  /** 楼栋下拉按校区过滤（校区 id 字符串；空则不过滤） */
  campusScope: { type: String, default: '' }
})
const emit = defineEmits(['update:modelValue', 'saved'])

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v)
})

/** 多选类字段：清空后落空数组而不是 null */
const MULTI_FIELD_TYPES = new Set(['ref_multi', 'teacher_multi'])

/** 新增时各实体的默认值 */
const defaultValues = {
  classroom: { study_mode: '全日制', class_form: '全日制' },
  teaching_task: { remark: '请尽量安排主校区。' }
}

const formData = ref({})
const refOptions = reactive({})
/** 动态 select 选项（field_values 加载），按 field.key 存储 */
const dynamicOptions = reactive({})
/** 班级选项附带的原始数据（id -> {name, student_count}），跨多次搜索保留 */
const classMeta = reactive({})
const semesterOptions = ref([])
const nextSemester = ref('')
const saving = ref(false)

const dialogTitle = computed(() => `${props.editing ? '编辑' : '新增'}${props.title}`)
const lockedField = computed(() => (props.lockedFilter ? 'class_form' : ''))
/** 被 presets 锁定的字段不再出现在表单里（值由上下文写入） */
const visibleFields = computed(() =>
  props.fields.filter((f) => !(f.key in props.presets))
)

// 课程学分以教学计划为准，不随总学时自动换算

watch(() => props.modelValue, (v) => {
  if (v) initForm()
})

async function initForm() {
  for (const k of Object.keys(refOptions)) delete refOptions[k]
  for (const k of Object.keys(dynamicOptions)) delete dynamicOptions[k]
  if (props.editing) {
    formData.value = { ...(props.row || {}) }
    loadSemesters()
    for (const f of props.fields.filter(isRefField)) {
      await loadRef(f, '')
      ensureCurrentOption(f)
    }
  } else {
    formData.value = { ...(defaultValues[props.entity] || {}), ...props.presets }
    if (lockedField.value) formData.value.class_form = props.lockedFilter
    applyClassFormDefaults()
    if (visibleFields.value.some((f) => f.field_type === 'semester')) await applyDefaultSemester()
    else loadSemesters()
  }
  // 表单数据就位后再加载动态 select 选项：编辑时当前值若不在 distinct 里会自动补一条
  const dynFields = props.fields.filter((f) => f.field_type === 'select' && f.dynamic_options)
  await Promise.all(
    dynFields.map(async (f) => {
      const ref = f.dynamic_ref || props.path
      try {
        const vals = await api.fieldValues(ref, f.key)
        const cur = formData.value[f.key]
        if (cur && !vals.includes(cur)) vals.push(cur)
        dynamicOptions[f.key] = vals
      } catch {
        dynamicOptions[f.key] = []
      }
    })
  )
}

/** 新增时按授课形式带出字段默认值（如教学任务的选课限制），保存前仍可修改 */
function applyClassFormDefaults() {
  if (!props.lockedFilter) return
  for (const f of props.fields) {
    const value = f.default_by_class_form?.[props.lockedFilter]
    if (value) formData.value[f.key] = value
  }
}

function isRefField(f) {
  return f.field_type === 'ref' || f.field_type === 'ref_multi'
}

/** select 字段的选项：动态字段用后端 distinct（含当前值兜底），静态字段用 schema 硬编码 */
function selectOptions(f) {
  if (f.dynamic_options) {
    const opts = dynamicOptions[f.key] || []
    return opts
  }
  return f.options || []
}

/**
 * 关联下拉选项过滤：
 * - 课程不再区分全日制 / 非全日制，教学任务可选全部课程
 * - 开课班级按授课形式：子菜单是什么班型，就只能选该班型的班级
 */
function refFilters(f) {
  if (f.field_type === 'ref' && f.ref === 'building' && props.campusScope) {
    return JSON.stringify({ campus_id: Number(props.campusScope) })
  }
  if (!props.lockedFilter) return ''
  if (f.ref === 'classroom') {
    return JSON.stringify({ class_form: props.lockedFilter })
  }
  return ''
}

async function loadRef(f, query) {
  const p = ENTITY_PATH[f.ref]
  if (!p) return
  try {
    const opts = await api.options(p, query || '', undefined, refFilters(f))
    refOptions[f.key] = opts
    if (f.ref === 'classroom') {
      for (const o of opts) {
        if (o.extra) classMeta[o.value] = o.extra
      }
    }
  } catch {
    refOptions[f.key] = []
  }
}

/**
 * 教学任务：所选开课班级变化时自动汇总课程容量与选课限制
 * （容量 = 班级人数之和；限制 = 「学习方式+班级名称」去重汇总），仍可手动修改。
 */
function classRestrictionLabel(m) {
  const mode = m.study_mode || ''
  // 「不限」无区分意义；名称里已含学习方式（如 工程管理周末1班）时不重复拼接
  // 口径与后端 records.class_restriction_label 一致（导入按开课班级补齐时复用同一文案）
  if (!['全日制', '非全日制'].includes(mode) || (m.name || '').includes(mode)) {
    return m.name || ''
  }
  return `${mode}${m.name}`
}

function autoFillByClasses(ids) {
  if (props.entity !== 'teaching_task' || !Array.isArray(ids)) return
  const metas = ids.map((id) => classMeta[id]).filter(Boolean)
  if (metas.length !== ids.length) return // 有 id 缺元数据（编辑回显补的选项），不猜
  const total = metas.reduce((sum, m) => sum + (m.student_count || 0), 0)
  if (total > 0) formData.value.capacity = total
  const names = [...new Set(metas.map(classRestrictionLabel).filter(Boolean))]
  formData.value.restriction = names.length ? `仅限 ${names.join('、')} 选课` : ''
}

watch(() => formData.value.open_classes, (v) => autoFillByClasses(v))

/** 当前值不在过滤后的选项里时补一条，保证编辑回显 */
function ensureCurrentOption(f) {
  const opts = refOptions[f.key] || []
  const val = formData.value[f.key]
  const ids = Array.isArray(val) ? val : (val ? [val] : [])
  if (!ids.length) return
  if (!ids.some((id) => !opts.some((o) => o.value === id))) return
  const row = props.row || {}
  const names = Array.isArray(formData.value.open_class_names)
    ? formData.value.open_class_names
    : (row.course_name
      ? [`${row.course_code || ''}${row.section_no ? '-' + row.section_no : ''} ${row.course_name}`.trim()]
      : [])
  const merged = ids.map((id, i) => ({ value: id, label: names[i] || String(id) }))
  refOptions[f.key] = [...merged.filter((m) => !opts.some((o) => o.value === m.value)), ...opts]
}

/** 学期下拉：选项就是学期标识本身（如 2026-2027 秋季），与课程 / 教学班存的字符串一致 */
async function loadSemesters() {
  if (semesterOptions.value.length) return
  try {
    const res = await api.schedSemesters()
    semesterOptions.value = Array.isArray(res) ? res : (res?.items || [])
    nextSemester.value = res?.next || ''
  } catch {
    semesterOptions.value = []
    nextSemester.value = ''
  }
}

/** 学期字段默认值：当前学期的下一学期 */
async function applyDefaultSemester() {
  await loadSemesters()
  const fallback = nextSemester.value || semesterOptions.value[0] || ''
  if (fallback && !formData.value.semester) {
    formData.value = { ...formData.value, semester: fallback }
  }
}

/**
 * 清空后的 undefined 必须转成 null 再提交。
 * el-select 点 x 清空时把值置为 undefined（valueOnClear 默认值），axios 序列化 JSON 时直接丢掉这个键，
 * 后端局部更新按「未提交该字段」处理，于是「任课老师2」这类选填字段清空后保存仍然保留旧值。
 * （el-input 清空发的是空串，键还在，本来就没这个问题。）
 */
function buildPayload() {
  const payload = { ...formData.value }
  for (const f of props.fields) {
    if (f.key in payload && payload[f.key] === undefined) {
      payload[f.key] = MULTI_FIELD_TYPES.has(f.field_type) ? [] : null
    }
  }
  return payload
}

async function submit() {
  saving.value = true
  try {
    // 新建 / 编辑时写入子菜单锁定的授课形式
    if (lockedField.value) formData.value.class_form = props.lockedFilter
    const payload = buildPayload()
    if (props.editing) {
      await api.update(props.path, payload.id, payload)
      ElMessage.success('保存成功')
    } else {
      await api.create(props.path, payload)
      ElMessage.success('新增成功')
    }
    visible.value = false
    emit('saved')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
/* 字段说明：显示在表单控件下方 */
.field-help {
  font-size: 12px;
  color: var(--text-soft);
  line-height: 1.4;
  margin-top: 2px;
}

/* 弹窗布局更紧凑 */
.compact-form :deep(.el-form-item) {
  margin-bottom: 10px;
}
.compact-form :deep(.el-form-item__label) {
  padding-right: 12px;
}
</style>
