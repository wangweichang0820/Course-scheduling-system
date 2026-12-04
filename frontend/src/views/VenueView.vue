<template>
  <div class="venue-page">
    <!-- 页头：标题 + 全局规模统计 -->
    <header class="page-head">
      <div>
        <h2 class="page-title">教室场地</h2>
        <p class="page-subtitle">校区 → 楼栋 → 教室 三级档案，课表与冲突提示共用这套地点数据</p>
      </div>
      <div class="head-stats">
        <div class="stat"><b>{{ campuses.length }}</b><span>校区</span></div>
        <div class="stat"><b>{{ buildings.length }}</b><span>楼栋</span></div>
        <div class="stat"><b>{{ venues.length }}</b><span>教室</span></div>
      </div>
    </header>

    <!-- 上排双面板：左校区（按顺序号）、右当前校区的楼栋 -->
    <div class="venue-top">
      <section class="panel pick-panel">
        <div class="panel-head">
          <span class="section-title">校区</span>
          <span class="head-hint">按顺序号排序</span>
          <div class="grow" />
          <el-button v-if="isAdmin" size="small" type="primary" plain :icon="'Plus'"
            @click="openCreate('campus')">校区</el-button>
        </div>
        <div v-loading="loading" class="row-list">
          <div v-for="c in campuses" :key="c.id" class="pick-row"
            :class="{ active: c.id === campusId }" @click="selectCampus(c.id)">
            <span class="order-chip mono" title="顺序号">{{ orderText(c) }}</span>
            <span class="pick-label">
              {{ c.name }}
              <em v-if="c.short_name" class="sub">{{ c.short_name }}</em>
            </span>
            <span class="count-pill">{{ buildingCount(c.id) }} 栋</span>
            <span v-if="isAdmin" class="row-actions">
              <el-button link size="small" :icon="'EditPen'" title="编辑"
                @click.stop="openEdit('campus', c)" />
              <el-button link size="small" type="danger" :icon="'Delete'" title="删除"
                @click.stop="removeEntity('campus', c)" />
            </span>
          </div>
          <div v-if="!campuses.length && !loading" class="list-empty">
            还没有校区，点右上「+ 校区」开始维护
          </div>
        </div>
      </section>

      <section class="panel pick-panel">
        <div class="panel-head">
          <span class="section-title">楼栋</span>
          <span class="head-hint">{{ selectedCampus ? selectedCampus.name : '未选择校区' }}</span>
          <div class="grow" />
          <el-button v-if="isAdmin" size="small" :icon="'Upload'" title="导入楼栋 Excel"
            :disabled="!campusId" @click="openImport('building')" />
          <el-button size="small" :icon="'Download'" title="导出当前校区楼栋"
            :loading="exporting === 'building'" :disabled="!campusId"
            @click="exportExcel('building')" />
          <el-button v-if="isAdmin" size="small" type="primary" plain :icon="'Plus'"
            :disabled="!campusId" @click="openCreate('building')">楼栋</el-button>
        </div>
        <div v-loading="loading" class="row-list">
          <div v-for="b in campusBuildings" :key="b.id" class="pick-row"
            :class="{ active: b.id === buildingId }" @click="selectBuilding(b.id)">
            <span class="mini-plate mono">{{ b.short_name || (b.name || '').slice(0, 2) }}</span>
            <span class="pick-label">{{ b.name }}</span>
            <span class="count-pill">{{ venueCount(b.id) }} 间</span>
            <span v-if="isAdmin" class="row-actions">
              <el-button link size="small" :icon="'EditPen'" title="编辑"
                @click.stop="openEdit('building', b)" />
              <el-button link size="small" type="danger" :icon="'Delete'" title="删除"
                @click.stop="removeEntity('building', b)" />
            </span>
          </div>
          <div v-if="!campusBuildings.length && !loading" class="list-empty">
            {{ campusId ? '该校区还没有楼栋' : '先选择左侧校区' }}
            <el-button v-if="isAdmin && campusId" size="small" type="primary" plain :icon="'Plus'"
              @click="openCreate('building')">新增楼栋</el-button>
          </div>
        </div>
      </section>
    </div>

    <!-- 下方：选中楼栋的教室门牌网格，撑满剩余高度 -->
    <section class="panel room-panel">
      <div class="detail-head">
        <span class="plate mono">{{ roomPlate }}</span>
        <div class="detail-heading">
          <span class="eyebrow">{{ selectedCampus ? selectedCampus.name : '教室场地' }} / 教室</span>
          <span class="detail-name">
            {{ selectedBuilding ? selectedBuilding.name : '未选择楼栋' }}
            <em v-if="selectedBuilding" class="count-pill">{{ roomTotal }} 间</em>
          </span>
        </div>
        <div class="grow" />
        <el-input v-model="keyword" class="ctrl" placeholder="搜索房间号" clearable
          :prefix-icon="'Search'" :disabled="!buildingId"
          @keyup.enter="page = 1" @clear="page = 1" />
        <el-button v-if="isAdmin" type="primary" :icon="'Plus'" :disabled="!buildingId"
          @click="openCreate('venue')">新增教室</el-button>
        <el-button v-if="isAdmin" :icon="'Upload'" :disabled="!buildingId"
          @click="openImport('venue')">导入 Excel</el-button>
        <el-button :icon="'Download'" :loading="exporting === 'venue'" :disabled="!buildingId"
          @click="exportExcel('venue')">导出 Excel</el-button>
      </div>

      <div v-if="!buildingId" class="detail-empty">
        <el-empty description="选择上方校区与楼栋后，这里展示教室门牌" :image-size="90" />
      </div>
      <template v-else>
        <div v-if="pagedRooms.length" v-loading="loading" class="room-grid">
          <div v-for="row in pagedRooms" :key="row.id" class="room-plate">
            <div class="room-main">
              <span class="room-no mono" :title="roomTitle(row)">{{ row.room_no }}</span>
              <span v-if="row.room_type || row.capacity" class="room-meta">
                {{ [row.room_type, row.capacity ? `${row.capacity}座` : ''].filter(Boolean).join(' · ') }}
              </span>
            </div>
            <span v-if="isAdmin" class="room-actions">
              <el-button link :icon="'EditPen'" title="编辑" @click="openEdit('venue', row)" />
              <el-button link type="danger" :icon="'Delete'" title="删除"
                @click="removeEntity('venue', row)" />
            </span>
          </div>
        </div>
        <el-empty v-else :image-size="80"
          :description="keyword ? '没有匹配的房间号，换个关键词试试' : '该楼栋还没有教室'">
          <el-button v-if="isAdmin && !keyword" type="primary" :icon="'Plus'"
            @click="openCreate('venue')">新增教室</el-button>
        </el-empty>
        <div class="table-pagination" v-if="roomTotal > pageSize">
          <el-pagination v-model:current-page="page" v-model:page-size="pageSize" :total="roomTotal"
            :page-sizes="[20, 50, 100]" layout="total, sizes, prev, pager, next" />
        </div>
      </template>
    </section>

    <ModuleFormDialog v-model="dialogVisible" :entity="dialogEntity" :path="dialogPath"
      :title="dialogTitle" :fields="dialogFields" :editing="dialogEditing" :row="dialogRow"
      :presets="dialogPresets" @saved="onSaved" />

    <ImportExcelDialog v-model="importVisible" :path="importPath" :title="importLabel"
      :hint="importHint" @done="reloadAll()" />
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import ModuleFormDialog from '@/components/ModuleFormDialog.vue'
import ImportExcelDialog from '@/components/ImportExcelDialog.vue'
import { useAuthStore } from '@/stores/auth'
import { api, ENTITY_PATH, ENTITY_LABEL } from '@/api'

