<template>
  <el-dialog v-model="visible" :title="`导入${title}`" width="720px" destroy-on-close>
    <!-- 教学任务导入统一在「导入与确认」页：进来先选授课形式，模板与校验都按它走 -->
    <div v-if="classFormOptions.length" class="import-form-bar">
      <span class="import-form-label">授课形式</span>
      <el-radio-group v-model="pickedForm" @change="onFormChange">
        <el-radio-button v-for="f in classFormOptions" :key="f" :value="f">{{ f }}</el-radio-button>
      </el-radio-group>
      <div class="text-soft" style="font-size: 12px; margin-top: 4px">
        {{ pickedForm
          ? `下载模板、校验与提交都按「${pickedForm}」；文件里授课形式与之不一致的行会被拦下`
          : '请先选择授课形式，选完才能下载模板和提交' }}
      </div>
    </div>
    <div class="import-template-bar">
      <span>首次导入建议先下载模板，按模板表头逐行填写。</span>
      <el-button link type="primary" :icon="'Download'" :loading="templating"
        :disabled="needForm" @click="downloadTemplate">下载导入模板</el-button>
    </div>
    <el-alert type="info" :closable="false" show-icon style="margin-bottom: 12px" :title="hint" />
    <el-upload :auto-upload="false" :limit="1" accept=".xlsx,.xlsm"
      :on-change="onFileChange" :on-remove="onFileRemove">
      <template #trigger>
        <el-button :icon="'FolderOpened'">选择文件</el-button>
      </template>
      <el-button style="margin-left: 10px" :icon="'View'" :disabled="!file || needForm" :loading="loading"
        @click="preview">校验预览</el-button>
      <el-button type="primary" style="margin-left: 10px" :icon="'Upload'" :loading="loading"
        :disabled="!file || needForm" @click="submit">{{ isTask ? '提交待确认' : '确认导入' }}</el-button>
    </el-upload>

    <template v-if="result">
      <!-- 教学任务：先入中间表，需到「导入与确认」核对后入库 -->
      <template v-if="result.staged">
        <el-alert type="warning" :closable="false" show-icon style="margin-top: 12px"
          :title="result.message" />
        <el-descriptions :column="3" border size="small" style="margin-top: 10px">
          <el-descriptions-item label="解析行数">{{ result.total_rows }}</el-descriptions-item>
          <el-descriptions-item label="待确认">{{ result.valid_rows }}</el-descriptions-item>
          <el-descriptions-item label="校验失败">{{ result.invalid_rows }}</el-descriptions-item>
        </el-descriptions>
        <div class="import-staged-tip">
          本次导入未写入正式表，请到左侧菜单
          <b>教学任务 → 导入与确认</b> 逐行核对后确认入库。
        </div>
        <el-table v-if="result.errors?.length" :data="result.errors" border size="small"
          height="200px" style="margin-top: 10px">
          <el-table-column prop="row" label="行号" width="70" />
          <el-table-column prop="message" label="校验失败原因" show-overflow-tooltip />
        </el-table>
      </template>
      <template v-else>
        <el-alert :type="result.failed ? 'warning' : 'success'" :closable="false" show-icon
          style="margin-top: 12px" :title="result.message" />
        <el-descriptions :column="3" border size="small" style="margin-top: 10px">
          <el-descriptions-item label="总行数">{{ result.total_rows }}</el-descriptions-item>
          <el-descriptions-item label="新增">{{ result.created }}</el-descriptions-item>
          <el-descriptions-item label="更新">{{ result.updated }}</el-descriptions-item>
          <el-descriptions-item label="失败">{{ result.failed }}</el-descriptions-item>
          <el-descriptions-item label="自动建课程">{{ result.courses_created || 0 }}</el-descriptions-item>
          <el-descriptions-item label="自动建教师">{{ result.teachers_created || 0 }}</el-descriptions-item>
        </el-descriptions>
        <el-alert v-if="autoCreatedText" type="warning" :closable="false" show-icon
          style="margin-top: 10px" :title="autoCreatedText" />
        <div v-if="result.auto_courses?.length || result.auto_teachers?.length"
          class="auto-created-list">
          <div v-if="result.auto_courses?.length">
            <span class="auto-created-label">自动建课程：</span>
            <el-tag v-for="c in result.auto_courses" :key="c.code" size="small"
              type="warning" effect="plain">{{ c.code }} {{ c.name }}</el-tag>
          </div>
          <div v-if="result.auto_teachers?.length">
            <span class="auto-created-label">自动建教师：</span>
            <el-tag v-for="t in result.auto_teachers" :key="t.teacher_no" size="small"
              type="info" effect="plain">{{ t.name }}（{{ t.teacher_no }}）</el-tag>
          </div>
        </div>
        <el-table v-if="result.errors?.length" :data="result.errors" border size="small"
          height="220px" style="margin-top: 10px">
          <el-table-column prop="row" label="行号" width="70" />
          <el-table-column prop="label" label="标识" width="150" show-overflow-tooltip />
          <el-table-column prop="message" label="错误原因" show-overflow-tooltip />
        </el-table>
      </template>
    </template>
  </el-dialog>
