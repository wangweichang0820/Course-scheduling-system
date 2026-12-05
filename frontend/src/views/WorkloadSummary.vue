<template>
  <div class="workload-summary">
    <!-- Top toolbar -->
    <div class="toolbar">
      <div class="toolbar-left">
        <el-select v-model="semester" placeholder="全部学期" clearable size="default" style="width: 220px" @change="load(1)">
          <el-option v-for="s in semesters" :key="s" :label="s" :value="s" />
        </el-select>
        <el-input v-model="keyword" placeholder="搜索教师姓名/工号/课程/学生" clearable size="default"
          style="width: 280px" @keyup.enter="load(1)" @clear="load(1)">
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
      </div>
      <div class="toolbar-right">
        <el-button type="primary" plain :icon="Download" @click="exportCsv">导出汇总</el-button>
      </div>
    </div>

    <!-- Main table -->
    <el-table :data="items" border stripe v-loading="loading" height="calc(100vh - 260px)">
      <el-table-column type="index" label="序号" width="60" align="center" />
      <el-table-column label="教师信息" min-width="140">
        <template #default="{ row }">
          <div class="teacher-cell" @click="$router.push(`/workload/teacher/${row.teacher_id}`)">
            <div class="teacher-avatar">{{ (row.name || '?').charAt(0) }}</div>
            <div class="teacher-info">
              <div class="teacher-name">{{ row.name }}</div>
              <div class="teacher-no">工号 {{ row.teacher_no }}</div>
            </div>
          </div>
        </template>
      </el-table-column>

      <el-table-column label="课程信息" min-width="320">
        <template #default="{ row }">
          <div v-if="row.courses && row.courses.length" class="course-tags">
            <el-tag v-for="(c, i) in row.courses" :key="i" :type="c.class_form === '全日制' ? '' : 'warning'"
              effect="light" size="small" class="course-tag">
              <span class="course-name">{{ c.course_name }}</span>
              <span class="course-section" v-if="c.section_no">#{{ c.section_no }}</span>
            </el-tag>
          </div>
          <div v-else class="empty-hint">—</div>
        </template>
      </el-table-column>

      <!-- 课时汇总 -->
      <el-table-column label="全日制学时" min-width="100" align="right">
        <template #default="{ row }">{{ row.full_time_hours?.toFixed(1) || '0.0' }}</template>
      </el-table-column>
      <el-table-column label="非全日制学时" min-width="110" align="right">
        <template #default="{ row }">{{ row.part_time_hours?.toFixed(1) || '0.0' }}</template>
      </el-table-column>
      <el-table-column label="学时汇总" min-width="100" align="right">
        <template #default="{ row }">
          <span class="hours-total">{{ row.total_hours?.toFixed(1) || '0.0' }}</span>
        </template>
      </el-table-column>

      <!-- 指导学生 -->
      <el-table-column label="指导学生" min-width="220">
        <template #default="{ row }">
          <div v-if="row.mentor_student_list && row.mentor_student_list.length" class="student-tags">
            <template v-for="(s, i) in row.mentor_student_list.slice(0, 4)" :key="i">
              <el-tooltip v-if="i === 3 && row.mentor_student_list.length > 4"
                :content="`${row.mentor_student_list.slice(3).map(s => s.name).join('、')}`"
                placement="top" :show-after="100">
                <el-tag effect="plain" size="small" class="student-name-tag">
                  共 {{ row.mentor_student_list.length }} 人
                </el-tag>
              </el-tooltip>
              <el-tag v-else :key="`s${i}`" effect="light" size="small" class="student-name-tag"
                :title="`${s.student_no} · ${s.major || ''}`">
                {{ s.name }}
              </el-tag>
            </template>
          </div>
          <span v-else class="empty-hint">0</span>
        </template>
      </el-table-column>
    </el-table>

    <!-- Pagination -->
    <div class="pagination">
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :page-sizes="[20, 50, 100]"
        :total="total"
        layout="total, sizes, prev, pager, next, jumper"
        background
        @size-change="() => load(1)"
        @current-change="load"
      />
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { Search, Download } from '@element-plus/icons-vue'
import http from '@/api/index.js'

const loading = ref(false)
const semester = ref('')
const keyword = ref('')
const semesters = ref([])
const page = ref(1)
const pageSize = ref(20)
const total = ref(0)
const items = ref([])

async function loadSemesters() {
  try {
    const r = await http.get('/workload/semesters')
    semesters.value = r.data || r || []
  } catch {}
}

async function load(p = page.value) {
  loading.value = true
  try {
    const params = { page: p, page_size: pageSize.value, keyword: keyword.value || undefined }
    if (semester.value) params.semester = semester.value
    const r = await http.get('/workload/summary', { params })
    const data = r.data ?? r
    items.value = data.items
    total.value = data.total
    page.value = p
  } catch (e) {
    console.error('load workload summary', e)
  } finally {
    loading.value = false
  }
}

async function exportCsv() {
  const rows = items.value
  const headers = ['工号', '姓名', '职称', '全日制学时', '非全日制学时', '学时汇总', '承担课程数', '指导学生']
  const lines = [headers.join(',')]
  // Export all pages — simple approach: fetch 500 rows
  try {
    const r = await http.get('/workload/summary', { params: { page: 1, page_size: 500, semester: semester.value } })
    const all = r.data?.items || r.items || []
    for (const it of all) {
      lines.push([
        it.teacher_no, it.name, it.title || '',
        it.full_time_hours?.toFixed(1) || '0',
        it.part_time_hours?.toFixed(1) || '0',
        it.total_hours?.toFixed(1) || '0',
        it.course_count || it.courses?.length || 0,
        it.mentor_students || 0,
      ].join(','))
    }
  } catch {
    return
  }
  const csv = '\uFEFF' + lines.join('\n')
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = `工作量汇总_${new Date().toISOString().slice(0,10)}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

onMounted(async () => {
  await loadSemesters()
  load()
})
</script>

<style scoped>
.workload-summary { padding: 16px; }

.toolbar {
  display: flex; justify-content: space-between; align-items: center;
  margin-bottom: 16px; gap: 12px;
}
.toolbar-left { display: flex; gap: 12px; align-items: center; }
.toolbar-right { display: flex; gap: 8px; }

.teacher-cell {
  display: flex; align-items: center; gap: 10px; cursor: pointer;
  padding: 4px 6px; border-radius: 6px; transition: background .15s;
}
.teacher-cell:hover { background: var(--el-color-primary-light-9); }

.teacher-avatar {
  width: 32px; height: 32px; border-radius: 50%;
  background: linear-gradient(135deg, var(--el-color-primary), var(--el-color-primary-dark-2));
  color: #fff; font-size: 14px; font-weight: 600;
  display: flex; align-items: center; justify-content: center; flex-shrink: 0;
}
.teacher-info { min-width: 0; }
.teacher-name { font-weight: 600; font-size: 14px; color: var(--el-text-color-primary); }
.teacher-no { font-size: 12px; color: var(--el-text-color-secondary); }

.course-tags { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; }
.course-tag { white-space: nowrap; }
.course-name { font-weight: 500; }
.course-section { color: var(--el-color-primary); font-weight: 600; margin-left: 3px; font-size: 11px; }

.student-tags { display: flex; flex-wrap: wrap; gap: 4px; }
.student-name-tag { font-size: 12px; max-width: 100%; white-space: nowrap; }

.empty-hint { color: var(--el-text-color-placeholder); }

.hours-total { font-weight: 600; color: var(--el-color-primary); }

.pagination { margin-top: 16px; display: flex; justify-content: flex-end; }
</style>