const auth = useAuthStore()
const isAdmin = computed(() => auth.isAdmin)

const loading = ref(false)
const campuses = ref([])
const buildings = ref([])
const venues = ref([])

/** 三区联动：选中校区 → 楼栋列表；选中楼栋 → 教室网格 */
const campusId = ref(null)
const buildingId = ref(null)
const keyword = ref('')
const page = ref(1)
const pageSize = ref(50)

/** 后端 schema：三类实体的字段定义按需缓存 */
const schemas = reactive({})

const selectedCampus = computed(() => campuses.value.find((c) => c.id === campusId.value) || null)
const selectedBuilding = computed(() => buildings.value.find((b) => b.id === buildingId.value) || null)
const campusBuildings = computed(() => buildings.value.filter((b) => b.campus_id === campusId.value))

/** 顺序号补零展示（01 / 02 …），编辑入口在行内「编辑」弹窗 */
function orderText(c) { return String(c.sort_order ?? 0).padStart(2, '0') }

/** 教室门牌悬浮提示：房间号 · 类型 · 座位数 */
function roomTitle(v) {
  const parts = [v.room_no]
  if (v.room_type) parts.push(v.room_type)
  if (v.capacity) parts.push(`${v.capacity} 座`)
  return parts.join(' · ')
}

const buildingCountMap = computed(() => {
  const m = {}
  for (const b of buildings.value) m[b.campus_id] = (m[b.campus_id] || 0) + 1
  return m
})
function buildingCount(id) { return buildingCountMap.value[id] || 0 }