</template>

<style scoped>
.import-form-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  margin-bottom: 10px;
  padding: 8px 12px;
  border-radius: 6px;
  background: #f5f7fa;
}
.import-form-label {
  font-size: 13px;
  color: #606266;
}
/* 提示单独占一行，避免和单选按钮挤在一起 */
.import-form-bar .text-soft {
  flex: 1 0 100%;
}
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
.auto-created-list {
  max-height: 140px;
  overflow-y: auto;
  margin-top: 8px;
  padding: 8px 10px;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  line-height: 26px;
}
.auto-created-label {
  margin-right: 4px;
  color: #606266;
  font-size: 13px;
}
.auto-created-list .el-tag {
  margin-right: 6px;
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
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  /** 后端模块路径，如 courses */
  path: { type: String, required: true },
  title: { type: String, default: '' },
  /** 表头写法提示 */
  hint: { type: String, default: '' },
  /** 教学任务锁定的授课形式（子菜单入口用；统一入口靠弹窗选择） */
  classForm: { type: String, default: '' },
  /** 非空时改为在弹窗内让管理员选授课形式（导入与确认页统一入口用） */
  classFormOptions: { type: Array, default: () => [] }
})
const emit = defineEmits(['update:modelValue', 'done'])

const visible = ref(props.modelValue)
const file = ref(null)
const result = ref(null)
const loading = ref(false)
const templating = ref(false)
/** 弹窗内选择的授课形式（仅 classFormOptions 非空时使用） */
const pickedForm = ref('')

// 教学任务导入走「导入与确认」中间表，按钮文案与结果展示都不同
const isTask = computed(() => props.path === 'teaching-tasks')
/** 需要选班型但还没选：此时模板下载 / 校验 / 提交都不放行 */
const needForm = computed(() => props.classFormOptions.length > 0 && !pickedForm.value)
const effectiveForm = computed(() =>
  props.classFormOptions.length ? pickedForm.value : props.classForm
)

watch(() => props.modelValue, (v) => {
  visible.value = v
  if (v) {
    file.value = null
    result.value = null
    pickedForm.value = ''
  }
})
watch(visible, (v) => emit('update:modelValue', v))

/** 换班型后上一次的校验结果不再成立（模板与拦截口径都跟着班型走） */
function onFormChange() {
  result.value = null
}

const autoCreatedText = computed(() => {
  const r = result.value
  if (!r?.courses_created && !r?.teachers_created) return ''
  const parts = []
  if (r.courses_created) parts.push(`课程 ${r.courses_created} 门`)
  if (r.teachers_created) parts.push(`教师 ${r.teachers_created} 位`)
  const verb = r.dry_run ? '将自动创建' : '已自动创建'
  return `${verb}${parts.join('、')}，请到课程 / 教师模块补全学时、学分和正式工号`
})

function onFileChange(f) {
  file.value = f.raw
  result.value = null
}

function onFileRemove() {
  file.value = null
  result.value = null
}

async function downloadTemplate() {
  if (needForm.value) return ElMessage.warning('请先选择授课形式')
  templating.value = true
  try {
    const { blob, filename } = await api.importTemplate(props.path, effectiveForm.value)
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

async function preview() {
  if (!file.value) return
  if (needForm.value) return ElMessage.warning('请先选择授课形式')
  loading.value = true
  try {
    result.value = await api.importEntity(props.path, file.value, true, effectiveForm.value)
    ElMessage.info('仅校验，未写入数据库')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

async function submit() {
  if (!file.value) return
  if (needForm.value) return ElMessage.warning('请先选择授课形式')
  loading.value = true
  try {
    const res = await api.importEntity(props.path, file.value, false, effectiveForm.value)
    result.value = res
    if (res.staged) {
      // 教学任务进中间表：正式表未变，但本页的批次列表要重载，所以 done 一样要发
      ElMessage.success(res.message || '已提交，请到「导入与确认」核对入库')
      window.dispatchEvent(new Event('import-badge-refresh'))
      emit('done')
    } else {
      ElMessage.success(res.message || '导入完成')
      emit('done')
    }
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}
</script>
