<template>
  <div class="page">
    <div class="toolbar">
      <h2 class="page-title">用户与角色</h2>
      <div class="grow" />
      <el-button type="primary" :icon="'Plus'" @click="openCreate">新建账号</el-button>
    </div>

    <el-alert type="info" :closable="false" style="margin-bottom: 12px"
      title="本页管理管理员 / 学院教务员 / 只读账号；任课教师的登录账号在「任课老师」页开通。" />

    <el-table v-loading="loading" :data="rows" border>
      <el-table-column prop="username" label="用户名" min-width="120" />
      <el-table-column prop="full_name" label="姓名" min-width="100" />
      <el-table-column label="角色" width="110" align="center">
        <template #default="{ row }">
          <el-tag :type="row.role === 'admin' ? 'danger' : row.role === 'dept_admin' ? 'warning' : 'info'" size="small">
            {{ row.role_label }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="department_name" label="所属学院" min-width="120" />
      <el-table-column label="状态" width="80" align="center">
        <template #default="{ row }">
          <el-tag :type="row.is_active ? 'success' : 'info'" size="small">{{ row.is_active ? '启用' : '停用' }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="220" align="center">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
          <el-button link type="warning" size="small" @click="onResetPwd(row)">重置密码</el-button>
          <el-popconfirm title="确定删除该账号？" @confirm="onDelete(row)">
            <template #reference>
              <el-button link type="danger" size="small">删除</el-button>
            </template>
          </el-popconfirm>
        </template>
      </el-table-column>
    </el-table>

    <!-- 新建 / 编辑弹窗 -->
    <el-dialog v-model="dlgVisible" :title="editing ? '编辑账号' : '新建账号'" width="480px"
      :close-on-click-modal="false">
      <el-form :model="form" label-width="100px">
        <el-form-item label="用户名" required>
          <el-input v-model="form.username" :disabled="!!editing" placeholder="登录用户名" />
        </el-form-item>
        <el-form-item label="姓名">
          <el-input v-model="form.full_name" placeholder="真实姓名" />
        </el-form-item>
        <el-form-item label="角色" required>
          <el-select v-model="form.role" style="width: 100%">
            <el-option label="学院教务员" value="dept_admin" />
            <el-option label="只读" value="viewer" />
            <el-option label="管理员" value="admin" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="form.role === 'dept_admin'" label="所属学院" required>
          <el-select v-model="form.department_id" style="width: 100%" placeholder="选择该教务员管辖的学院">
            <el-option v-for="d in departments" :key="d.id" :label="d.name" :value="d.id" />
          </el-select>
          <div class="form-hint">登录后只能看到和管理该学院的排课单与教学任务</div>
        </el-form-item>
        <el-form-item v-if="!editing" label="初始密码">
          <el-input v-model="form.password" placeholder="留空则自动生成随机密码" show-password />
        </el-form-item>
        <el-form-item label="邮箱"><el-input v-model="form.email" /></el-form-item>
        <el-form-item label="手机号"><el-input v-model="form.phone" /></el-form-item>
        <el-form-item v-if="editing" label="状态">
          <el-switch v-model="form.is_active" active-text="启用" inactive-text="停用" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dlgVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onSave">保存</el-button>
      </template>
    </el-dialog>

    <!-- 密码结果弹窗：初始密码只在此时展示一次 -->
    <el-dialog v-model="pwdVisible" title="新密码" width="420px">
      <el-alert type="success" :closable="false"
        title="密码已重置，请复制新密码告知本人" style="margin-bottom: 12px" />
      <div class="pwd-box">{{ newPwd }}</div>
      <template #footer>
        <el-button type="primary" @click="copyPwd">复制</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'

const rows = ref([])
const loading = ref(false)
const dlgVisible = ref(false)
const editing = ref(null)
const saving = ref(false)
const departments = ref([])
const pwdVisible = ref(false)
const newPwd = ref('')
const form = ref({})

async function load() {
  loading.value = true
  try {
    rows.value = await api.users().then((r) => r.items || [])
  } catch (e) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

async function loadDepartments() {
  try {
    const r = await api.list('departments', { page: 1, page_size: 100 })
    departments.value = r.items || []
  } catch {
    departments.value = []
  }
}

function openCreate() {
  editing.value = null
  form.value = { username: '', full_name: '', role: 'dept_admin', department_id: null, password: '', email: '', phone: '' }
  dlgVisible.value = true
}

function openEdit(row) {
  editing.value = row
  form.value = {
    username: row.username, full_name: row.full_name, role: row.role,
    department_id: row.department_id, email: row.email, phone: row.phone,
    is_active: row.is_active,
  }
  dlgVisible.value = true
}

async function onSave() {
  saving.value = true
  try {
    if (editing.value) {
      await api.userUpdate(editing.value.id, form.value)
      ElMessage.success('已保存')
    } else {
      const created = await api.userCreate(form.value)
      dlgVisible.value = false
      newPwd.value = created.initial_password || ''
      pwdVisible.value = true
    }
    await load()
    if (editing.value) dlgVisible.value = false
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function onResetPwd(row) {
  try {
    const r = await api.userResetPassword(row.id)
    newPwd.value = r.new_password
    pwdVisible.value = true
  } catch (e) {
    ElMessage.error(e.message || '重置失败')
  }
}

async function copyPwd() {
  try {
    await navigator.clipboard.writeText(newPwd.value)
    ElMessage.success('已复制')
  } catch {
    ElMessage.warning('复制失败，请手动选择复制')
  }
}

async function onDelete(row) {
  try {
    await api.userDelete(row.id)
    ElMessage.success('已删除')
    await load()
  } catch (e) {
    ElMessage.error(e.message || '删除失败')
  }
}

onMounted(() => { load(); loadDepartments() })
</script>

<style scoped>
.page { padding: 16px; }
.toolbar { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }
.page-title { margin: 0; font-size: 18px; }
.grow { flex: 1; }
.form-hint { font-size: 12px; color: #909399; line-height: 1.6; }
.pwd-box {
  padding: 14px;
  font-size: 20px;
  font-weight: 600;
  font-family: monospace;
  text-align: center;
  background: #f5f7fa;
  border-radius: 6px;
  letter-spacing: 2px;
}
</style>