const venueCountMap = computed(() => {
  const m = {}
  for (const v of venues.value) m[v.building_id] = (m[v.building_id] || 0) + 1
  return m
})
function venueCount(id) { return venueCountMap.value[id] || 0 }

function selectCampus(id) {
  if (campusId.value === id) return
  campusId.value = id
  // 切换校区时自动落到该校区第一栋楼，下方教室区不空着
  const first = buildings.value.filter((b) => b.campus_id === id)[0]
  buildingId.value = first ? first.id : null
}
function selectBuilding(id) { buildingId.value = id }
watch([campusId, buildingId], () => { page.value = 1; keyword.value = '' })

/** 教室区头部门牌：楼栋简称优先，无简称取名称前两个字 */
const roomPlate = computed(() => {
  const b = selectedBuilding.value
  return b?.short_name || (b?.name || '').slice(0, 2) || '—'
})

const roomRows = computed(() => {
  if (!buildingId.value) return []
  const kw = (keyword.value || '').trim().toLowerCase()
  return venues.value.filter((v) => {
    if (v.building_id !== buildingId.value) return false
    if (!kw) return true
    return String(v.room_no || '').toLowerCase().includes(kw)
  })
})
const roomTotal = computed(() => roomRows.value.length)
const pagedRooms = computed(() => {
  const start = (page.value - 1) * pageSize.value
  return roomRows.value.slice(start, start + pageSize.value)
})

// ---- 表单弹窗 ----
const dialogVisible = ref(false)
const dialogEntity = ref('venue')
const dialogEditing = ref(false)
const dialogRow = ref(null)

const dialogTitle = computed(() => ENTITY_LABEL[dialogEntity.value] || '')
const dialogPath = computed(() => ENTITY_PATH[dialogEntity.value])
const dialogFields = computed(() => (schemas[dialogEntity.value] || []).filter((f) => !f.form_hidden))

/** 新增时按当前选中节点锁定归属：校区补下一个顺序号、楼栋锁校区、教室锁楼栋 */
const dialogPresets = computed(() => {
  if (dialogEditing.value) return {}
  if (dialogEntity.value === 'campus') {
    const next = campuses.value.reduce((m, c) => Math.max(m, Number(c.sort_order) || 0), 0) + 1
    return { sort_order: next }
  }
  if (dialogEntity.value === 'building') return campusId.value ? { campus_id: campusId.value } : {}
  if (dialogEntity.value === 'venue') return buildingId.value ? { building_id: buildingId.value } : {}
  return {}
})

function openCreate(entity) {
  dialogEntity.value = entity
  dialogEditing.value = false
  dialogRow.value = null
  dialogVisible.value = true
}

function openEdit(entity, row) {
  dialogEntity.value = entity
  dialogEditing.value = true
  dialogRow.value = row
  dialogVisible.value = true
}

function onSaved() {
  reloadAll()
}

// ---- 删除 ----
/** ElMessageBox 取消时是 reject，统一吞掉避免控制台报未处理异常 */
async function confirmDelete(message) {
  try {
    await ElMessageBox.confirm(message, '提示', { type: 'warning' })
    return true
  } catch {
    return false
  }
}

async function removeEntity(entity, row) {
  const label = entity === 'venue' ? row.room_no : (row.name || row.short_name || '')
  let extra = ''
  if (entity === 'campus') {
    const bIds = new Set(buildings.value.filter((b) => b.campus_id === row.id).map((b) => b.id))
    extra = `其下 ${bIds.size} 栋楼、${venues.value.filter((v) => bIds.has(v.building_id)).length} 间教室会一并删除，`
  } else if (entity === 'building') {
    extra = `其下 ${venueCount(row.id)} 间教室会一并删除，`
  }
  if (!(await confirmDelete(`确定删除「${label}」吗？${extra}且不可恢复`))) return
  try {
    await api.remove(ENTITY_PATH[entity], row.id)
  } catch (e) {
    ElMessage.error(e.message)
    return
  }
  if (entity === 'campus' && campusId.value === row.id) {
    campusId.value = null
    buildingId.value = null
  }
  if (entity === 'building' && buildingId.value === row.id) buildingId.value = null
  ElMessage.success('已删除')
  reloadAll()
}

