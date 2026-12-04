<template>
  <el-dialog v-model="visible" title="自动排课" width="780px" :close-on-click-modal="false">
    <el-steps :active="step" align-center finish-status="success" style="margin-bottom: 16px">
      <el-step title="选择任务" />
      <el-step title="约束条件" />
      <el-step title="结果确认" />
    </el-steps>

    <!-- 第 1 步：勾选要自动排的任务 -->
    <div v-if="step === 0">
      <div class="step-hint">
        已自动勾选「未排满」的任务。手动排好的课程不会被移动，作为锚点参与冲突检测。
      </div>
      <el-table :data="tasks" border max-height="360" @selection-change="checked = $event">
        <el-table-column type="selection" width="42" :selectable="(row) => isSchedulable(row)" />
        <el-table-column label="课程" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">{{ row.task_name || row.course_name || `任务${row.id}` }}</template>
        </el-table-column>
        <el-table-column prop="teacher_names" label="任课老师" min-width="100" show-overflow-tooltip />
        <el-table-column label="总/已排课时" width="110" align="center">
          <template #default="{ row }">
            {{ row.total_hours || 0 }} / {{ row.scheduled_periods || 0 }}
          </template>
        </el-table-column>
        <el-table-column label="排课参数" width="130" align="center">
          <template #default="{ row }">
            <span class="text-soft">每周{{ row.sessions_per_week || 2 }}次 × {{ row.periods_per_session || 2 }}节</span>
          </template>
        </el-table-column>
      </el-table>
      <div class="dialog-footer">
        <el-button @click="visible = false">取消</el-button>
        <el-button type="primary" :disabled="!checked.length" @click="step = 1">
          下一步（已选 {{ checked.length }} 个）
        </el-button>
      </div>
    </div>

    <!-- 第 2 步：约束条件 -->
    <div v-else-if="step === 1">
      <el-form label-width="140px" style="max-width: 560px">
        <el-form-item label="自动分配教室">
          <el-switch v-model="options.auto_assign_venue" />
          <span class="form-hint">开启后为每个时段分配空闲且容量足够的教室</span>
        </el-form-item>
        <el-form-item label="避开节次">
          <el-select v-model="options.avoid_periods" multiple collapse-tags style="width: 220px"
            placeholder="不强制避开（软约束）">
            <el-option v-for="p in maxPeriod" :key="p" :label="`第${p}节`" :value="p" />
          </el-select>
        </el-form-item>
        <el-form-item label="避开星期">
          <el-select v-model="options.avoid_days" multiple collapse-tags style="width: 220px"
            placeholder="不强制避开（软约束）">
            <el-option v-for="(d, i) in dayNames" :key="i + 1" :label="d" :value="i + 1" />
          </el-select>
        </el-form-item>
        <el-form-item label="允许超课时">
          <el-switch v-model="options.allow_over_hours" />
          <span class="form-hint">勾选后不按总课时收缩排课量（可能超出计划学时）</span>
        </el-form-item>
      </el-form>
      <div class="dialog-footer">
        <el-button @click="step = 0">上一步</el-button>
        <el-button type="primary" :loading="computing" @click="runPreview">
          {{ computing ? '计算中…' : '开始排课' }}
        </el-button>
      </div>
    </div>

    <!-- 第 3 步：结果确认 -->
    <div v-else>
      <el-alert v-if="result && result.stats" :type="result.failures.length ? 'warning' : 'success'"
        :closable="false" style="margin-bottom: 12px"
        :title="`共 ${result.stats.tasks} 个任务：建议排课 ${result.stats.placed} 条` +
          (result.failures.length ? `，${result.stats.failed} 个任务存在无法安排的会话` : '，全部安排成功')" />
      <el-tabs v-model="resultTab">
        <el-tab-pane :label="`排课建议 (${result?.suggestions?.length || 0})`" name="ok">
          <el-table :data="result?.suggestions || []" border max-height="330" size="small">
            <el-table-column label="课程" min-width="150" show-overflow-tooltip>
              <template #default="{ row }">{{ row.task_name }}</template>
            </el-table-column>
            <el-table-column label="时间" width="120" align="center">
              <template #default="{ row }">周{{ dayNames[row.day_of_week - 1] }} 第{{ row.start_period }}-{{ row.end_period }}节</template>
            </el-table-column>
            <el-table-column label="周次" min-width="130" show-overflow-tooltip>
              <template #default="{ row }">
                {{ row.weeks_text }}
                <el-tooltip v-if="row.week_truncated" content="总课时不足，已自动截断周次" placement="top">
                  <el-tag size="small" type="warning" effect="plain">截断</el-tag>
                </el-tooltip>
              </template>
            </el-table-column>
            <el-table-column label="教室" width="90" align="center">
              <template #default="{ row }">{{ row.venue_name || '待分配' }}</template>
            </el-table-column>
            <el-table-column label="次序" width="80" align="center">
              <template #default="{ row }">第{{ row.session_index }}/{{ row.session_total }}次</template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
        <el-tab-pane :label="`无法安排 (${result?.failures?.length || 0})`" name="fail">
          <el-empty v-if="!(result?.failures || []).length" description="全部会话都安排成功" :image-size="80" />
          <el-table v-else :data="result?.failures || []" border max-height="330" size="small">
            <el-table-column prop="task_name" label="课程" min-width="140" show-overflow-tooltip />
            <el-table-column label="已排/应排" width="90" align="center">
              <template #default="{ row }">{{ row.placed }}/{{ row.expected }}</template>
            </el-table-column>
            <el-table-column prop="reason" label="原因" min-width="280" show-overflow-tooltip />
          </el-table>
        </el-tab-pane>
      </el-tabs>
      <div class="dialog-footer">
        <el-button @click="step = 1">返回调整</el-button>
        <el-button type="primary" :disabled="!(result?.suggestions || []).length" :loading="applying"
          @click="onApply">
          {{ applying ? '保存中…' : `应用到课表（${result?.suggestions?.length || 0} 条）` }}
        </el-button>
      </div>
    </div>
  </el-dialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  /** 排课单 id（sheet 模式下必传） */
  sheetId: { type: [Number, String], default: null },
  /** 已选教学任务（ScheduleView 的 selectedTasks，含 scheduled_periods） */
  tasks: { type: Array, default: () => [] },
})
const emit = defineEmits(['update:modelValue', 'apply'])

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v),
})

