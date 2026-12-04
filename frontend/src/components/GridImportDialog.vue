<template>
  <el-dialog v-model="visible" title="课表识别导入教学任务" width="1120px" top="5vh" destroy-on-close>
    <el-alert type="info" :closable="false" show-icon style="margin-bottom: 12px"
      title="上传院系下发的网格课表（一个格子里塞了课程、教师、【课序号】、周次和教室），系统按班级区块识别成教学任务行。" />

    <!-- ① 选文件并识别 -->
    <div class="grid-step">
      <span class="step-badge">1</span>
      <span class="step-title">选择课表文件</span>
      <el-upload :auto-upload="false" :limit="1" accept=".xlsx,.xlsm" :show-file-list="false"
        :on-change="onFileChange">
        <template #trigger>
          <el-button :icon="'FolderOpened'">选择文件</el-button>
        </template>
        <el-button type="primary" style="margin-left: 10px" :icon="'View'" :loading="recognizing"
          :disabled="!file" @click="recognize">识别课表</el-button>
      </el-upload>
      <span v-if="file" class="file-name ellipsis" :title="file.name">{{ file.name }}</span>
    </div>

    <template v-if="pv">
      <!-- ② 学期与开课班级映射 -->
      <div class="grid-step">
        <span class="step-badge">2</span>
        <span class="step-title">核对学期与开课班级</span>
        <span class="step-tip">识别到的班级建议可以改；班级不会自动建档，没选班级的区块其行不会被提交。</span>
      </div>
      <div class="grid-semester">
        <span>学期</span>
        <el-select v-model="semester" filterable style="width: 220px">
          <el-option v-for="s in semesterOptions" :key="s" :label="s" :value="s" />
        </el-select>
        <el-tag v-if="detectedMissing" type="danger" size="small" effect="plain">
          课表学期「{{ pv.semester_detected }}」在「学年学期」里不存在，请先创建或改选其它学期
        </el-tag>
        <span class="step-tip">{{ pv.message }}</span>
      </div>

      <el-table :data="pv.blocks" border size="small" max-height="230" style="margin-top: 10px">
        <el-table-column prop="sheet" label="工作表" width="120" show-overflow-tooltip />
        <el-table-column prop="title" label="课表区块" min-width="220" show-overflow-tooltip />
        <el-table-column prop="class_form" label="授课形式" width="130" />
        <el-table-column label="课程门数" width="80" align="center">
          <template #default="{ row }">{{ row.offering_count }}</template>
        </el-table-column>
        <el-table-column label="开课班级" min-width="320">
          <template #default="{ row }">
            <el-select v-model="mapping[row.key]" multiple filterable collapse-tags
              collapse-tags-tooltip placeholder="按班型自动匹配，可手工调整" style="width: 100%"
              @change="onMappingChange">
              <el-option v-for="c in classOptions(row.class_form)" :key="c.id" :label="c.name"
                :value="c.name">
                <span>{{ c.name }}</span>
                <span class="opt-meta">{{ c.class_form }} · {{ c.student_count || 0 }}人</span>
              </el-option>
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="匹配" width="96" align="center">
          <template #default="{ row }">
            <el-tag v-if="!mapping[row.key]?.length" size="small" type="danger" effect="plain">
              未选班级
            </el-tag>
            <el-tag v-else-if="!isAutoMatch(row)" size="small" type="warning" effect="plain">
              已手工改
            </el-tag>
            <el-tag v-else size="small" type="success" effect="plain">自动匹配</el-tag>
          </template>
        </el-table-column>
      </el-table>

      <!-- ③ 识别结果预览 -->
      <div class="grid-step">
        <span class="step-badge">3</span>
        <span class="step-title">识别结果预览</span>
        <span class="step-tip">
          共 {{ pv.task_count }} 条教学任务 / {{ pv.session_count }} 次课，
          <b :class="{ 'text-danger': pv.flagged_count > 0 }">{{ pv.flagged_count }}</b> 条带提示，
          确认后进入「导入与确认」逐行核对。
        </span>
      </div>
      <el-table :data="pv.rows" border size="small" max-height="300"
        :row-class-name="({ row }) => (row.flags?.length ? 'row-flag' : '')">
        <el-table-column prop="row_no" label="行" width="52" align="center" />
        <el-table-column prop="course" label="课程" min-width="200" show-overflow-tooltip />
        <el-table-column prop="section_no" label="课序号" width="76" align="center">
          <template #default="{ row }">{{ row.section_no || '—' }}</template>
        </el-table-column>
        <el-table-column label="开课班级" min-width="180" class-name="cell-wrap">
          <template #default="{ row }">
            <span :class="{ 'text-danger': !rowClasses(row).length }">
              {{ rowClasses(row).join('、') || '未选班级' }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="任课教师" min-width="140" class-name="cell-wrap">
          <template #default="{ row }">
            <span>{{ row.teachers.join('/') || '—' }}</span>
            <span v-if="row.flags?.some(f => f.startsWith('任课教师超过两位'))" class="text-danger">
              （多余：{{ extraTeacherText(row) }}）
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="class_form" label="授课形式" width="120" class-name="cell-wrap" />
        <el-table-column label="课次" width="60" align="center">
          <template #default="{ row }">{{ row.session_count }}</template>
        </el-table-column>
        <el-table-column label="课表备注" min-width="260" class-name="cell-wrap">
          <template #default="{ row }">
            <div class="text-soft" style="font-size: 12px">{{ row.remark || '—' }}</div>
            <div v-if="row.notes?.length" class="text-soft" style="font-size: 12px">
              说明：{{ row.notes.join('、') }}
            </div>
          </template>
        </el-table-column>
        <el-table-column label="提示" min-width="220" class-name="cell-wrap">
          <template #default="{ row }">
            <div v-for="f in row.flags" :key="f" class="text-danger" style="font-size: 12px">{{ f }}</div>
          </template>
        </el-table-column>
      </el-table>

      <!-- ④ 提交 -->
      <div class="grid-step">
        <span class="step-badge">4</span>
        <span class="step-title">提交到「导入与确认」</span>
        <div class="grow" />
        <el-button type="primary" :icon="'Upload'" :loading="submitting" :disabled="!usableCount"
          @click="submit">提交待确认（{{ usableCount }} 行）</el-button>
      </div>

      <template v-if="result">
        <el-alert type="warning" :closable="false" show-icon style="margin-top: 4px"
          :title="result.message" />
        <el-descriptions :column="3" border size="small" style="margin-top: 10px">
          <el-descriptions-item label="解析行数">{{ result.total_rows }}</el-descriptions-item>
          <el-descriptions-item label="待确认">{{ result.valid_rows }}</el-descriptions-item>
          <el-descriptions-item label="校验失败">{{ result.invalid_rows }}</el-descriptions-item>
          <el-descriptions-item label="需人工补填">{{ result.flagged_rows || 0 }}</el-descriptions-item>
          <el-descriptions-item label="未提交（没选班级）">{{ result.dropped_rows || 0 }}</el-descriptions-item>
        </el-descriptions>
        <div v-if="result.unmapped_blocks?.length" class="unmapped-list">
          以下区块未选开课班级，其教学任务没有提交：
          <el-tag v-for="b in result.unmapped_blocks" :key="b.key" size="small" type="danger"
            effect="plain">{{ b.title || b.key }}</el-tag>
        </div>
        <div class="import-staged-tip">
          本次导入未写入正式表，请到左侧菜单
          <b>教学任务 → 导入与确认</b> 逐行核对后确认入库。
        </div>
        <el-table v-if="result.errors?.length" :data="result.errors" border size="small"
          height="180px" style="margin-top: 10px">
          <el-table-column prop="row" label="行号" width="70" />
          <el-table-column prop="message" label="校验失败原因" show-overflow-tooltip />
        </el-table>
      </template>
    </template>
  </el-dialog>
</template>

<style scoped>
.grid-step {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 14px 0 8px;
}
.grid-step:first-of-type {
  margin-top: 0;
}
.step-badge {
  width: 20px;
  height: 20px;
  line-height: 20px;
  text-align: center;
  border-radius: 50%;
  background: var(--el-color-primary);
  color: #fff;
  font-size: 12px;
  flex: 0 0 auto;
}
.step-title {
  font-weight: 600;
}
.step-tip {
  color: var(--text-soft);
  font-size: 12px;
}
.file-name {
  max-width: 320px;
  color: var(--text-soft);
  font-size: 12px;
}
.ellipsis {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.grid-semester {
  display: flex;
  align-items: center;
  gap: 10px;
}
.opt-meta {
  float: right;
  color: var(--text-soft);
  font-size: 12px;
}
.grow {
  flex: 1;
}
.text-danger {
  color: #f56c6c;
}
.text-soft {
  color: var(--text-soft);
}
:deep(.row-flag) {
  background: #fef0f0;
}
.unmapped-list {
  margin-top: 10px;
  font-size: 13px;
  line-height: 26px;
}
.unmapped-list .el-tag {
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
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'

const props = defineProps({
  modelValue: { type: Boolean, default: false }
})
const emit = defineEmits(['update:modelValue', 'done'])

const visible = ref(props.modelValue)
const file = ref(null)
const pv = ref(null)
const result = ref(null)
const recognizing = ref(false)
const submitting = ref(false)
const semester = ref('')
const semesterOptions = ref([])
/** 区块 key -> 开课班级名数组 */
const mapping = reactive({})

watch(() => props.modelValue, (v) => {
  visible.value = v
  if (v) reset()
})
watch(visible, (v) => emit('update:modelValue', v))

function reset() {
  file.value = null
  pv.value = null
  result.value = null
  Object.keys(mapping).forEach((k) => delete mapping[k])
  loadSemesters()
}

async function loadSemesters() {
  try {
    const res = await api.schedSemesters()
    semesterOptions.value = res.items || []
  } catch {
    semesterOptions.value = []
  }
}

const detectedMissing = computed(() => {
  const s = pv.value?.semester_detected || ''
  if (!s || !semesterOptions.value.length) return false
  return !semesterOptions.value.includes(s)
})

function classOptions(classForm) {
  const all = pv.value?.classes || []
  const hit = all.filter((c) => (c.class_form || '') === (classForm || ''))
  // 班型对不上时不拦人，让管理员能搜到任意班级手工指定
  return hit.length ? hit : all
}

function isAutoMatch(block) {
  const chosen = mapping[block.key] || []
  const suggested = block.suggested || []
  return chosen.length === suggested.length
    && chosen.every((n) => suggested.includes(n))
}

function rowClasses(row) {
  const out = []
  for (const bk of row.blocks || []) {
    for (const n of mapping[bk] || []) {
      if (!out.includes(n)) out.push(n)
    }
  }
  return out
}

function extraTeacherText(row) {
  const f = (row.flags || []).find((x) => x.startsWith('任课教师超过两位')) || ''
  return f.split('：')[1] || ''
}

const usableCount = computed(() =>
  (pv.value?.rows || []).filter((r) => rowClasses(r).length).length
)

function onFileChange(f) {
  file.value = f.raw
  pv.value = null
  result.value = null
}

function onMappingChange() {
  result.value = null
}

async function recognize() {
  if (!file.value) return
  recognizing.value = true
  result.value = null
  try {
    const res = await api.gridPreview(file.value)
    if (!semesterOptions.value.length) await loadSemesters()
    pv.value = res
    Object.keys(mapping).forEach((k) => delete mapping[k])
    for (const b of res.blocks) mapping[b.key] = [...(b.open_classes || [])]
    // 课表标题里的学期存在就用它，否则退回当前学期，由管理员改选
    const detected = res.semester_detected || ''
    semester.value = semesterOptions.value.includes(detected)
      ? detected
      : (semesterOptions.value[0] || detected)
    ElMessage.success(res.message)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    recognizing.value = false
  }
}

async function submit() {
  if (!file.value || !pv.value) return
  submitting.value = true
  try {
    const res = await api.gridImport(file.value, mapping, semester.value)
    result.value = res
    ElMessage.success(res.message || '已提交，请到「导入与确认」核对入库')
    window.dispatchEvent(new Event('import-badge-refresh'))
    emit('done')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    submitting.value = false
  }
}
</script>