// ---- 导入 / 导出 ----
const importVisible = ref(false)
const importEntity = ref('venue')
const importPath = computed(() => ENTITY_PATH[importEntity.value])
const importLabel = computed(() => ENTITY_LABEL[importEntity.value] || '')
const importHint = computed(() =>
  importEntity.value === 'building'
    ? '表头需含：楼栋名称（必填）、所属校区（必填，需与已有校区名称一致）、简称'
    : '表头需含：所属楼栋（必填，需与已有楼栋名称一致）、房间号（必填）')
function openImport(entity) {
  importEntity.value = entity
  importVisible.value = true
}

const exporting = ref('')
async function exportExcel(entity) {
  exporting.value = entity
  try {
    const filters = entity === 'building'
      ? { campus_id: campusId.value }
      : { building_id: [buildingId.value] }
    const { blob, filename } = await api.exportEntity(ENTITY_PATH[entity], {
      keyword: entity === 'venue' ? keyword.value : '',
      filters: JSON.stringify(filters)
    })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    ElMessage.success('导出完成')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    exporting.value = ''
  }
}

// ---- 加载 ----
async function ensureSchema(entity) {
  if (schemas[entity]) return
  const res = await api.schema(entity)
  schemas[entity] = res.fields
}

async function reloadAll() {
  loading.value = true
  try {
    const [cs, bs, vs] = await Promise.all([
      api.list('campuses', { page: 1, page_size: 500 }),
      api.list('buildings', { page: 1, page_size: 500 }),
      api.list('venues', { page: 1, page_size: 500 })
    ])
    campuses.value = cs.items
    buildings.value = bs.items
    venues.value = vs.items
    await Promise.all([ensureSchema('campus'), ensureSchema('building'), ensureSchema('venue')])
    if (vs.total > 500) ElMessage.warning(`教室共 ${vs.total} 间，超出本页加载上限，统计与导出仍按服务端条件为准`)
    // 选中修复：删除后保证选中项仍存在；首次进入选第一个校区及其第一栋楼
    if (!campuses.value.some((c) => c.id === campusId.value)) {
      campusId.value = campuses.value[0]?.id ?? null
      buildingId.value = null
    }
    if (!buildings.value.some((b) => b.id === buildingId.value && b.campus_id === campusId.value)) {
      buildingId.value = campusBuildings.value[0]?.id ?? null
    }
  } finally {
    loading.value = false
  }
}

onMounted(reloadAll)
</script>

<style scoped>
.venue-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
  /* 顶栏 60 + 主区上下 padding 36：让教室面板撑满首屏，不留空旷底边 */
  min-height: calc(100vh - 96px);
}

/* ---------- 页头 ---------- */
.page-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.head-stats {
  display: flex;
  align-items: center;
}

.head-stats .stat {
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.head-stats .stat + .stat {
  margin-left: 18px;
  padding-left: 18px;
  border-left: 1px solid var(--border);
}

.head-stats b {
  font-size: 22px;
  font-weight: 700;
  line-height: 1;
  color: var(--brand);
  font-variant-numeric: tabular-nums;
}

.head-stats span {
  font-size: 12px;
  color: var(--text-soft);
}

/* ---------- 上排：左校区 / 右楼栋 ---------- */
.venue-top {
  display: grid;
  grid-template-columns: 400px 1fr;
  gap: 14px;
}

.pick-panel {
  display: flex;
  flex-direction: column;
  min-height: 280px;
  max-height: 380px;
}

.panel-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}

.panel-head .section-title {
  flex: none;
  white-space: nowrap;
}

.head-hint {
  font-size: 12px;
  color: var(--text-soft);
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.row-list {
  flex: 1;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-right: 2px;
}

/* 列表滚动条沿用品牌浅色，不用浏览器默认灰 */
.row-list::-webkit-scrollbar {
  width: 8px;
}

.row-list::-webkit-scrollbar-track {
  background: transparent;
}

.row-list::-webkit-scrollbar-thumb {
  background: var(--brand-soft);
  border-radius: 4px;
}

.row-list::-webkit-scrollbar-thumb:hover {
  background: var(--brand-light);
}

.pick-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 10px;
  border-radius: 8px;
  cursor: pointer;
  transition: background-color 0.15s, box-shadow 0.15s;
}

