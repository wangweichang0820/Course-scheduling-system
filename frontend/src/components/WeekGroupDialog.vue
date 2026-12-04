<template>
  <el-dialog
    :model-value="modelValue"
    title="排课周次组"
    width="640px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-loading="loading">
      <div class="wg-tip">
        周次组是排课单级别的周次预设。先预设若干组（如「第 1-8 周」「第 9-16 周」），
        之后在排课页点一个周次组、再点教学任务，即可按该组的周次排课。多个组可包含相同周次。
      </div>

      <div class="wg-list">
        <div v-for="g in groups" :key="g.id" class="wg-item">
          <div class="wg-item-main">
            <span class="wg-name">{{ g.name }}</span>
            <span class="wg-weeks">{{ weeksText(g.week_pattern) }}</span>
          </div>
          <div class="wg-item-ops">
            <el-button size="small" link type="primary" @click="editGroup(g)">编辑</el-button>
            <el-button size="small" link type="danger" @click="delGroup(g)">删除</el-button>
          </div>
        </div>
        <div v-if="!groups.length" class="wg-empty">还没有周次组，点击下方「新增周次组」开始</div>
      </div>

      <el-button class="wg-add" type="primary" plain :icon="'Plus'" @click="openCreate">新增周次组</el-button>
    </div>

    <el-dialog
      :model-value="formVisible"
      :title="editingId ? '编辑周次组' : '新增周次组'"
      width="480px"
      append-to-body
      @update:model-value="formVisible = $event"
    >
      <el-form :model="form" label-width="80px">
        <el-form-item label="组名称" required>
          <el-input v-model="form.name" placeholder="如：第 1-8 周" />
        </el-form-item>
        <el-form-item label="周次">
          <div>
            <div class="wg-quick">
              <el-button size="small" link type="primary" @click="selectAll">全选</el-button>
              <el-button size="small" link @click="clearWeeks">清空</el-button>
            </div>
            <el-checkbox-group v-model="form.weeks" class="wg-weeks">
              <el-checkbox
                v-for="w in weekOptions"
                :key="w"
                :value="w"
                border
                size="small"
              >{{ w }}</el-checkbox>
            </el-checkbox-group>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="formVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveGroup">保存</el-button>
      </template>
    </el-dialog>
  </el-dialog>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api'
import { patternToWeeks, sortByWeekRange, weeksToPattern, weeksToText } from '@/utils/weeks'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  sheetId: { type: [Number, null], default: null },
  semesterWeeks: { type: Number, default: 24 }
})
const emit = defineEmits(['update:modelValue', 'saved'])

const loading = ref(false)
const groups = ref([])
const formVisible = ref(false)
const editingId = ref(null)
const saving = ref(false)
const form = ref({ name: '', weeks: [] })

const weekOptions = computed(() => {
  const n = Number(props.semesterWeeks) || 24
  return Array.from({ length: n }, (_, i) => i + 1)
})

function weeksText(pattern) {
  const weeks = patternToWeeks(pattern)
  if (!weeks.length) return '未选周次'
  return `第 ${weeksToText(weeks, { unit: '' })} 周`
}

async function load() {
  if (!props.sheetId) return
  loading.value = true
  try {
    const res = await api.schedWeekGroups(props.sheetId)
    groups.value = sortByWeekRange(res.items || [])
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

watch(() => props.modelValue, (v) => { if (v) load() })

function openCreate() {
  editingId.value = null
  form.value = { name: '', weeks: [] }
  formVisible.value = true
}
function editGroup(g) {
  editingId.value = g.id
  form.value = { name: g.name, weeks: patternToWeeks(g.week_pattern) }
  formVisible.value = true
}
function selectAll() { form.value.weeks = [...weekOptions.value] }
function clearWeeks() { form.value.weeks = [] }

async function saveGroup() {
  if (!form.value.name.trim()) { ElMessage.warning('请填写组名称'); return }
  saving.value = true
  try {
    const payload = {
      name: form.value.name.trim(),
      week_pattern: weeksToPattern(form.value.weeks, weekOptions.value.length)
    }
    if (editingId.value) {
      await api.schedUpdateWeekGroup(editingId.value, payload)
    } else {
      await api.schedCreateWeekGroup(props.sheetId, payload)
    }
    ElMessage.success('已保存')
    formVisible.value = false
    await load()
    emit('saved')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

async function delGroup(g) {
  try {
    await ElMessageBox.confirm(
      `确认删除周次组「${g.name}」？已排课记录不受影响。`,
      '删除确认',
      { type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await api.schedDeleteWeekGroup(g.id)
    ElMessage.success('已删除')
    await load()
    emit('saved')
  } catch (e) {
    ElMessage.error(e.message)
  }
}
</script>

<style scoped>
.wg-tip { font-size: 12px; color: var(--text-soft); line-height: 1.6; margin-bottom: 12px; }
.wg-list { display: flex; flex-direction: column; gap: 8px; }
.wg-item {
  display: flex; align-items: center; justify-content: space-between;
  padding: 8px 12px; border: 1px solid var(--border); border-radius: 6px;
}
.wg-item-main { display: flex; flex-direction: column; gap: 2px; }
.wg-name { font-weight: 600; }
.wg-weeks { font-size: 12px; color: var(--text-soft); }
.wg-empty { color: var(--text-soft); font-size: 13px; padding: 16px 0; text-align: center; }
.wg-add { margin-top: 12px; }
.wg-quick { margin-bottom: 6px; }
.wg-weeks { display: flex; flex-wrap: wrap; gap: 6px; }
</style>
