<template>
  <el-dialog v-model="visible" title="导出排课" width="560px" destroy-on-close>
    <el-form label-width="110px">
      <el-form-item label="导出内容">
        <span v-if="sheetId">排课单「{{ sheetName || sheetId }}」</span>
        <span v-else>{{ classForm }}（按学期合并该班型全部排课单）</span>
      </el-form-item>

      <el-form-item label="学期">
        <span v-if="sheetId">{{ defaultSemester || '未设置学期' }}</span>
        <el-select v-else v-model="semester" placeholder="请选择学期" style="width: 100%">
          <el-option v-for="s in semesterOptions" :key="s" :label="s" :value="s" />
        </el-select>
      </el-form-item>

      <el-form-item label="排课批次">
        <el-input v-model="batch" placeholder="如 20研究生专业课（海淀专硕）" clearable />
        <div class="text-soft" style="font-size: 12px">仅用于本次导出，不会保存到系统</div>
      </el-form-item>
    </el-form>

    <div class="export-tip">
      导出列严格按教务「排课导入」模板：课程号、课程名、课序号、是否全日制、授课总学时、
      教师号1/名1、教师号2/名2、排课批次、研究生课容量、本科生课容量、上课星期、上课节次、
      持续节次、上课周次码、上课地点、备注、校区、选课限制说明、优先级、是否可选、是否可退。
      仅导出已排课时段；优先级固定 1，是否可选 / 是否可退固定 TRUE。
    </div>

    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="exporting" :disabled="!sheetId && !semester"
        @click="onExport">导出 Excel</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'

/** 排课批次默认值（与教务模板一致） */
const DEFAULT_BATCH = '20研究生专业课（海淀专硕）'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  /** 单张排课单导出时传排课单 id；为空表示按班型 + 学期合并导出 */
  sheetId: { type: Number, default: null },
  sheetName: { type: String, default: '' },
  classForm: { type: String, default: '' },
  /** 单张导出的学期（仅展示）；合并导出时作为默认学期 */
  defaultSemester: { type: String, default: '' },
  semesterOptions: { type: Array, default: () => [] }
})
const emit = defineEmits(['update:modelValue'])

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v)
})

const semester = ref('')
const batch = ref(DEFAULT_BATCH)
const exporting = ref(false)

watch(() => props.modelValue, (v) => {
  if (!v) return
  batch.value = DEFAULT_BATCH
  semester.value = props.defaultSemester || props.semesterOptions[0] || ''
})

async function onExport() {
  if (!props.sheetId && !semester.value) {
    ElMessage.warning('请选择学期')
    return
  }
  exporting.value = true
  try {
    const params = { batch: batch.value }
    if (props.sheetId) params.sheet_id = props.sheetId
    else {
      params.class_form = props.classForm
      params.semester = semester.value
    }
    const { blob, filename } = await api.schedExport(params)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    ElMessage.success('导出完成')
    visible.value = false
  } catch (e) {
    ElMessage.error(e.message || '导出失败')
  } finally {
    exporting.value = false
  }
}
</script>

<style scoped>
.export-tip {
  background: var(--el-fill-color-light);
  border-radius: 4px;
  padding: 10px 12px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--el-text-color-secondary);
}
</style>
