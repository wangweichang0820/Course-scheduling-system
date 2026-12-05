<template>
  <div class="teacher-detail" v-loading="loading">
    <!-- Back button + semester filter -->
    <div class="detail-header-bar">
      <el-button text :icon="ArrowLeft" @click="$router.push('/workload/summary')">返回工作量汇总</el-button>
      <el-select v-model="semester" placeholder="全部学期" clearable size="default" style="width: 220px" @change="load">
        <el-option v-for="s in semesters" :key="s" :label="s" :value="s" />
      </el-select>
    </div>

    <template v-if="teacher">
      <!-- Profile row -->
      <div class="profile-row">
        <div class="profile-left">
          <div class="big-avatar">{{ (teacher.name || '?').charAt(0) }}</div>
          <div class="profile-info">
            <div class="profile-name">
              {{ teacher.name }}
              <el-tag size="small" effect="plain" style="margin-left: 6px">{{ teacher.title || '未填职称' }}</el-tag>
            </div>
            <div class="profile-meta">
              <span>工号 {{ teacher.teacher_no }}</span>
              <span v-if="teacher.email">· {{ teacher.email }}</span>
              <span v-if="teacher.office">· {{ teacher.office }}</span>
            </div>
          </div>
        </div>
        <div class="stat-cards">
          <div class="stat-card">
            <div class="stat-label">承担课程</div>
            <div class="stat-value">{{ summary?.course_count || 0 }}<span class="stat-unit">门</span></div>
          </div>
          <div class="stat-card">
            <div class="stat-label">指导学生</div>
            <div class="stat-value">{{ summary?.mentor_students || 0 }}<span class="stat-unit">人</span></div>
          </div>
          <div class="stat-card stat-primary">
            <div class="stat-label">核算学时</div>
            <div class="stat-value">{{ (summary?.adjusted_total ?? 0).toFixed(2) }}<span class="stat-unit">学时</span></div>
          </div>
        </div>
      </div>

      <!-- Workload summary table -->
      <div class="section">
        <h3 class="section-title">工作量汇总</h3>
        <div class="section-hint">全日制与非全日制分别统计学时，保留两位小数。</div>
        <el-table :data="summary ? [summary] : []" border stripe size="default">
          <el-table-column label="工号" prop="teacher_no" min-width="100" />
          <el-table-column label="姓名" prop="name" min-width="100" />
          <el-table-column label="全日制学时" min-width="110" align="right">
            <template #default="{ row }">{{ row.full_time_hours?.toFixed(1) || '0.0' }}</template>
          </el-table-column>
          <el-table-column label="非全日制学时" min-width="110" align="right">
            <template #default="{ row }">{{ row.part_time_hours?.toFixed(1) || '0.0' }}</template>
          </el-table-column>
          <el-table-column label="学时汇总" min-width="100" align="right">
            <template #default="{ row }"><b>{{ row.total_hours?.toFixed(1) || '0.0' }}</b></template>
          </el-table-column>
          <el-table-column label="1学期学生数" min-width="120" align="center">
            <template #default>—</template>
          </el-table-column>
          <el-table-column label="2学期学生数" min-width="120" align="center">
            <template #default>—</template>
          </el-table-column>
          <el-table-column label="指导总人次" min-width="100" align="center">
            <template #default="{ row }">
              <el-tag type="success" effect="light">{{ row.mentor_students || 0 }}</el-tag>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <!-- Courses section -->
      <div class="section">
        <h3 class="section-title">课程信息</h3>
        <div class="section-hint">合计授课及共同承担课程，承担学时按系统规则计算。</div>
        <el-input v-model="courseKeyword" placeholder="搜索课程名/课序号" clearable size="small"
          style="width: 260px; margin-bottom: 12px" @input="courseFilter">
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>

        <div v-if="filteredCourses.length" class="table-wrap">
          <el-table :data="filteredCourses" border stripe size="default">
            <el-table-column label="课程名称" prop="course_name" min-width="170" />
            <el-table-column label="课程号" prop="course_code" min-width="110" />
            <el-table-column label="课序号" prop="section_no" min-width="80" align="center" />
            <el-table-column label="选课人数" prop="student_count" min-width="90" align="center" />
            <el-table-column label="总学时" min-width="80" align="right">
              <template #default="{ row }">{{ row.total_hours?.toFixed(0) }}</template>
            </el-table-column>
            <el-table-column label="学习方式" min-width="110" align="center">
              <template #default="{ row }">
                <el-tag size="small" :type="row.class_form === '全日制' ? '' : 'warning'" effect="light">{{ row.class_form }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="本人学时数" min-width="110" align="right">
              <template #default="{ row }">{{ row.teacher_hours?.toFixed(1) }}</template>
            </el-table-column>
            <el-table-column label="核算学时 (承担学时×选课人数/70)" min-width="200" align="right">
              <template #default="{ row }">
                <b class="hours-strong">{{ row.adjusted_hours?.toFixed(2) }}</b>
              </template>
            </el-table-column>
          </el-table>
        </div>
        <el-empty v-else description="本年度暂无本人课程" />
      </div>

      <!-- Students section -->
      <div class="section">
        <h3 class="section-title">指导学生</h3>
        <div class="section-hint">指导人次按学生学期数直接求和。</div>
        <el-input v-model="studentKeyword" placeholder="搜索学号/姓名/专业" clearable size="small"
          style="width: 260px; margin-bottom: 12px" @input="studentFilter">
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>

        <div v-if="filteredStudents.length" class="table-wrap">
          <el-table :data="filteredStudents" border stripe size="default">
            <el-table-column label="学号" prop="student_no" min-width="130" show-overflow-tooltip />
            <el-table-column label="姓名" prop="name" min-width="100" :show-overflow-tooltip="false" />
            <el-table-column label="专业名称" prop="major" min-width="160" :show-overflow-tooltip="false" />
            <el-table-column label="培养学院" prop="department" min-width="160" :show-overflow-tooltip="false" />
            <el-table-column label="学习方式" min-width="110" :show-overflow-tooltip="false">
              <template #default="{ row }">{{ row.study_mode }}</template>
            </el-table-column>
          </el-table>
        </div>
        <el-empty v-else description="暂无指导学生" />
      </div>
    </template>

    <div v-else-if="!loading" class="not-found">
      <el-empty description="教师不存在">
        <el-button type="primary" @click="$router.push('/workload/summary')">返回汇总</el-button>
      </el-empty>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowLeft, Search } from '@element-plus/icons-vue'
