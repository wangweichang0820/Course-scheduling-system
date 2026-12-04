<template>
  <div>
    <div class="panel" style="padding-top: 12px">
      <div class="toolbar" style="margin-bottom: 6px">
        <span class="panel-title">冲突校验</span>
        <el-tag size="small" type="info">只读体检；忽略后问题移出清单，可在「已忽略记录」里回退</el-tag>
      </div>

      <el-tabs v-model="tab" @tab-change="onTabChange">
        <!-- ============ 页签一：待处理的体检结果 ============ -->
        <el-tab-pane name="audit">
          <template #label>
            <span>冲突校验</span>
            <el-badge v-if="summary.error + summary.warning > 0" :value="summary.error + summary.warning"
              type="danger" class="tab-badge" />
          </template>

          <div class="toolbar">
            <el-select v-model="semester" placeholder="选择学期" style="width: 190px" @change="reload">
              <el-option v-for="s in semesters" :key="s" :label="s" :value="s" />
            </el-select>
            <el-select v-model="classForm" placeholder="全部班型" clearable style="width: 170px" @change="reload">
              <el-option v-for="f in CLASS_FORMS" :key="f" :label="f" :value="f" />
            </el-select>
            <el-select v-model="severity" placeholder="全部级别" clearable style="width: 120px" @change="reload">
              <el-option label="错误" value="error" />
              <el-option label="提醒" value="warning" />
            </el-select>
            <el-select v-model="types" multiple collapse-tags clearable placeholder="全部校验项"
              style="width: 230px" @change="reload">
              <el-option v-for="t in typeOptions" :key="t.value" :label="t.label" :value="t.value" />
            </el-select>
            <el-button :icon="'Refresh'" :loading="loading" :disabled="!semester" @click="reload">重新校验</el-button>
            <div class="grow" />
            <span class="text-soft" style="font-size: 12px">
              扫描 {{ summary.slot_count }} 条排课 · {{ summary.sheet_count }} 张排课单 ·
              涉及 {{ summary.hit_sheet_count }} 张排课单 / {{ summary.teacher_count }} 位老师
            </span>
          </div>

          <el-row :gutter="12" style="margin-bottom: 14px">
            <el-col v-for="c in cards" :key="c.label" :span="6">
              <div class="stat-card" :class="{ clickable: c.tab }" @click="c.tab && goTab(c.tab)">
                <div class="stat-icon" :style="{ background: c.color }">
                  <el-icon><component :is="c.icon" /></el-icon>
                </div>
                <div>
                  <div class="stat-value" :style="{ color: c.valueColor || '' }">{{ c.value }}</div>
                  <div class="stat-label">{{ c.label }}</div>
                </div>
              </div>
            </el-col>
          </el-row>

          <el-table v-loading="loading" :data="pagedRows" border stripe
            :empty-text="semester ? '未发现需要处理的冲突' : '请选择学期'">
            <el-table-column label="级别" width="78" align="center">
              <template #default="{ row }">
                <el-tag size="small" :type="row.severity === 'error' ? 'danger' : 'warning'" effect="dark">
                  {{ row.severity === 'error' ? '错误' : '提醒' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="label" label="校验项" width="150" />
            <el-table-column prop="subject" label="对象" width="140" show-overflow-tooltip>
              <template #default="{ row }">{{ row.subject || '—' }}</template>
            </el-table-column>
            <el-table-column label="涉及排课" min-width="420">
              <template #default="{ row }">
                <div v-for="s in row.slots" :key="s.slot_id" class="conflict-slot">
                  <el-tag size="small" type="info" effect="plain">{{ s.sheet_name || '无排课单' }}</el-tag>
                  <span class="slot-course">
                    {{ s.course_name || '未命名课程' }}
                    <span class="text-soft">（{{ s.course_code }}{{ s.section_no ? '-' + s.section_no : '' }}）</span>
                  </span>
                  <span class="text-soft">{{ s.class_name || '—' }}</span>
                  <span class="text-soft">{{ s.time_text }}</span>
                  <span v-if="s.location_text" class="text-soft">@{{ s.location_text }}</span>
                </div>
                <div v-if="row.slot_count > row.slots.length" class="text-soft" style="font-size: 12px">
                  另有 {{ row.slot_count - row.slots.length }} 条排课
                </div>
              </template>
            </el-table-column>
            <el-table-column prop="message" label="说明" min-width="320" class-name="cell-wrap" />
            <el-table-column label="操作" width="160" fixed="right" align="center">
              <template #default="{ row }">
                <el-button link type="primary" :disabled="!sheetIdOf(row)" @click="openSheet(row)">查看课表</el-button>
                <el-button link type="info" @click="ignore(row)">忽略</el-button>
              </template>
            </el-table-column>
          </el-table>

          <div class="table-pagination">
            <el-pagination v-model:current-page="page" :page-size="pageSize" :total="rows.length"
              layout="total, prev, pager, next" background />
          </div>
        </el-tab-pane>

        <!-- ============ 页签二：已忽略记录（含快照，可回退） ============ -->
        <el-tab-pane name="ignored">
          <template #label>
            <span>已忽略记录</span>
            <el-badge v-if="historyRows.length > 0" :value="historyRows.length" type="info" class="tab-badge" />
          </template>

          <div class="toolbar">
            <span class="text-soft" style="font-size: 12px">
              共 {{ historyRows.length }} 条 · 回退后问题重新出现在「冲突校验」清单
            </span>
            <div class="grow" />
            <el-select v-model="historySeverity" placeholder="全部级别" clearable style="width: 120px"
              @change="historyPage = 1">
              <el-option label="错误" value="error" />
              <el-option label="提醒" value="warning" />
            </el-select>
            <el-checkbox v-model="historyOnlySemester" size="small" @change="loadHistory">只看当前学期</el-checkbox>
            <el-button :icon="'Refresh'" :loading="loadingHistory" @click="loadHistory">刷新</el-button>
          </div>

          <el-table v-loading="loadingHistory" :data="pagedHistory" border stripe size="small"
            empty-text="还没有忽略过的问题">
            <el-table-column label="级别" width="70" align="center">
              <template #default="{ row }">
                <el-tag size="small" :type="row.severity === 'error' ? 'danger' : 'warning'" effect="dark">
                  {{ row.severity === 'error' ? '错误' : '提醒' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="label" label="校验项" width="130" />
            <el-table-column prop="subject" label="对象" width="130" show-overflow-tooltip>
              <template #default="{ row }">{{ row.subject || '—' }}</template>
            </el-table-column>
            <el-table-column label="涉及排课（当时快照）" min-width="300">
              <template #default="{ row }">
                <div v-for="s in row.slots" :key="s.slot_id" class="conflict-slot">
                  <el-tag size="small" type="info" effect="plain">{{ s.sheet_name || '无排课单' }}</el-tag>
                  <span class="slot-course">{{ s.course_name || '未命名课程' }}</span>
                  <span class="text-soft">{{ s.class_name || '—' }}</span>
                  <span class="text-soft">{{ s.time_text }}</span>
                </div>
                <div v-if="!row.slots || !row.slots.length" class="text-soft">—</div>
              </template>
            </el-table-column>
            <el-table-column prop="message" label="说明" min-width="240" class-name="cell-wrap" />
            <el-table-column prop="note" label="备注" width="150" show-overflow-tooltip>
              <template #default="{ row }">{{ row.note || '—' }}</template>
            </el-table-column>
            <el-table-column label="学期" width="130">
              <template #default="{ row }">{{ row.semester || '—' }}</template>
            </el-table-column>
            <el-table-column label="操作人 / 时间" width="160">
              <template #default="{ row }">
                <div>{{ row.operator || '—' }}</div>
                <div class="text-soft" style="font-size: 12px">{{ row.acted_at }}</div>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="88" fixed="right" align="center">
              <template #default="{ row }">
                <el-button link type="warning" @click="revertHistory(row)">回退</el-button>
              </template>
            </el-table-column>
          </el-table>

          <div class="table-pagination">
            <el-pagination v-model:current-page="historyPage" :page-size="historyPageSize"
              :total="historyRows.length" layout="total, prev, pager, next" background />
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { api } from '@/api'

const CLASS_FORMS = ['全日制', '非全日制周末班', '非全日制集中班']

const router = useRouter()
const route = useRoute()
const tab = ref('audit')
const semesters = ref([])
const semester = ref('')
const classForm = ref('')
const severity = ref('')
const types = ref([])
const typeOptions = ref([])

const loading = ref(false)
const items = ref([])
const summary = ref({
  error: 0, warning: 0, ignored: 0,
  slot_count: 0, sheet_count: 0, hit_slot_count: 0, hit_sheet_count: 0,
  task_count: 0, teacher_count: 0, venue_count: 0, by_type: {}
})

const page = ref(1)
const pageSize = 20
const rows = computed(() => items.value)
const pagedRows = computed(() => rows.value.slice(
  (page.value - 1) * pageSize, page.value * pageSize
))

// 「已忽略」卡片点到第二个页签看记录，其余卡片只做统计展示
const cards = computed(() => [
  {
    label: '错误（须处理）', value: summary.value.error, color: '#f56c6c',
    valueColor: '#f56c6c', icon: 'WarningFilled'
  },
  { label: '提醒（可接受）', value: summary.value.warning, color: '#e6a23c', icon: 'Warning' },
  { label: '已忽略', value: summary.value.ignored, color: '#909399', icon: 'Remove', tab: 'ignored' },
  { label: '涉及任课老师', value: summary.value.teacher_count, color: '#67c23a', icon: 'Avatar' }
])

// ---- 已忽略记录 ----
const history = ref([])
const loadingHistory = ref(false)
const historySeverity = ref('')
const historyOnlySemester = ref(true)
const historyPage = ref(1)
const historyPageSize = 10
const historyRows = computed(() => history.value.filter(
  (r) => !historySeverity.value || r.severity === historySeverity.value
))
const pagedHistory = computed(() => historyRows.value.slice(
  (historyPage.value - 1) * historyPageSize, historyPage.value * historyPageSize
))

function goTab(name) {
  tab.value = name
}

function onTabChange(name) {
  if (name === 'ignored') loadHistory()
}

function sheetIdOf(row) {
  return (row.slots || []).find((s) => s.sheet_id)?.sheet_id || null
}

function openSheet(row) {
  const id = sheetIdOf(row)
  if (id) router.push(`/schedule/sheet/${id}`)
}

async function loadSemesters() {
  const res = await api.schedSemesters()
  semesters.value = res.items || []
  const wanted = String(route.query.semester || '')
  semester.value = (wanted && semesters.value.includes(wanted))
    ? wanted
    : (res.current || semesters.value[0] || '')
}

async function load() {
  if (!semester.value) {
    items.value = []
    return
  }
  loading.value = true
  try {
    const params = { semester: semester.value }
    if (classForm.value) params.class_form = classForm.value
    if (severity.value) params.severity = severity.value
    if (types.value.length) params.types = types.value.join(',')
    const res = await api.schedConflicts(params)
    items.value = res.items || []
    summary.value = res.summary
    typeOptions.value = res.type_options || []
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

async function loadHistory() {
  loadingHistory.value = true
  try {
    const params = {}
    if (historyOnlySemester.value && semester.value) params.semester = semester.value
    const res = await api.schedConflictActions(params)
    history.value = res.items || []
    historyPage.value = 1
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loadingHistory.value = false
  }
}

async function reload() {
  page.value = 1
  await load()
  await loadHistory()
}

// 忽略 / 回退后保持当前筛选并回到第一页，避免刚操作的问题翻页后看不见
async function afterMutation() {
  page.value = 1
  await load()
  await loadHistory()
}

/** 忽略一条问题：只是移出体检清单、不动排课原始数据，一键生效无需确认；
 * 可在「已忽略记录」页签回退 */
async function ignore(row) {
  try {
    const res = await api.actConflict({
      semester: semester.value, action: 'ignored', key: row.key, note: '', item: row
    })
    ElMessage.success(res.message || '已忽略该问题')
    await afterMutation()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

/** 已忽略记录里回退（按记录 id）：同样不动原始数据，一键恢复到体检清单 */
async function revertHistory(record) {
  try {
    const res = await api.deleteConflictAction(record.id)
    ElMessage.success(res.message || '已回退，问题重新出现在体检清单')
    await afterMutation()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

onMounted(async () => {
  try {
    await loadSemesters()
  } catch (e) {
    ElMessage.error(e.message)
  }
  await reload()
})
</script>

<style scoped>
.conflict-slot {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  font-size: 13px;
  line-height: 1.7;
}

.conflict-slot + .conflict-slot {
  margin-top: 2px;
}

.slot-course {
  font-weight: 600;
}

/* 说明列完整多行展示（去掉单行截断），断行不切碎房间号/代码 */
:deep(.cell-wrap .cell) {
  line-height: 1.7;
  word-break: normal;
  overflow-wrap: anywhere;
}

.stat-card.clickable {
  cursor: pointer;
}

.tab-badge {
  margin-left: 8px;
  vertical-align: 2px;
}
</style>
