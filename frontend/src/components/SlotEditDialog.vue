<template>
  <el-dialog v-model="visible" :title="editing ? '调整排课' : '新增排课'" width="560px">
    <el-form :model="form" label-width="96px">
      <el-form-item label="班级">
        <el-select v-model="form.class_id" filterable clearable :disabled="lockClass"
          placeholder="请选择班级（留空表示公共教学班）" style="width: 100%">
          <el-option v-for="o in classOptions" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
      </el-form-item>
      <el-form-item label="教学任务">
        <el-select v-model="form.task_id" filterable style="width: 100%">
          <el-option v-for="t in tasks" :key="t.id" :label="taskLabel(t)" :value="t.id" />
        </el-select>
      </el-form-item>
      <el-row :gutter="10">
        <el-col :span="8">
          <el-form-item label="星期">
            <el-select v-model="form.day_of_week" style="width: 100%">
              <el-option v-for="(d, i) in days" :key="d" :label="d" :value="i + 1" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item label="开始节">
            <el-select v-model="form.start_period" style="width: 100%">
              <el-option v-for="p in timeslots" :key="p.period" :label="p.label" :value="p.period" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item label="连排节">
            <el-input-number v-model="form.periods" :min="1" :max="4" style="width: 100%" />
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item label="教室">
        <el-select v-model="form.venue_id" filterable clearable remote reserve-keyword
          :remote-method="loadVenues" @focus="loadVenues('')" placeholder="按名称搜索教室" style="width: 100%">
          <el-option v-for="o in venueOptions" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
      </el-form-item>
      <el-form-item label="上课地点">
        <el-input v-model="form.class_location" placeholder="非必填，如「逸夫楼 305」或线上会议号" style="width: 100%" />
      </el-form-item>
      <el-form-item label="周次" required>
        <WeekPicker v-model="form.week_pattern" :total="totalWeeks" />
      </el-form-item>
      <el-form-item v-if="editing">
        <el-checkbox v-model="form.locked">锁定（清空排课时不删除）</el-checkbox>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button v-if="editing" type="danger" plain style="float: left" :loading="saving"
        @click="emit('remove', form.id)">删除</el-button>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="saving" @click="emit('submit')">保存</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, watch } from 'vue'
import { api } from '@/api'
import WeekPicker from '@/components/WeekPicker.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  /** 表单数据；新增 / 编辑由父级组装 */
  form: { type: Object, required: true },
  editing: { type: Boolean, default: false },
  saving: { type: Boolean, default: false },
  tasks: { type: Array, default: () => [] },
  timeslots: { type: Array, default: () => [] },
  days: { type: Array, default: () => [] },
  classOptions: { type: Array, default: () => [] },
  /** 学期总周数，决定周次勾选范围 */
  totalWeeks: { type: Number, default: 24 },
  /** 排课单模式下班级由排课单决定，不允许改动 */
  lockClass: { type: Boolean, default: false }
})
const emit = defineEmits(['update:modelValue', 'submit', 'remove'])

const visible = ref(props.modelValue)
const venueOptions = ref([])

watch(() => props.modelValue, (v) => { visible.value = v })
watch(visible, (v) => emit('update:modelValue', v))

async function loadVenues(keyword) {
  venueOptions.value = await api.options('venues', keyword || '').catch(() => [])
}

function taskLabel(t) {
  return `${t.course_name || '未指定课程'}${t.section_no ? '-' + t.section_no : ''}｜${t.teacher_names || t.teacher_name || ''}｜${t.weeks_text || ''}`
}

loadVenues('')
</script>
