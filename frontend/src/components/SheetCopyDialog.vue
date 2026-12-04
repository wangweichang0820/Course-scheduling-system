<template>
  <el-dialog v-model="visible" title="复制排课单" width="520px" destroy-on-close>
    <el-form :model="form" label-width="110px">
      <el-form-item label="源排课单" required>
        <el-select v-model="form.sourceId" filterable placeholder="请选择要复制的排课单"
          :disabled="!!lockedSourceId" style="width: 100%" @change="onSourceChange">
          <el-option v-for="s in sheets" :key="s.id" :label="sourceLabel(s)" :value="s.id" />
        </el-select>
      </el-form-item>

      <el-form-item label="班级" required>
        <el-select v-model="form.classId" filterable placeholder="请选择目标班级"
          :disabled="!form.sourceId" style="width: 100%" @change="onClassChange">
          <el-option v-for="o in targetClasses" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
        <div class="text-soft" style="font-size: 12px">
          复制到哪个班级；只能选同一班型的班级，名称需在该班级下唯一
        </div>
      </el-form-item>

      <el-form-item label="学期">
        <el-select v-model="form.semester" filterable clearable placeholder="请选择学期"
          :disabled="!form.sourceId" style="width: 100%" @change="onSemesterChange">
          <el-option v-for="s in semesterOptions" :key="s" :label="s" :value="s" />
        </el-select>
        <div class="text-soft" style="font-size: 12px">
          {{ semesterHint }}
        </div>
      </el-form-item>

      <el-form-item label="新排课名称" required>
        <el-input v-model="form.name" placeholder="按目标班级自动生成，可修改" clearable />
        <div class="text-soft" style="font-size: 12px">
          按「学年-学期序号 + 学习方式 + 目标班级名」自动生成，跟随上方班级/学期联动；同一班级下名称不能重复
        </div>
      </el-form-item>

      <el-form-item label="复制内容">
        <span class="text-soft" style="font-size: 12px">
          已选教学任务、周次（集中班排课周次 / 周次组）{{ carrySlots ? '、排课记录' : '' }}；
          不会新建教学任务或课程
        </span>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="saving" :disabled="!form.sourceId || !form.classId"
        @click="submit">复制</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import { sheetNameBase, uniqueSheetName } from '@/utils/sheetName'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  /** 当前列表中的排课单（作为源可选范围） */
  sheets: { type: Array, default: () => [] },
  /** 行内复制时固定的源排课单 id；为空表示从顶部按钮进入，可自选 */
  sourceId: { type: Number, default: null },
  /** 班级下拉选项（含 class_form，用于只列同班型班级） */
  classOptions: { type: Array, default: () => [] },
  /** 学期下拉选项（学期编码字符串列表） */
  semesterOptions: { type: Array, default: () => [] }
})
const emit = defineEmits(['update:modelValue', 'copied'])

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v)
})

const lockedSourceId = computed(() => props.sourceId || null)
const saving = ref(false)
const form = reactive({ sourceId: null, classId: null, semester: '', name: '' })

const sourceSheet = computed(() => props.sheets.find((s) => s.id === form.sourceId) || null)
/** 教学任务按班型归类：目标班级只能是源排课单同班型的班级 */
const targetClasses = computed(() => {
  const classForm = sourceSheet.value?.class_form
  return classForm ? props.classOptions.filter((o) => o.class_form === classForm) : props.classOptions
})
/** 只有学期与源排课单一致时才会带走排课记录 */
const carrySlots = computed(() => {
  const src = sourceSheet.value
  if (!src) return false
  return (form.semester || '') === (src.semester || '')
})
const semesterHint = computed(() => {
  const src = sourceSheet.value
  if (!src) return '先选源排课单，默认沿用其学期'
  const n = src.slot_count || 0
  if (carrySlots.value) {
    return n
      ? `与源排课单同学期，${n} 条排课记录一并复制`
      : '与源排课单同学期，排课记录一并复制（源单暂无排课）'
  }
  return `已换学期：只复制新学期下已有的教学任务，源单的 ${n} 条排课记录留在原单不跨学期挪课`
})

function sourceLabel(s) {
  return `${s.name}（${s.task_count || 0} 个教学任务 / ${s.slot_count || 0} 条排课）`
}

/**
 * 副本名称跟随「目标班级 + 学期」自动生成（与新建排课单同一套规则），
 * 不再按源单名生成，杜绝「名称二班、实际绑一班」的错位。
 * 手工改过名称后，切换班级/学期不再覆盖。
 */
const autoName = ref('')
let siblingNames = []
let nameToken = 0

function targetClassOpt() {
  return props.classOptions.find((o) => Number(o.value) === Number(form.classId)) || {}
}

async function suggestName() {
  // 手工改过名称就不动了（只在名称为空或仍是自动生成值时刷新）
  if (form.name && form.name !== autoName.value) return
  if (!form.classId || !form.semester) {
    autoName.value = ''
    form.name = ''
    return
  }
  const token = ++nameToken
  siblingNames = []
  try {
    const res = await api.schedSheets({ class_id: form.classId })
    if (token !== nameToken) return
    siblingNames = (res.items || []).map((s) => s.name || '')
  } catch { /* 取不到时按规则生成，重名由后端校验拦截 */ }
  if (token !== nameToken) return
  // 异步期间用户可能手工改了名称，改过就不再覆盖
  if (form.name && form.name !== autoName.value) return
  const base = sheetNameBase(form.semester, targetClassOpt())
  autoName.value = uniqueSheetName(base, siblingNames)
  form.name = autoName.value
}

function onSourceChange() {
  const sheet = sourceSheet.value
  form.classId = sheet?.class_id ?? null
  form.semester = sheet?.semester || ''
  // 换源视为一次新的复制：重置名称后按目标班级重新生成
  form.name = ''
  autoName.value = ''
  suggestName()
}

function onClassChange() {
  suggestName()
}

function onSemesterChange() {
  suggestName()
}

watch(() => props.modelValue, (v) => {
  if (!v) return
  const source = props.sourceId
    ? props.sheets.find((s) => s.id === props.sourceId)
    : props.sheets[0]
  form.sourceId = source?.id ?? null
  form.classId = source?.class_id ?? null
  form.semester = source?.semester || ''
  form.name = ''
  autoName.value = ''
  suggestName()
})

async function submit() {
  if (!form.sourceId) return
  if (!form.classId) {
    ElMessage.warning('请选择目标班级')
    return
  }
  if (!form.name.trim()) {
    ElMessage.warning('请填写新排课名称')
    return
  }
  saving.value = true
  try {
    const created = await api.schedCopySheet(form.sourceId, {
      name: form.name.trim(), class_id: form.classId, semester: form.semester || ''
    })
    const parts = [`已复制为「${created.name}」`, `${created.copied_tasks || 0} 个教学任务`]
    if (created.copied_slots) parts.push(`${created.copied_slots} 条排课记录`)
    if (created.skipped_slots) parts.push(`${created.skipped_slots} 条排课留在源单`)
    ElMessage.success(parts.join('，'))
    visible.value = false
    emit('copied', created)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}
</script>
