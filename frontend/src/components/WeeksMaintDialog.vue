<template>
  <el-dialog v-model="visible" :title="`周次维护 · ${semester}`" width="680px" destroy-on-close>
    <el-alert type="info" :closable="false" show-icon style="margin-bottom: 12px"
      title="勾选的假期不计入教学周次，其后的教学周次整体顺延（第 N 周对应的日期区间后移，已排课程的星期与节次不变）。不勾选任何假期时按自然周计算。" />

    <div v-if="!start_date" class="empty-tip">该学期未设置开学日期，无法换算周次。请先在学期卡片中补充开学日期。</div>

    <template v-else>
      <!-- 可勾选的假期段：来自节假日维护里的法定假日连续段 -->
      <div class="section-title">假期顺延区间</div>
      <div v-if="!items.length" class="empty-tip">学期范围内没有法定假日记录，无需顺延。</div>
      <el-checkbox-group v-else v-model="checkedKeys" style="display: flex; flex-direction: column; gap: 6px">
        <el-checkbox v-for="it in items" :key="it.key" :value="it.key" class="skip-item">
          <span class="skip-name">{{ it.name }}</span>
          <span class="skip-range">{{ it.start }} ~ {{ it.end }}</span>
          <span class="skip-days">{{ it.days }} 天</span>
          <span v-if="it.saved" class="skip-saved">已保存</span>
        </el-checkbox>
      </el-checkbox-group>

      <!-- 顺延前后对照：保存前即可看到每一周日期的变化 -->
      <div class="section-title" style="margin-top: 14px">周次对照预览</div>
      <el-table :data="preview" size="small" border max-height="300">
        <el-table-column prop="week" label="周次" width="70">
          <template #default="{ row }">第 {{ row.week }} 周</template>
        </el-table-column>
        <el-table-column label="顺延前">
          <template #default="{ row }">{{ row.current_start }} ~ {{ row.current_end }}</template>
        </el-table-column>
        <el-table-column label="顺延后">
          <template #default="{ row }">
            <span :class="{ changed: row.changed }">{{ row.new_start }} ~ {{ row.new_end }}</span>
          </template>
        </el-table-column>
        <el-table-column label="变化" width="80">
          <template #default="{ row }">
            <el-tag v-if="row.changed" size="small" type="warning">顺延</el-tag>
            <span v-else class="text-soft">不变</span>
          </template>
        </el-table-column>
      </el-table>

      <div class="hint" style="margin-top: 10px">
        顺延共 <b>{{ changedCount }}</b> 周；学期结束日期将由
        <b>{{ end_date || '未设置' }}</b> 调整为 <b>{{ newEndDate || '未设置' }}</b>
        （按 {{ weeks }} 个教学周顺延计算）。
      </div>
    </template>

    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="saving" :disabled="!start_date" @click="submit">保存</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.skip-item { height: auto; margin-right: 0; }
.skip-name { font-weight: 600; margin-right: 8px; }
.skip-range { color: var(--text-soft); font-size: 12.5px; margin-right: 8px; }
.skip-days { color: var(--text-soft); font-size: 12.5px; }
.skip-saved {
  font-size: 11px; color: var(--brand); background: var(--brand-soft, #eef3fb);
  border-radius: 8px; padding: 1px 7px; margin-left: 8px;
}
.changed { color: #b45309; font-weight: 600; }
.empty-tip { text-align: center; color: var(--text-soft); font-size: 13px; padding: 14px 0; }
.hint { font-size: 12.5px; color: var(--text-soft); }
</style>

<script setup>
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  /** 学期标识，如 2026-2027 秋季 */
  semester: { type: String, default: '' },
})
const emit = defineEmits(['update:modelValue', 'saved'])

const visible = ref(props.modelValue)
const loading = ref(false)
const saving = ref(false)

const start_date = ref('')
const end_date = ref('')
const weeks = ref(0)
const items = ref([])
const checkedKeys = ref([])
const preview = ref([])

/** 勾选项 → 提交给后端的顺延区间 */
const selectedSkips = computed(() =>
  items.value.filter((it) => checkedKeys.value.includes(it.key))
    .map(({ start, end, name }) => ({ start, end, name }))
)

const changedCount = computed(() => preview.value.filter((r) => r.changed).length)