const dayNames = ['一', '二', '三', '四', '五', '六', '日']
const maxPeriod = 12
const step = ref(0)
const checked = ref([])
const options = ref({ auto_assign_venue: false, avoid_periods: [], avoid_days: [], allow_over_hours: false })
const computing = ref(false)
const applying = ref(false)
const result = ref(null)
const resultTab = ref('ok')

/** 未排满的任务才可勾选 */
function isSchedulable(row) {
  const total = row.total_hours || 0
  const scheduled = row.scheduled_periods || 0
  return total > 0 && scheduled < total
}

watch(visible, (v) => {
  if (v) {
    step.value = 0
    result.value = null
    options.value = { auto_assign_venue: false, avoid_periods: [], avoid_days: [], allow_over_hours: false }
    checked.value = props.tasks.filter(isSchedulable)
  }
})

async function runPreview() {
  computing.value = true
  try {
    const res = await api.schedAutoSchedulePreview({
      sheet_id: Number(props.sheetId),
      task_ids: checked.value.map((r) => r.id),
      options: options.value,
    })
    result.value = res
    resultTab.value = 'ok'
    step.value = 2
  } catch (e) {
    ElMessage.error(e.message || '自动排课计算失败')
  } finally {
    computing.value = false
  }
}

/** 应用：交给父组件走现有保存链路；父组件保存成功后关闭弹窗 */
function onApply() {
  applying.value = true
  emit('apply', result.value.suggestions, {
    done: (success) => {
      applying.value = false
      if (success) visible.value = false
    },
  })
}
</script>

<style scoped>
.step-hint {
  margin-bottom: 10px;
  padding: 8px 12px;
  font-size: 13px;
  color: #909399;
  background: #f5f7fa;
  border-radius: 4px;
}
.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 14px;
}
.form-hint {
  margin-left: 10px;
  font-size: 12px;
  color: #909399;
}
</style>