.pick-row:hover {
  background: var(--brand-softer);
}

.pick-row.active {
  background: var(--brand-soft);
  box-shadow: inset 3px 0 0 var(--brand);
}

.pick-row.active .pick-label {
  color: var(--brand-800);
  font-weight: 600;
}

/* 校区顺序号牌 */
.order-chip {
  flex: none;
  min-width: 28px;
  text-align: center;
  font-size: 12px;
  font-weight: 600;
  color: var(--brand-800);
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 2px 6px;
  font-variant-numeric: tabular-nums;
}

.pick-row.active .order-chip {
  border-color: var(--brand-light);
}

/* 楼栋简称小门牌 */
.mini-plate {
  flex: none;
  height: 26px;
  padding: 0 8px;
  display: inline-flex;
  align-items: center;
  border-radius: 6px;
  background: linear-gradient(135deg, var(--brand-600), var(--brand-500));
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.5px;
  white-space: nowrap;
}

.pick-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13.5px;
}

.pick-label .sub {
  font-style: normal;
  margin-left: 6px;
  font-size: 12px;
  color: var(--text-soft);
}

.count-pill {
  flex: none;
  font-style: normal;
  font-size: 12px;
  font-weight: 500;
  color: var(--brand-800);
  background: var(--brand-soft);
  border-radius: 999px;
  padding: 2px 10px;
  font-variant-numeric: tabular-nums;
}

/* 占位隐藏而非 display:none：hover 出现时行不跳动 */
.row-actions {
  display: inline-flex;
  flex: none;
  visibility: hidden;
}

.pick-row:hover .row-actions,
.pick-row:focus-within .row-actions {
  visibility: visible;
}

.list-empty {
  padding: 18px 6px;
  font-size: 12px;
  color: var(--text-soft);
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

/* ---------- 下方：教室门牌 ---------- */
.room-panel {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 320px;
}

.detail-head {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  padding-bottom: 14px;
  margin-bottom: 14px;
  border-bottom: 1px solid var(--border);
}

/* 门牌：宽度随字数自适应，简称再长也不折行 */
.plate {
  min-width: 46px;
  height: 46px;
  padding: 0 12px;
  flex: none;
  border-radius: 10px;
  background: linear-gradient(135deg, var(--brand-600), var(--brand-500));
  color: #fff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 15px;
  font-weight: 700;
  letter-spacing: 0.5px;
  white-space: nowrap;
  box-shadow: 0 4px 10px rgba(0, 54, 144, 0.25);
}

.detail-heading {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.eyebrow {
  font-size: 12px;
  color: var(--text-soft);
}

.detail-name {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 17px;
  font-weight: 600;
}

/* 教室门牌网格：加大卡片与间距，不堆挤 */
.room-grid {
  flex: 1;
  align-content: start;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
  gap: 14px;
}

.room-plate {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  min-height: 64px;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: #fff;
  padding: 14px 16px 14px 18px;
  box-shadow: inset 3px 0 0 var(--brand-soft);
  transition: border-color 0.15s, box-shadow 0.15s, transform 0.15s;
}

.room-plate:hover {
  border-color: var(--brand-light);
  box-shadow: inset 3px 0 0 var(--brand), var(--shadow);
  transform: translateY(-2px);
}

.room-no {
  font-size: 16px;
  font-weight: 700;
  color: var(--brand-900);
  letter-spacing: 0.3px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 房间号 + 类型/座位数 纵向排列 */
.room-main {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.room-meta {
  font-size: 12px;
  color: var(--text-soft);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.room-actions {
  display: inline-flex;
  flex: none;
  visibility: hidden;
}

.room-plate:hover .room-actions,
.room-plate:focus-within .room-actions {
  visibility: visible;
}

.room-actions .el-button {
  color: var(--text-soft);
}

.room-actions .el-button:hover {
  color: var(--brand);
}

.room-actions .el-button--danger:hover {
  color: var(--el-color-danger);
}

.detail-empty {
  padding: 30px 0;
}

/* ---------- 响应式 / 动效偏好 ---------- */
@media (max-width: 960px) {
  .venue-top {
    grid-template-columns: 1fr;
  }

  .pick-panel {
    max-height: 300px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .room-plate,
  .pick-row {
    transition: none;
  }

  .room-plate:hover {
    transform: none;
  }
}
</style>