import http from '@/api/index.js'

const route = useRoute()

const loading = ref(false)
const teacher = ref(null)
const summary = ref(null)
const courses = ref([])
const students = ref([])
const semesters = ref([])
const semester = ref('')
const courseKeyword = ref('')
const studentKeyword = ref('')

const filteredCourses = computed(() => {
  const kw = courseKeyword.value.trim().toLowerCase()
  if (!kw) return courses.value
  return courses.value.filter(c =>
    (c.course_name || '').toLowerCase().includes(kw) ||
    (c.course_code || '').toLowerCase().includes(kw)
  )
})

const filteredStudents = computed(() => {
  const kw = studentKeyword.value.trim().toLowerCase()
  if (!kw) return students.value
  return students.value.filter(s =>
    (s.student_no || '').toLowerCase().includes(kw) ||
    (s.name || '').toLowerCase().includes(kw) ||
    (s.major || '').toLowerCase().includes(kw)
  )
})

async function loadSemesters() {
  try {
    const r = await http.get('/workload/semesters')
    semesters.value = r.data || r || []
  } catch {}
}

async function load() {
  loading.value = true
  try {
    const tid = route.params.id
    const params = {}
    if (semester.value) params.semester = semester.value
    const r = await http.get(`/workload/teacher/${tid}`, { params })
    const data = r.data ?? r
    teacher.value = data.teacher
    summary.value = data.summary
    courses.value = data.courses
    students.value = data.students
  } catch (e) {
    console.error('load teacher detail', e)
  } finally {
    loading.value = false
  }
}

function courseFilter() { /* computed handles it */ }
function studentFilter() { /* computed handles it */ }

onMounted(async () => {
  await loadSemesters()
  load()
})
</script>

<style scoped>
.teacher-detail { padding: 16px; max-width: 1400px; }

.detail-header-bar {
  display: flex; justify-content: space-between; align-items: center;
  margin-bottom: 16px;
}

.profile-row {
  display: flex; justify-content: space-between; align-items: center;
  padding: 20px 24px; background: #fff; border: 1px solid var(--el-border-color-lighter);
  border-radius: 10px; margin-bottom: 20px;
}
.profile-left { display: flex; align-items: center; gap: 16px; }
.big-avatar {
  width: 56px; height: 56px; border-radius: 50%;
  background: linear-gradient(135deg, var(--el-color-primary), var(--el-color-primary-dark-2));
  color: #fff; font-size: 24px; font-weight: 700;
  display: flex; align-items: center; justify-content: center;
}
.profile-name { font-size: 20px; font-weight: 700; color: var(--el-text-color-primary); }
.profile-meta { margin-top: 4px; font-size: 13px; color: var(--el-text-color-secondary); }

.stat-cards { display: flex; gap: 16px; }
.stat-card {
  min-width: 140px; padding: 14px 18px; border-radius: 10px;
  background: var(--el-fill-color-lighter); border: 1px solid var(--el-border-color-lighter);
  text-align: center;
}
.stat-primary {
  background: linear-gradient(135deg, var(--el-color-primary-light-9), #fff);
  border-color: var(--el-color-primary-light-5);
}
.stat-label { font-size: 12px; color: var(--el-text-color-secondary); margin-bottom: 4px; }
.stat-value { font-size: 24px; font-weight: 700; color: var(--el-text-color-primary); }
.stat-primary .stat-value { color: var(--el-color-primary); }
.stat-unit { font-size: 13px; font-weight: 400; margin-left: 2px; }

.section { background: #fff; border: 1px solid var(--el-border-color-lighter); border-radius: 10px; padding: 20px; margin-bottom: 16px; }
.section-title { font-size: 15px; font-weight: 600; margin: 0 0 4px 0; color: var(--el-text-color-primary); }
.section-hint { font-size: 12px; color: var(--el-text-color-placeholder); margin-bottom: 12px; }

.table-wrap { overflow-x: auto; }

.hours-strong { color: var(--el-color-primary); font-weight: 600; }

.not-found { padding: 80px 0; }
</style>
