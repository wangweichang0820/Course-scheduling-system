<template>
  <el-dialog v-model="visible" title="导入上课地点" width="720px" destroy-on-close>
    <div class="import-template-bar">
      <span>建议先「导出排课」拿到在排课程，或下载本模板按七列填写；也支持教务系统导出的排课表原格式。</span>
      <el-button link type="primary" :icon="'Download'" :loading="templating" @click="downloadTemplate">
        下载导入模板
      </el-button>
    </div>
    <el-alert type="info" :closable="false" show-icon style="margin-bottom: 12px" :title="hint" />
    <el-upload :auto-upload="false" :limit="1" accept=".xlsx,.xlsm"
      :on-change="onFileChange" :on-remove="onFileRemove">
      <template #trigger>
        <el-button :icon="'FolderOpened'">选择文件</el-button>
      </template>
      <el-button type="primary" style="margin-left: 10px" :icon="'Upload'" :loading="loading"
        :disabled="!file" @click="submit">提交待确认</el-button>
    </el-upload>

    <template v-if="result">
      <el-alert type="warning" :closable="false" show-icon style="margin-top: 12px" :title="result.message" />
      <el-descriptions :column="3" border size="small" style="margin-top: 10px">
        <el-descriptions-item label="解析行数">{{ result.total_rows }}</el-descriptions-item>
        <el-descriptions-item label="匹配成功">{{ result.valid_rows }}</el-descriptions-item>
        <el-descriptions-item label="未入库">{{ result.invalid_rows }}</el-descriptions-item>
      </el-descriptions>
      <div class="import-staged-tip">
        本次导入未写入排课记录，请关闭弹窗后在本页批次中逐行核对后确认入库；
        <b>只有匹配成功的行会更新地点</b>，未匹配 / 歧义的行一律不写。
      </div>
      <el-table v-if="result.errors?.length" :data="result.errors" border size="small"
        height="200px" style="margin-top: 10px">
        <el-table-column prop="row" label="行号" width="70" />
        <el-table-column prop="message" label="未入库原因" show-overflow-tooltip />
      </el-table>
    </template>
  </el-dialog>
</template>

<style scoped>
.import-template-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
  padding: 8px 12px;
  border-radius: 6px;
  background: #f5f7fa;
  color: #606266;
  font-size: 13px;
}
.import-staged-tip {
  margin-top: 10px;
  padding: 10px 12px;
  border-radius: 6px;
  background: #fdf6ec;
  color: #b88230;
  font-size: 13px;
  line-height: 20px;
}
</style>

<script setup>
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'

const props = defineProps({
  modelValue: { type: Boolean, default: false }
})
const emit = defineEmits(['update:modelValue', 'done'])

const hint =
  '匹配键 = 学年学期 + 课程号 + 课程名称 + 课序号 + 周次 + 星期 + 节次（起始节），七列需与系统内已排记录完全一致；' +
  '匹配不到或存在歧义的行不会入库。学期可写「2026-2027 秋季」或教务编码「2026-2027-1」（第一学期=秋季）。' +
  '地点填「校区 / 教学楼 / 教室号」三级，教室号统一转大写，系统里没有的教室确认后自动补充进「教室场地」；' +
  '纯线上课校区填「线上」、教室号填会议信息。入库只更新地点字段，不动时间 / 周次 / 教师 / 班级，锁定的排课记录自动跳过。'

const visible = ref(props.modelValue)
const file = ref(null)
const result = ref(null)
const loading = ref(false)
const templating = ref(false)

watch(() => props.modelValue, (v) => {
  visible.value = v
  if (v) {
    file.value = null
    result.value = null
  }
})
watch(visible, (v) => emit('update:modelValue', v))

function onFileChange(f) {
  file.value = f.raw
  result.value = null
}
function onFileRemove() {
  file.value = null
  result.value = null
}

async function downloadTemplate() {
  templating.value = true
  try {
    const { blob, filename } = await api.locationTemplate()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    templating.value = false
  }
}

async function submit() {
  if (!file.value) return
  loading.value = true
  try {
    const res = await api.locationImport(file.value)
    result.value = res
    ElMessage.success(res.message || '已提交，请到「上课地点导入」页核对入库')
    window.dispatchEvent(new Event('import-badge-refresh'))
    emit('done')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}
</script>
