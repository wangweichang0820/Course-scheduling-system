<template>
  <div>
    <div class="panel" style="padding-top: 12px">
      <div class="toolbar" style="margin-bottom: 10px">
        <span class="panel-title">{{ isLocPage ? '上课地点导入' : '导入与确认' }}</span>
        <el-tag size="small" type="info">
          {{ isLocPage
            ? '上课地点 Excel 先进中间表，核对后只回写排课记录的地点字段'
            : '教学任务 Excel 先进中间表，核对后再写入正式表' }}
        </el-tag>
        <div class="grow" />
        <!-- 教学任务的三种导入；上课地点导入已独立到「排课与课表 → 上课地点导入」 -->
        <template v-if="!isLocPage">
          <el-button type="primary" plain :icon="'Upload'" @click="excelVisible = true">导入 Excel</el-button>
          <el-button type="primary" :icon="'Document'" @click="gridVisible = true">课表识别导入</el-button>
          <el-select v-model="formFilter" placeholder="全部班型" clearable style="width: 150px">
            <el-option v-for="f in CLASS_FORMS" :key="f" :label="f" :value="f" />
            <el-option label="未指定班型" :value="UNSET_FORM" />
          </el-select>
        </template>
        <el-button v-else type="primary" plain :icon="'MapLocation'" @click="locVisible = true">上课地点导入</el-button>
        <el-select v-model="statusFilter" placeholder="全部批次" style="width: 140px" @change="loadBatches">
          <el-option label="待确认" value="pending" />
          <el-option label="已入库" value="committed" />
          <el-option label="已作废" value="discarded" />
        </el-select>
        <el-button :icon="'Refresh'" :loading="loadingBatches" @click="loadBatches">刷新</el-button>
      </div>
      <ImportExcelDialog v-if="!isLocPage" v-model="excelVisible" path="teaching-tasks" title="教学任务"
        :hint="importHint" :class-form-options="CLASS_FORMS" @done="loadBatches" />
      <LocationImportDialog v-if="isLocPage" v-model="locVisible" @done="loadBatches" />
      <GridImportDialog v-if="!isLocPage" v-model="gridVisible" @done="loadBatches" />

      <!-- 上：批次卡片，横向排列，点击切换下方明细（按班型 / 状态筛选） -->
      <div v-loading="loadingBatches" class="batch-list">
        <div
          v-for="b in filteredBatches"
          :key="b.id"
          class="batch-card"
          :class="{ active: current && current.id === b.id }"
          @click="openBatch(b)"
        >
          <div class="batch-card-title">
            <el-tag size="small" :type="b.entity === 'location_import' ? 'primary' : 'info'" effect="plain">
              {{ b.entity === 'location_import' ? '地点' : '任务' }}
            </el-tag>
            <span class="ellipsis" :title="b.file_name || '未命名文件'">{{ b.file_name || '未命名文件' }}</span>
            <el-tag size="small" :type="batchTagType(b)" effect="plain">
              {{ batchStatusText(b) }}
            </el-tag>
          </div>
          <div class="batch-card-meta">
            {{ b.semester || '—' }} ·
            {{ b.entity === 'location_import' ? '上课地点' : (b.class_form || '未指定班型') }} ·
            {{ b.uploader || '—' }} · {{ b.created_at }}
          </div>
          <div class="batch-card-stats">
            <span>待确认 <b class="num" :class="{ 'text-danger': b.pending_rows > 0 }">{{ b.pending_rows }}</b>
              / {{ b.total_rows }} 行</span>
            <span v-if="b.committed_rows" class="text-ok">已入库 {{ b.committed_rows }}</span>
            <span v-if="b.invalid_rows" class="text-danger">{{ b.entity === 'location_import' ? '未入库' : '校验失败' }} {{ b.invalid_rows }}</span>
            <span v-if="b.confirmed_at" class="text-soft">{{ b.confirmed_at }}</span>
          </div>
        </div>
        <el-empty v-if="!loadingBatches && !filteredBatches.length" :image-size="60"
          :description="formFilter ? '该班型下暂无导入批次' : '暂无导入批次'" style="flex: 1" />
      </div>

      <!-- 下：所选批次的行明细 -->
      <template v-if="current">
        <div class="toolbar" style="margin: 12px 0 8px">
          <span style="font-weight: 600">{{ current.file_name || '未命名文件' }}</span>
          <el-tag size="small" :type="batchTagType(current)" effect="plain">
            {{ batchStatusText(current) }}
          </el-tag>
          <span class="text-soft" style="font-size: 12px">
            <template v-if="isLocation">
              共 {{ locRecordCount }} 条 · 源 {{ current.total_rows }} 行（仅周次不同或同周次相邻两节已合并）·
              待确认 {{ pendingTabCount }} · 无法匹配 {{ failedTabCount }}
            </template>
            <template v-else>
              共 {{ current.total_rows }} 行 · 待确认 {{ current.pending_rows }} ·
              校验失败 {{ current.invalid_rows }}
            </template>
          </span>
          <div class="grow" />
          <template v-if="current.status === 'pending'">
            <el-button
              size="small" type="primary" :icon="'Check'"
              :disabled="!selectedRows.length" :loading="acting"
              @click="confirmSelected"
            >确认入库（{{ selectedRows.length }}）</el-button>
            <el-button
              size="small" type="success" plain :icon="'Finished'"
              :disabled="!pendingCount" :loading="acting"
              @click="confirmWhole"
            >整批确认</el-button>
            <el-button
              size="small" :icon="'Close'"
              :disabled="!selectedRows.length" :loading="acting"
              @click="skipSelected"
            >排除所选</el-button>
            <!-- 已有行入库的批次是正式数据的来源留档，后端也拒绝作废，这里直接不显示 -->
            <el-button v-if="!current.committed_rows" size="small" type="danger" plain
              :icon="'Delete'" :loading="acting" @click="discardBatch">作废批次</el-button>
          </template>
          <!-- 已作废 / 整批未入库：只清中间表，正式表不受影响，可以真正删掉 -->
          <template v-if="deletable">
            <el-button
              size="small" type="danger" plain :icon="'Delete'"
              :disabled="!selectedRows.length" :loading="acting"
              @click="deleteSelected"
            >删除所选（{{ selectedRows.length }}）</el-button>
            <el-button size="small" type="danger" :icon="'Delete'" :loading="acting"
              @click="deleteBatch">删除批次</el-button>
          </template>
        </div>

        <el-alert
          v-if="autoHint" type="warning" :closable="false" show-icon
          style="margin-bottom: 8px" :title="autoHint"
        />

        <el-tabs v-model="statusTab" class="status-tabs" @tab-change="onTabChange">
          <el-tab-pane name="pending">
            <template #label>待确认<span class="tab-count warn">{{ pendingTabCount }}</span></template>
          </el-tab-pane>
          <el-tab-pane name="committed">
            <template #label>已确认<span class="tab-count ok">{{ committedTabCount }}</span></template>
          </el-tab-pane>
          <el-tab-pane name="failed">
            <template #label>{{ isLocation ? '无法匹配' : '校验失败' }}<span class="tab-count danger">{{ failedTabCount }}</span></template>
          </el-tab-pane>
        </el-tabs>

        <div v-if="isLocation" class="loc-legend">
          「更新排课」= 该地点将写入的系统排课记录条数：一个班级可能因周次/节次拆分有多条记录，地点一并写入；
          标「合班」表示多个班级共用同一时段，地点写入每个班。仅周次不同（节次相同）、或周次相同且相邻两节的源行已合并；
          周次不同的不同时段保持拆分，不会拼出超过两节的连排。
        </div>

        <el-table
          ref="rowsTable"
          v-loading="loadingRows"
          :data="tabRows"
          border
          size="small"
          height="calc(100vh - 400px)"
          row-key="id"
          :row-class-name="rowClassName"
          :empty-text="'该批次没有数据行'"
          @selection-change="onSelectionChange"
        >
          <!-- 已入库的批次没有可操作的行，不显示勾选框，避免「全选」是死的 -->
          <el-table-column
            v-if="current.status === 'pending' || deletable"
            type="selection" width="42" :selectable="rowSelectable"
          />
          <el-table-column prop="row_no" label="行" width="52" align="center" />
          <!-- 上课地点批次：七列匹配键 + 新地点 + 命中情况 -->
          <template v-if="isLocation">
            <el-table-column label="学期" width="110" class-name="cell-wrap">
              <template #default="{ row }">{{ row.labels.semester || '—' }}</template>
            </el-table-column>
            <el-table-column label="课程" min-width="180" class-name="cell-wrap">
              <template #default="{ row }">{{ row.labels.course || '—' }}</template>
            </el-table-column>
            <el-table-column prop="labels.section_no" label="课序号" width="72" align="center" />
            <el-table-column label="任课老师" min-width="120" class-name="cell-wrap">
              <template #default="{ row }">
                {{ row.labels.hit_teachers || row.labels.ref_teacher || '—' }}
              </template>
            </el-table-column>
            <el-table-column label="上课班级" min-width="200" class-name="cell-wrap">
              <template #default="{ row }">
                {{ row.labels.hit_classes || row.labels.ref_class || '—' }}
              </template>
            </el-table-column>
            <el-table-column label="周次" min-width="130" class-name="cell-wrap">
              <template #default="{ row }">
                {{ row.labels.weeks || '—' }}
                <el-tag v-if="row._memberCount > 1" size="small" type="info" effect="plain"
                  style="margin-left: 4px"
                  :title="`合并自源文件第 ${row._memberRowNos.join('、')} 行（仅周次不同，或周次相同的相邻两节，地点相同）`">
                  并{{ row._memberCount }}行
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="星期/节次" width="110" align="center">
              <template #default="{ row }">{{ row.labels.day }} {{ row.labels.period }}</template>
            </el-table-column>
            <el-table-column label="新地点" min-width="180" class-name="cell-wrap">
              <template #default="{ row }">
                <div>{{ [row.labels.campus, row.labels.building, row.labels.room].filter(Boolean).join(' ') || '—' }}</div>
                <el-tag v-if="row.labels.auto_venues?.length" size="small" type="warning" effect="plain">
                  自动补场地 {{ row.labels.auto_venues.length }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="更新排课" width="110" align="center" class-name="cell-wrap">
              <template #default="{ row }">
                <span v-if="row.labels.hits" class="hit-note" :title="hitsTip(row)">
                  <el-tag v-if="hitClassCount(row) > 1" size="small" type="warning" effect="plain"
                    style="margin-right: 4px">合班</el-tag>{{ row.labels.hits }} 条
                </span>
                <span v-else class="text-soft">—</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="96" align="center">
              <template #default="{ row }">
                <el-tag size="small" type="warning" effect="plain">更新地点</el-tag>
              </template>
            </el-table-column>
          </template>
          <template v-else>
          <el-table-column label="学期" width="104" class-name="cell-wrap">
            <template #default="{ row }">{{ row.labels.semester || '—' }}</template>
          </el-table-column>
          <el-table-column label="课程" min-width="190" class-name="cell-wrap">
            <template #default="{ row }">
              <div>{{ row.labels.course || '—' }}</div>
              <el-tag v-if="row.labels.auto_courses?.length" size="small" type="warning" effect="plain">
                自动建课程 {{ row.labels.auto_courses.length }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="开课班级" min-width="230" class-name="cell-wrap">
            <template #default="{ row }">{{ row.labels.open_classes || '—' }}</template>
          </el-table-column>
          <el-table-column prop="labels.section_no" label="课序号" width="76" align="center" />
          <el-table-column label="任课老师" min-width="120" class-name="cell-wrap">
            <template #default="{ row }">
              <div>{{ row.labels.teachers || '—' }}</div>
              <el-tag v-if="row.labels.auto_teachers?.length" size="small" type="info" effect="plain">
                自动建教师 {{ row.labels.auto_teachers.length }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="labels.class_form" label="授课形式" width="112" class-name="cell-wrap" />
          <el-table-column label="课程容量" width="80" align="center">
            <template #default="{ row }">{{ row.labels.capacity ?? '—' }}</template>
          </el-table-column>
          <el-table-column label="选课限制" min-width="200" class-name="cell-wrap">
            <template #default="{ row }">
              <span class="text-soft">{{ row.labels.restriction || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="96" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="row.action === 'updated' ? 'warning' : 'success'" effect="plain">
                {{ row.action === 'updated' ? '覆盖更新' : '新增' }}
              </el-tag>
            </template>
          </el-table-column>
          </template>
          <el-table-column label="状态" width="96" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="rowTagType(row.status)" effect="dark">
                {{ rowStatusText(row.status) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="备注 / 提示" min-width="330" class-name="cell-wrap">
            <template #default="{ row }">
              <div v-if="row.error" class="text-danger" style="font-size: 12px">{{ row.error }}</div>
              <div v-if="row.labels.note" class="text-warn" style="font-size: 12px">{{ row.labels.note }}</div>
              <div v-if="row.labels.auto_venues?.length" class="text-warn" style="font-size: 12px">
                将自动补充场地：{{ row.labels.auto_venues.join('、') }}
              </div>
              <div v-if="row.labels.remark" class="text-soft" style="font-size: 12px">
                {{ row.labels.remark }}
              </div>
              <div v-if="row.labels.grid_remark" class="text-soft" style="font-size: 12px">
                课表识别说明（不覆盖原备注）：{{ row.labels.grid_remark }}
              </div>
              <div v-if="row.labels.remark_note" class="text-soft" style="font-size: 12px">
                {{ row.labels.remark_note }}
              </div>
              <div v-for="(f, i) in row.labels.flags || []" :key="i" class="text-warn"
                style="font-size: 12px">提示：{{ f }}</div>
              <div v-if="row.committed_at" class="text-soft" style="font-size: 12px">入库时间 {{ row.committed_at }}</div>
            </template>
          </el-table-column>
        </el-table>
      </template>
      <el-empty v-else description="点击上方批次查看待确认的行" />
    </div>
  </div>
</template>

<style scoped>
.batch-list {
  display: flex;
  gap: 10px;
  overflow-x: auto;
  min-height: 96px;
  padding: 2px 2px 10px;
}
.batch-card {
  flex: 0 0 auto;
  width: 300px;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px 12px;
  background: #fff;
  cursor: pointer;
  transition: border-color 0.15s, box-shadow 0.15s, background 0.15s;
}
.batch-card:hover {
  border-color: var(--el-color-primary-light-5);
  box-shadow: 0 1px 6px rgba(16, 24, 40, 0.08);
}
.batch-card.active {
  border-color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
}
.batch-card-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
  line-height: 20px;
}
.batch-card-title .ellipsis {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.batch-card-meta {
  margin-top: 4px;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-soft);
}
.batch-card-stats {
  margin-top: 6px;
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
  font-size: 12px;
}
.batch-card-stats .num {
  font-weight: 600;
}
.status-tabs {
  margin-bottom: 6px;
}
.status-tabs :deep(.el-tabs__header) {
  margin-bottom: 8px;
}
.tab-count {
  display: inline-block;
  min-width: 18px;
  margin-left: 6px;
  padding: 0 6px;
  border-radius: 9px;
  font-size: 12px;
  line-height: 18px;
  text-align: center;
  color: #fff;
}
.tab-count.warn {
  background: #e6a23c;
}
.tab-count.ok {
  background: #67c23a;
}
.tab-count.danger {
  background: #f56c6c;
}
.text-danger {
  color: #f56c6c;
}
.text-ok {
  color: #67c23a;
}
/* 课表识别的待补填提示：比标红的校验失败温和一档，但仍要显眼 */
.text-warn {
  color: #b88230;
}
/* 校验失败整行标红、已排除置灰，一眼看出哪些行不会入库 */
:deep(.row-failed) {
  background: #fef0f0;
}
:deep(.row-skipped) {
  color: #909399;
}
/* 命中记录注解（合班/同班）：虚线下划线 + help 光标，提示可悬停看含义 */
.hit-note {
  cursor: help;
  color: #606266;
  text-decoration: underline dotted #c0c4cc;
  text-underline-offset: 2px;
}
/* 地点明细口径说明：解释「更新排课」条数与合班含义，避免误读 */
.loc-legend {
  margin: 0 0 8px;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-soft);
}
</style>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api'
import GridImportDialog from '@/components/GridImportDialog.vue'
import ImportExcelDialog from '@/components/ImportExcelDialog.vue'
import LocationImportDialog from '@/components/LocationImportDialog.vue'

/** 与后端 CLASS_FORM_OPTIONS 一致；课表识别等未指定班型的批次单独可筛 */
const CLASS_FORMS = ['全日制', '非全日制周末班', '非全日制集中班']
const UNSET_FORM = '__unset__'

const route = useRoute()
/** 同一组件挂两个菜单：排课模块下 = 上课地点导入页；教学任务下 = 导入与确认页 */
const isLocPage = computed(() => route.meta?.entity === 'location_import')

const statusFilter = ref('pending')
const formFilter = ref('')
const gridVisible = ref(false)
const excelVisible = ref(false)
const locVisible = ref(false)
const batches = ref([])
const current = ref(null)
const rows = ref([])
const selectedRows = ref([])
const loadingBatches = ref(false)
const loadingRows = ref(false)
const acting = ref(false)
const rowsTable = ref(null)
/** 明细按三状态分页签：待确认（含已排除）/ 已确认 / 无法匹配（校验失败） */
const statusTab = ref('pending')

const importHint = computed(() =>
  '建议先「导出 Excel」拿到模板再填写；表头需与教学任务字段一致（学期、课程、课序号、开课班级、任课老师、学时等）。' +
  '课程 / 教师不存在时自动创建，开课班级必须提前存在；' +
  '文件里「授课形式」与所选班型不一致的行会被拦下。' +
  '「备注」列导入时统一写入「请尽量安排主校区。」，文件里填了也不保留（课表识别导入的推导备注除外）。'
)

/** 班型是批次属性，接口一次返回全部批次，这里直接在前端筛 */
const filteredBatches = computed(() => {
  if (!formFilter.value) return batches.value
  return batches.value.filter((b) => {
    const form = b.class_form || ''
    return formFilter.value === UNSET_FORM ? !form : form === formFilter.value
  })
})

// 筛选切换后：当前批次不在列表里就清掉明细，避免看着 A 班型的批次操作 B 班型
watch(filteredBatches, (list) => {
  if (!list.length) {
    current.value = null
    rows.value = []
    return
  }
  if (!list.some((b) => b.id === current.value?.id)) openBatch(list[0])
})

const pendingCount = computed(() => rows.value.filter((r) => r.status === 'pending').length)

/**
 * 地点批次展示层合并（两阶段，保证不产生歧义）：
 * 阶段1 仅周次不同：节次区间完全相同的源行合并，周次取并节；
 * 阶段2 仅节次不同：周次集合完全相同、且为相邻「单节」的行才合并成 ≤2 连排（如 第1节+第2节→第1-2节）。
 * 已是两节的块（4-5 / 6-7）不再互并，避免出现现实中不存在的「第4-7节」；
 * 周次集合不同的行绝不跨并，保持拆分。勾选入库时展开回底层行 id（selectedMemberIds）。
 */
function locBaseKey(r) {
  const l = r.labels || {}
  return [r.status, l.semester, l.course, l.section_no, l.day,
    l.campus, l.building, l.room, l.hit_classes].join('¦')
}
function normPeriods(r) {
  const n = r.raw?._norm || {}
  const s = Number(n.period) || 0
  const e = Number(n.period_end) || s
  const out = []
  for (let p = s; p > 0 && p <= e; p++) out.push(p)
  return out
}
function pad2(n) { return String(n).padStart(2, '0') }
/** 合并行周次文本：并集后按后端两位补零口径输出「13、17、18周」 */
function mergedWeeksText(members) {
  const set = new Set()
  for (const m of members) for (const w of (m.raw?._norm?.weeks || [])) set.add(Number(w))
  const list = [...set].filter((w) => w >= 1).sort((a, b) => a - b)
  if (!list.length) return members[0]?.labels?.weeks || ''
  const parts = []
  let a = list[0]
  let b = list[0]
  for (const w of list.slice(1)) {
    if (w === b + 1) { b = w; continue }
    parts.push(a === b ? pad2(a) : `${pad2(a)}-${pad2(b)}`)
    a = b = w
  }
  parts.push(a === b ? pad2(a) : `${pad2(a)}-${pad2(b)}`)
  return parts.join('、') + '周'
}
/** 连续节次列表 -> 「第4-5节」/「第6节」 */
function formatPeriods(list) {
  if (!list.length) return ''
  const a = list[0]
  const b = list[list.length - 1]
  return a === b ? `第${a}节` : `第${a}-${b}节`
}
/** 合并行更新条数：底层排课记录(slot)去重并集，避免连排拆行重复计数 */
function mergedSlotCount(members) {
  const set = new Set()
  for (const m of members) for (const id of (m.raw?._slot_ids || [])) set.add(id)
  return set.size || (members[0]?.labels?.hits || 0)
}
function buildMergedRow(g) {
  const members = [...g.members].sort((a, b) => a.row_no - b.row_no)
  if (members.length === 1) return members[0]
  const base = {
    ...members[0],
    _memberIds: members.map((m) => m.id),
    _memberRowNos: members.map((m) => m.row_no),
    _memberCount: members.length,
  }
  base.labels = {
    ...members[0].labels,
    weeks: mergedWeeksText(members),
    period: formatPeriods(g.periods),
    hits: mergedSlotCount(members),
  }
  return base
}
function mergeLocRows(list) {
  // 阶段1：节次区间相同 -> 合并周次
  const phase1 = new Map()
  for (const r of list) {
    const periods = normPeriods(r)
    const key = `${locBaseKey(r)}¦${periods.join(',')}`
    if (!phase1.has(key)) phase1.set(key, { base: locBaseKey(r), periods, members: [] })
    phase1.get(key).members.push(r)
  }
  // 阶段2：周次集合相同 -> 相邻单节才并成 ≤2 连排
  const phase2 = new Map()
  for (const g of phase1.values()) {
    const weeks = new Set()
    for (const m of g.members) for (const w of (m.raw?._norm?.weeks || [])) weeks.add(Number(w))
    const weeksArr = [...weeks].sort((a, b) => a - b)
    const key = `${g.base}¦${weeksArr.join(',')}`
    if (!phase2.has(key)) phase2.set(key, [])
    phase2.get(key).push({ ...g, weeksArr })
  }
  const out = []
  for (const entries of phase2.values()) {
    entries.sort((a, b) => a.periods[0] - b.periods[0])
    let acc = null
    const flush = () => { if (acc) { out.push(buildMergedRow(acc)); acc = null } }
    for (const e of entries) {
      const canPair = acc && acc.periods.length === 1 && e.periods.length === 1
        && e.periods[0] === acc.periods[0] + 1
      if (canPair) {
        acc = { ...acc, periods: [...acc.periods, ...e.periods], members: [...acc.members, ...e.members] }
      } else {
        flush()
        acc = e
      }
    }
    flush()
  }
  return out
}
const locPendingRows = computed(() => mergeLocRows(rows.value.filter((r) => r.status === 'pending' || r.status === 'skipped')))
const locCommittedRows = computed(() => mergeLocRows(rows.value.filter((r) => r.status === 'committed')))
const locFailedRows = computed(() => mergeLocRows(rows.value.filter((r) => r.status === 'failed')))

/** 三状态页签各自的行：待确认页签同时容纳「已排除」行（仍可查看/删除），其余按状态精确分 */
const tabRows = computed(() => {
  if (isLocation.value) {
    if (statusTab.value === 'committed') return locCommittedRows.value
    if (statusTab.value === 'failed') return locFailedRows.value
    return locPendingRows.value
  }
  if (statusTab.value === 'committed') return rows.value.filter((r) => r.status === 'committed')
  if (statusTab.value === 'failed') return rows.value.filter((r) => r.status === 'failed')
  return rows.value.filter((r) => r.status === 'pending' || r.status === 'skipped')
})
const pendingTabCount = computed(() => (isLocation.value ? locPendingRows.value.length
  : rows.value.filter((r) => r.status === 'pending' || r.status === 'skipped').length))
const committedTabCount = computed(() => (isLocation.value ? locCommittedRows.value.length
  : rows.value.filter((r) => r.status === 'committed').length))
const failedTabCount = computed(() => (isLocation.value ? locFailedRows.value.length
  : rows.value.filter((r) => r.status === 'failed').length))
/** 地点批次合并后的总条数（源行数仍见批次卡片 / 表头「源 N 行」） */
const locRecordCount = computed(() => pendingTabCount.value + committedTabCount.value + failedTabCount.value)

/** 勾选的合并行展开回底层暂存行 id，保证入库/排除/删除作用于全部源行 */
function selectedMemberIds() {
  const ids = []
  for (const r of selectedRows.value) {
    if (r._memberIds) ids.push(...r._memberIds)
    else ids.push(r.id)
  }
  return ids
}

function onTabChange() {
  // 切换页签后表格数据变化，清掉勾选避免「确认入库」误带上一签的行
  selectedRows.value = []
  rowsTable.value?.clearSelection?.()
}

/** 当前批次是「上课地点导入」还是「教学任务导入」：明细列与提示口径都不同 */
const isLocation = computed(() => current.value?.entity === 'location_import')

/**
 * 可删除：已作废的批次，以及整批一行都没入库的批次（全部校验失败 / 全部排除）。
 * 已入库的批次是正式数据的来源留档，不提供删除，也不显示勾选框。
 */
const deletable = computed(() => {
  const b = current.value
  if (!b) return false
  return b.status === 'discarded' || (b.status === 'committed' && !b.committed_rows)
})

const autoHint = computed(() => {
  if (!current.value || current.value.status !== 'pending') return ''
  if (isLocation.value) {
    const venues = new Set()
    for (const r of rows.value) {
      if (r.status !== 'pending') continue
      for (const v of r.labels.auto_venues || []) venues.add(v)
    }
    return venues.size
      ? `确认后将自动补充教室场地 ${venues.size} 处（按「校区/教学楼/教室号」逐级新建，可在「教室场地」页维护）`
      : ''
  }
  const courses = new Set()
  const teachers = new Set()
  for (const r of rows.value) {
    if (r.status !== 'pending') continue
    for (const c of r.labels.auto_courses || []) courses.add(c.code)
    for (const t of r.labels.auto_teachers || []) teachers.add(t.teacher_no)
  }
  const parts = []
  if (courses.size) parts.push(`课程 ${courses.size} 门`)
  if (teachers.size) parts.push(`教师 ${teachers.size} 位（确认后自动开通账号，用户名 / 初始密码 = 工号）`)
  return parts.length ? `确认后将自动创建 ${parts.join('、')}，请及时补全学时、学分与正式工号` : ''
})

function batchStatusText(b) {
  if (!b) return ''
  // 整批一行都没入库（全部校验失败 / 全部排除）时，写「已入库」会误导
  if (b.status === 'committed' && !b.committed_rows) return '未入库'
  return { pending: '待确认', committed: '已入库', discarded: '已作废' }[b.status] || b.status
}
function batchTagType(b) {
  if (!b) return 'info'
  if (b.status === 'committed' && !b.committed_rows) return 'info'
  return { pending: 'warning', committed: 'success', discarded: 'info' }[b.status] || 'info'
}
function rowStatusText(s) {
  if (isLocation.value && s === 'failed') return '未入库'
  return { pending: '待确认', committed: '已入库', skipped: '已排除', failed: '校验失败' }[s] || s
}
function rowTagType(s) {
  return { pending: 'warning', committed: 'success', skipped: 'info', failed: 'danger' }[s] || 'info'
}
function rowSelectable(row) {
  // 可删除批次的行都不再入库，整批可勾选删除
  if (deletable.value) return true
  return row.status === 'pending'
}
function rowClassName({ row }) {
  if (row.status === 'failed' || row.error) return 'row-failed'
  if (row.status === 'skipped') return 'row-skipped'
  return ''
}

/** 命中班级数：hit_classes 后端已去重并以「、」拼接，拆出即不同班级数（兼容历史批次，无需重导）。 */
function hitClassCount(row) {
  const s = row?.labels?.hit_classes || ''
  return s ? s.split('、').filter(Boolean).length : 0
}
/** 「更新排课」悬停解释：条数=地点将写入的系统排课记录数；多班=合班，单班多条=按周次/节次拆分 */
function hitsTip(row) {
  const n = hitClassCount(row)
  const hits = row?.labels?.hits || 0
  const cls = row?.labels?.hit_classes || row?.labels?.ref_class || '该班级'
  if (n > 1) {
    return `合班：${n} 个班级（${cls}）在同一时段一起上课，地点写入每个班，共 ${hits} 条排课记录`
  }
  return `同一班级（${cls}）：系统把这门课在该时段按周次/节次拆成 ${hits} 条排课记录，地点一并写入，并不是多个班级`
}

function onSelectionChange(sel) {
  selectedRows.value = sel
}

async function loadBatches() {
  loadingBatches.value = true
  try {
    const res = await api.importBatches(
      statusFilter.value, isLocPage.value ? 'location_import' : 'teaching_task'
    )
    batches.value = res.items || []
    // 默认选中筛选结果里的第一个批次
    const list = filteredBatches.value
    if (list.length) {
      await openBatch(list[0])
    } else {
      current.value = null
      rows.value = []
    }
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loadingBatches.value = false
  }
}

async function openBatch(b) {
  current.value = b
  loadingRows.value = true
  selectedRows.value = []
  try {
    const res = await api.importBatch(b.id)
    current.value = res.batch
    rows.value = res.rows || []
    // 默认落在有内容的页签：优先待确认，其次已确认，最后无法匹配
    statusTab.value = pendingTabCount.value ? 'pending'
      : (committedTabCount.value ? 'committed' : 'failed')
    selectedRows.value = []
  } catch (e) {
    ElMessage.error(e.message)
    rows.value = []
  } finally {
    loadingRows.value = false
  }
}

async function commit(rowIds, tip) {
  if (!current.value) return
  acting.value = true
  try {
    const res = await api.commitBatch(current.value.id, rowIds)
    ElMessage.success(res.message || tip)
    await afterMutation(res.batch)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    acting.value = false
  }
}

async function confirmSelected() {
  await commit(selectedMemberIds(), '已确认入库')
}
async function confirmWhole() {
  await ElMessageBox.confirm(
    `确认整批入库？将写入 ${pendingCount.value} 行待确认的${isLocation.value ? '上课地点（只更新排课记录的地点字段）' : '教学任务'}。`,
    '整批确认', { type: 'warning' }
  ).then(() => commit([], '整批已入库')).catch(() => null)
}

async function skipSelected() {
  if (!current.value) return
  acting.value = true
  try {
    const res = await api.skipBatchRows(current.value.id, selectedMemberIds())
    ElMessage.success(res.message || '已排除所选行')
    await afterMutation(res.batch)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    acting.value = false
  }
}

async function discardBatch() {
  if (!current.value) return
  try {
    await ElMessageBox.confirm('作废后本批次所有待确认行都不会入库，确定吗？', '作废批次', { type: 'warning' })
  } catch {
    return
  }
  acting.value = true
  try {
    const res = await api.discardBatch(current.value.id)
    ElMessage.success(res.message || '批次已作废')
    await afterMutation(res.batch)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    acting.value = false
  }
}

/** 已作废批次：删除勾选的中间数据行（正式表不受影响） */
async function deleteSelected() {
  if (!current.value || !selectedRows.value.length) return
  const ids = selectedMemberIds()
  const n = ids.length
  try {
    await ElMessageBox.confirm(
      `将从中间表删除选中的 ${n} 行，已入库的教学任务不受影响，确定吗？`,
      '删除所选行', { type: 'warning', confirmButtonText: '删除' }
    )
  } catch {
    return
  }
  acting.value = true
  try {
    const res = await api.deleteBatchRows(current.value.id, ids)
    ElMessage.success(res.message || '已删除所选行')
    await afterMutation(res.batch)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    acting.value = false
  }
}

/** 已作废批次：整批删除，含其全部暂存行 */
async function deleteBatch() {
  if (!current.value) return
  const b = current.value
  try {
    await ElMessageBox.confirm(
      `将删除批次「${b.file_name || '未命名文件'}」及其 ${b.total_rows} 行中间数据，`
      + '已入库的教学任务不受影响，确定吗？',
      '删除批次', { type: 'warning', confirmButtonText: '删除' }
    )
  } catch {
    return
  }
  acting.value = true
  try {
    const res = await api.deleteBatch(b.id)
    ElMessage.success(res.message || '批次已删除')
    const idx = batches.value.findIndex((x) => x.id === b.id)
    if (idx >= 0) batches.value.splice(idx, 1)
    current.value = null
    rows.value = []
    selectedRows.value = []
    if (batches.value.length) await openBatch(batches.value[0])
    window.dispatchEvent(new Event('import-badge-refresh'))
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    acting.value = false
  }
}

async function afterMutation(batch) {
  if (batch) current.value = batch
  // 刷新行与批次列表
  try {
    const res = await api.importBatch(current.value.id)
    current.value = res.batch
    rows.value = res.rows || []
  } catch {
    rows.value = []
  }
  selectedRows.value = []
  // 批次若不再待确认，从当前筛选列表移除
  const stillMatches = !statusFilter.value || batchStatusApiMatch(current.value.status)
  if (!stillMatches) {
    const idx = batches.value.findIndex((b) => b.id === current.value.id)
    if (idx >= 0) batches.value.splice(idx, 1)
    current.value = null
    rows.value = []
    // 上下结构下没有选中批次会整块空白；列表变化后由 watch 接着选中筛选结果里的第一个批次
  } else {
    const idx = batches.value.findIndex((b) => b.id === current.value.id)
    if (idx >= 0) batches.value[idx] = current.value
  }
  window.dispatchEvent(new Event('import-badge-refresh'))
}

function batchStatusApiMatch(status) {
  return statusFilter.value === status
}

onMounted(loadBatches)
</script>
