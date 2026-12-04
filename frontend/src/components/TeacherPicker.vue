<template>
  <div>
    <el-select
      v-model="inner"
      multiple
      filterable
      allow-create
      default-first-option
      :reserve-keyword="false"
      :placeholder="placeholder"
      style="width: 100%"
      @change="onChange"
    >
      <el-option v-for="o in options" :key="o.value" :label="o.label" :value="o.value" />
    </el-select>
    <div v-if="inner.length" class="text-soft" style="font-size: 12px; margin-top: 4px">
      已选：{{ inner.map((v) => labelOf(v)).join('、') }}
    </div>
    <div class="text-soft" style="font-size: 12px; margin-top: 2px">
      {{ max > 0 ? `最多可选 ${max} 位，至少 1 位；` : '' }}可从列表选择，也可直接输入「工号+姓名」（如
      <code>10086 张三</code>）自动建档并开通账号
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'

const props = defineProps({
  modelValue: { type: Array, default: () => [] },
  placeholder: { type: String, default: '选择任课老师（可输入工号+姓名新建）' },
  /** 最多可选人数，0 表示不限制 */
  max: { type: Number, default: 0 }
})
const emit = defineEmits(['update:modelValue'])

const options = ref([])
const inner = ref([...props.modelValue])

watch(
  () => props.modelValue,
  (v) => {
    inner.value = [...v]
  }
)

function labelOf(v) {
  const hit = options.value.find((o) => o.value === v)
  return hit ? hit.label : v
}

function onChange(val) {
  let next = val || []
  if (props.max > 0 && next.length > props.max) {
    next = next.slice(0, props.max)
    ElMessage.warning(`任课老师最多 ${props.max} 位`)
    inner.value = [...next]
  }
  emit('update:modelValue', next)
}

onMounted(async () => {
  options.value = await api.options('teachers', '')
})
</script>