/** 顺延后学期最后一天：本地按 7 个非顺延天一周推进，与后端口径一致 */
const newEndDate = computed(() => {
  if (!start_date.value || !weeks.value) return ''
  const map = walkWeeks(start_date.value, weeks.value, new Set(
    selectedSkips.value.flatMap((s) => dateRange(s.start, s.end))
  ))
  const days = map[weeks.value]
  return days ? days[days.length - 1] : ''
})

watch(() => props.modelValue, (v) => { visible.value = v })
watch(visible, (v) => {
  emit('update:modelValue', v)
  if (v && props.semester) load()
})

async function load() {
  loading.value = true
  try {
    const res = await api.schedWeeks(props.semester)
    start_date.value = res.start_date || ''
    end_date.value = res.end_date || ''
    weeks.value = res.weeks || 0
    const saved = res.skips || []
    const savedKeys = new Set(saved.map((s) => `${s.start}~${s.end}`))
    // 候选 = 法定假日连续段；已保存但节假日表里已删掉的区间也要显示出来供取消勾选
    const list = (res.candidates || []).map((c) => ({
      ...c,
      key: `${c.start}~${c.end}`,
      saved: savedKeys.has(`${c.start}~${c.end}`),
    }))
    for (const s of saved) {
      const key = `${s.start}~${s.end}`
      if (!list.some((it) => it.key === key)) {
        list.push({ ...s, key, days: dateRange(s.start, s.end).length, saved: true })
      }
    }
    list.sort((a, b) => (a.start < b.start ? -1 : 1))
    items.value = list
    // 默认勾选：已保存的区间 + 5 天及以上的假期段（国庆 / 春季学期级别的长假）
    checkedKeys.value = list
      .filter((it) => it.saved || Number(it.days) >= 5)
      .map((it) => it.key)
    preview.value = res.preview || []
    refreshPreview()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

/** 勾选变化时本地重算对照表（口径与后端一致：7 个非顺延天一周） */
function refreshPreview() {
  const skipSet = new Set(
    selectedSkips.value.flatMap((s) => dateRange(s.start, s.end))
  )
  const naive = walkWeeks(start_date.value, weeks.value, new Set())
  const shifted = walkWeeks(start_date.value, weeks.value, skipSet)
  const rows = []
  for (let w = 1; w <= weeks.value; w++) {
    const nd = naive[w] || []
    const sd = shifted[w] || []
    rows.push({
      week: w,
      current_start: nd[0] || '',
      current_end: nd[nd.length - 1] || '',
      new_start: sd[0] || '',
      new_end: sd[sd.length - 1] || '',
      changed: !!nd.length && !!sd.length && (nd[0] !== sd[0] || nd[nd.length - 1] !== sd[sd.length - 1]),
    })
  }
  preview.value = rows
}
watch(checkedKeys, refreshPreview)

async function submit() {
  saving.value = true
  try {
    const res = await api.schedSaveWeeks(props.semester, selectedSkips.value)
    ElMessage.success(selectedSkips.value.length
      ? `已保存：${selectedSkips.value.length} 段假期顺延，共 ${changedCount.value} 周后移`
      : '已清空顺延区间，周次恢复自然周口径')
    preview.value = res.preview || []
    emit('saved')
    visible.value = false
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

const p2 = (n) => String(n).padStart(2, '0')
const iso = (d) => `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`

/** 闭区间日期列表（YYYY-MM-DD） */
function dateRange(start, end) {
  const out = []
  const d = new Date(`${start}T00:00:00`)
  const e = new Date(`${end}T00:00:00`)
  while (d <= e) {
    out.push(iso(d))
    d.setDate(d.getDate() + 1)
  }
  return out
}

/** 周次推进：开学周一起每 7 个非顺延天为一周，返回 {周次: [日期…]}。
 * 与后端一致：推进到第 total 周的第 7 个非顺延天才停（最后一周才有完整 7 天）。 */
function walkWeeks(startDate, totalWeeks, skipSet) {
  const map = {}
  const d = new Date(`${startDate}T00:00:00`)
  if (Number.isNaN(d.getTime())) return map
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7)) // 对齐到周一
  let pos = 0
  let guard = 0
  const total = Math.max(Number(totalWeeks) || 1, 1)
  while (pos < 7 * total && guard++ < 2000) {
    if (!skipSet.has(iso(d))) {
      pos++
      const w = Math.floor((pos - 1) / 7) + 1
      ;(map[w] = map[w] || []).push(iso(d))
    }
    d.setDate(d.getDate() + 1)
  }
  return map
}
</script>
