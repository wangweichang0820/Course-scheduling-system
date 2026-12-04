<template>
  <el-dialog v-model="visible" title="节假日管理" width="880px" destroy-on-close>
    <div class="toolbar">
      <el-select v-model="year" style="width: 120px" @change="load">
        <el-option v-for="y in years" :key="y" :label="y + ' 年'" :value="y" />
      </el-select>
      <el-select v-model="kind" placeholder="全部类型" clearable style="width: 150px" @change="load">
        <el-option v-for="k in KINDS" :key="k" :label="k" :value="k" />
      </el-select>
      <div class="grow" />
      <el-button type="primary" :icon="'Plus'" @click="openCreate">新增节假日</el-button>
    </div>

    <el-alert type="info" :closable="false" show-icon style="margin-bottom: 10px"
      title="法定节假日不上课（冲突检测会提示），调休上班日要正常上课；内置数据为公开整理，请对照当年国务院办公厅通知核对。" />

    <el-form v-if="form" :model="form" label-width="70px"
      style="background: #f7f9fc; padding: 12px; border-radius: 8px; margin-bottom: 12px">
      <div style="display: flex; gap: 10px; align-items: flex-start; flex-wrap: wrap">
        <el-form-item label="日期" required style="margin-bottom: 0">
          <el-date-picker v-model="form.day" type="date" value-format="YYYY-MM-DD"
            placeholder="选择日期" style="width: 160px" />
        </el-form-item>
        <el-form-item label="类型" required style="margin-bottom: 0">
          <el-select v-model="form.kind" style="width: 150px">
            <el-option v-for="k in KINDS" :key="k" :label="k" :value="k" />
          </el-select>
        </el-form-item>
        <el-form-item label="名称" style="margin-bottom: 0">
          <el-input v-model="form.name" placeholder="如 国庆节" style="width: 190px" />
        </el-form-item>
        <div style="display: flex; gap: 8px; margin-left: 14px">
          <el-button type="primary" :loading="saving" @click="submit">保存</el-button>
          <el-button @click="form = null">取消</el-button>
        </div>
      </div>
    </el-form>

    <el-table v-loading="loading" :data="rows" border stripe max-height="360">
      <el-table-column prop="day" label="日期" width="120" />
      <el-table-column label="类型" width="140">
        <template #default="{ row }">
          <el-tag size="small" :type="kindType(row.kind)">{{ row.kind }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="name" label="名称" />
      <el-table-column label="操作" width="130" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
          <el-button link type="danger" @click="remove(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>
    <div class="text-soft" style="font-size: 12px; margin-top: 8px">共 {{ rows.length }} 条记录</div>
  </el-dialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api'

const KINDS = ['法定假日', '调休上班日', '周末', '工作日']

const props = defineProps({ modelValue: { type: Boolean, default: false } })
const emit = defineEmits(['update:modelValue', 'changed'])

const visible = ref(props.modelValue)
const rows = ref([])
const loading = ref(false)
const saving = ref(false)
const year = ref(new Date().getFullYear())
const kind = ref('')
const form = ref(null)

const years = computed(() => {
  const y = new Date().getFullYear()
  return [y - 1, y, y + 1, y + 2]
})

watch(() => props.modelValue, (v) => {
  visible.value = v
  if (v) {
    form.value = null
    load()
  }
})
watch(visible, (v) => emit('update:modelValue', v))

function kindType(k) {
  return { 法定假日: 'danger', 调休上班日: 'warning', 周末: 'info', 工作日: '' }[k] || 'info'
}

async function load() {
  loading.value = true
  try {
    const filters = {}
    if (year.value) filters.year = year.value
    if (kind.value) filters.kind = kind.value
    const res = await api.list('holidays', { page: 1, page_size: 500, filters: JSON.stringify(filters) })
    rows.value = res.items
  } finally {
    loading.value = false
  }
}

function openCreate() {
  form.value = { kind: '法定假日', day: `${year.value}-01-01`, name: '' }
}

function openEdit(row) {
  form.value = { ...row }
}

async function submit() {
  if (!form.value?.day) return ElMessage.warning('请选择日期')
  saving.value = true
  try {
    const payload = { ...form.value, year: Number(form.value.day.slice(0, 4)) }
    if (payload.id) await api.update('holidays', payload.id, payload)
    else await api.create('holidays', payload)
    ElMessage.success('保存成功')
    form.value = null
    year.value = payload.year
    await load()
    // 校历着色依赖节假日数据，改完通知父级刷新
    emit('changed')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

async function remove(row) {
  await ElMessageBox.confirm(`确定删除「${row.day} ${row.name}」吗？`, '提示', { type: 'warning' })
  await api.remove('holidays', row.id)
  ElMessage.success('已删除')
  form.value = null
  await load()
  emit('changed')
}

/** 供父级在打开时指定年份 */
function setYear(y) {
  year.value = y
}

defineExpose({ setYear, load })
</script>
