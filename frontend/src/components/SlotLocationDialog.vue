<template>
  <el-dialog v-model="visible" title="设置上课地点" width="480px" :close-on-click-modal="false">
    <div v-if="slot" class="loc-course">
      {{ slot.course_name }}{{ slot.section_no ? ' ' + slot.section_no : '' }}
      <span class="text-soft">· {{ slot.teacher_names || slot.teacher_name }}</span>
    </div>
    <el-form label-width="84px" style="margin-top: 12px">
      <el-form-item label="教室场地">
        <el-select
          v-model="venueId" filterable clearable reserve-keyword
          placeholder="选择已录入的教室场地" style="width: 100%"
          :loading="loading"
        >
          <el-option v-for="v in venues" :key="v.id" :label="venueLabel(v)" :value="v.id" />
        </el-select>
      </el-form-item>
      <el-form-item v-if="picked" label="地点预览">
        <div class="loc-preview">{{ venueLabel(picked) }}</div>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="saving" :disabled="!venueId || disabled" @click="save">保存</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  disabled: { type: Boolean, default: false },
  /** 待编辑的排课记录（serialize_slot 输出，需含 id / task_id / semester / venue_id） */
  slot: { type: Object, default: null }
})
const emit = defineEmits(['update:modelValue', 'saved'])

const visible = ref(false)
const venues = ref([])
const venueId = ref(null)
const loading = ref(false)
const saving = ref(false)

const picked = computed(() => venues.value.find((v) => v.id === venueId.value) || null)

watch(() => props.modelValue, async (v) => {
  visible.value = v
  if (!v) return
  venueId.value = props.slot?.venue_id || null
  if (!venues.value.length) {
    loading.value = true
    try {
      const res = await api.list('venues', { page_size: 500, page: 1 })
      venues.value = res.items || []
    } catch (e) {
      ElMessage.error(e.message)
    } finally {
      loading.value = false
    }
  }
})
watch(visible, (v) => emit('update:modelValue', v))

/** 教室文案：楼栋(简称)-房间号，如 SD-101；简称为空时用楼栋全名 */
function venueLabel(v) {
  const where = v.building_short_name || v.building_name || ''
  return where ? `${where}-${v.room_no || ''}` : (v.room_no || '')
}

async function save() {
  if (props.disabled || !props.slot || !picked.value) return
  saving.value = true
  try {
    const v = picked.value
    const payload = {
      task_id: props.slot.task_id,
      semester: props.slot.semester,
      venue_id: v.id,
      // 地点快照：课表显示用「简称-房间号」，校区/楼栋/房间号保留结构化信息
      campus: v.campus_name || '',
      building: v.building_name || '',
      room_name: v.room_no || '',
      class_location: venueLabel(v)
    }
    if (props.slot.id) {
      // 已保存的排课：直接写库（合班课程会自动镜像到其它开课班级）
      const res = await api.schedUpdateSlot(props.slot.id, payload)
      const n = res?.merged_sync?.classes || 0
      ElMessage.success(n > 0 ? `已更新上课地点，合班已同步 ${n} 个班级` : '已更新上课地点')
    } else {
      // 草稿（尚未保存到数据库）：仅回传所选教室，由网格在保存排课时一并写入
      ElMessage.success('已记录上课地点（保存排课时一并写入）')
    }
    visible.value = false
    emit('saved', { ...props.slot, ...payload })
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.loc-course { font-weight: 600; font-size: 14px; }
.text-soft { color: var(--text-soft); font-weight: 400; font-size: 12px; }
.loc-preview {
  padding: 6px 10px; background: #f4f6fa; border-radius: 4px;
  color: #1f2d3d; font-size: 13px;
}
</style>
