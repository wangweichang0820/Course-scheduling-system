<template>
  <el-container class="app-shell">
    <!-- 移动端：侧边栏转为左侧抽屉（同一套菜单 markup，CSS 固定定位 + 平移），点遮罩 / 切路由收起 -->
    <div v-if="isMobile && mobileNavOpen" class="nav-scrim" @click="mobileNavOpen = false" />
    <el-aside :width="isMobile ? '250px' : collapsed ? '64px' : '250px'" class="app-aside"
      :class="{ 'aside-mobile': isMobile, 'aside-open': mobileNavOpen }">
      <div class="brand">
        <span class="brand-logo">C</span>
        <span v-show="!collapsed || isMobile">Course scheduling system</span>
        <el-button v-if="isMobile" class="brand-close" text :icon="'Close'" aria-label="关闭菜单"
          @click="mobileNavOpen = false" />
      </div>
      <el-menu
        class="app-menu"
        :default-active="activePath"
        :default-openeds="openedGroups"
        :collapse="isMobile ? false : collapsed"
        :collapse-transition="false"
        router
      >
        <template v-for="item in menus" :key="item.key">
          <el-sub-menu v-if="item.type === 'group' || item.type === 'sub'" :index="item.key">
            <template #title>
              <el-icon><component :is="item.icon" /></el-icon>
              <span>{{ item.title }}</span>
            </template>
            <!-- 分组内的子菜单（如 基础信息 → 教室场地 → 校区）再渲染一层 -->
            <template v-for="c in item.children" :key="c.path || c.key">
              <el-sub-menu v-if="c.type === 'sub'" :index="c.key">
                <template #title>
                  <el-icon v-if="c.icon"><component :is="c.icon" /></el-icon>
                  <span>{{ c.title }}</span>
                </template>
                <el-menu-item v-for="g in c.children" :key="g.path" :index="g.path">
                  <el-icon v-if="g.icon"><component :is="g.icon" /></el-icon>
                  <template #title>{{ g.title }}</template>
                </el-menu-item>
              </el-sub-menu>
              <el-menu-item v-else :index="c.path">
                <el-icon v-if="c.icon"><component :is="c.icon" /></el-icon>
                <template #title>
                  <span>{{ c.title }}</span>
                  <span
                    v-if="c.badgeKey === 'imports' && pendingBadge > 0"
                    class="menu-badge"
                    :title="`待确认 ${pendingBadge} 个批次`"
                  >{{ pendingBadge }}</span>
                  <span
                    v-else-if="c.badgeKey === 'location-imports' && locationBadge > 0"
                    class="menu-badge"
                    :title="`待确认 ${locationBadge} 个批次`"
                  >{{ locationBadge }}</span>
                </template>
              </el-menu-item>
            </template>
          </el-sub-menu>
          <el-menu-item v-else :index="item.path">
            <el-icon><component :is="item.icon" /></el-icon>
            <template #title>{{ item.title }}</template>
          </el-menu-item>
        </template>
      </el-menu>
    </el-aside>

    <el-container>
      <el-header class="app-header" :class="{ 'header-mobile': isMobile }">
        <div style="display: flex; align-items: center; gap: 12px; min-width: 0">
          <el-button text :icon="isMobile ? 'Expand' : collapsed ? 'Expand' : 'Fold'" aria-label="菜单"
            @click="toggleNav" />
          <el-breadcrumb v-if="!isMobile" separator="/">
            <el-breadcrumb-item>首页</el-breadcrumb-item>
            <el-breadcrumb-item>{{ currentTitle }}</el-breadcrumb-item>
          </el-breadcrumb>
          <span v-else class="header-title">{{ currentTitle }}</span>
          <!-- 顶部筛选：仅管理员可见；班型→学院→专业 三级级联 -->
          <div v-if="!isMobile && auth.isAdmin" class="header-filters">
            <el-select v-model="filters.class_form" placeholder="全部班型" clearable size="small"
              style="width: 140px" @change="onFormChange">
              <el-option label="全部班型" value="" />
              <el-option label="全日制" value="全日制" />
              <el-option label="非全日制周末班" value="非全日制周末班" />
              <el-option label="非全日制集中班" value="非全日制集中班" />
            </el-select>
            <el-select v-model="filters.department" placeholder="全部学院" clearable size="small"
              style="width: 140px" :disabled="!deptOptions.length && !filters.class_form" @change="onDeptChange">
              <el-option label="全部学院" value="" />
              <el-option v-for="d in deptOptions" :key="d" :label="d" :value="d" />
            </el-select>
            <el-select v-model="filters.major" placeholder="全部专业" clearable size="small"
              style="width: 140px" :disabled="!majorOptions.length && !filters.department">
              <el-option label="全部专业" value="" />
              <el-option v-for="m in majorOptions" :key="m" :label="m" :value="m" />
            </el-select>
            <el-icon v-if="filters.isActive" class="filter-clear" title="清除筛选" @click="filters.clear"><CircleClose /></el-icon>
          </div>
        </div>
        <div style="display: flex; align-items: center; gap: 10px">
          <el-tag v-if="!isMobile" size="small" type="info">{{ roleText }}</el-tag>
          <el-dropdown @command="onCommand">
            <span style="cursor: pointer; display: flex; align-items: center; gap: 6px">
              <el-avatar :size="28" style="background: var(--brand)">{{ initial }}</el-avatar>
              <span class="user-name">{{ auth.user?.full_name || auth.user?.username }}</span>
              <el-icon><ArrowDown /></el-icon>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="pwd">修改密码</el-dropdown-item>
                <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>

      <el-main class="app-main">
        <router-view v-slot="{ Component }">
          <component :is="Component" :key="route.fullPath" />
        </router-view>
      </el-main>
    </el-container>

    <el-dialog v-model="pwdVisible" :title="pwdTip ? '建议修改初始密码' : '修改密码'" width="400px">
      <el-alert
        v-if="pwdTip"
        type="warning"
        :closable="false"
        show-icon
        title="您的初始密码是工号，为保障账号安全建议尽快修改。"
        description="这只是提醒，不会强制修改；也可以稍后在右上角「修改密码」中随时处理。"
        style="margin-bottom: 12px"
      />
      <el-form :model="pwdForm" label-width="80px">
        <el-form-item label="原密码"><el-input v-model="pwdForm.old_password" type="password" show-password /></el-form-item>
        <el-form-item label="新密码"><el-input v-model="pwdForm.new_password" type="password" show-password /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="pwdVisible = false">{{ pwdTip ? '稍后再说' : '取消' }}</el-button>
        <el-button type="primary" :loading="pwdLoading" @click="submitPwd">确定</el-button>
      </template>
    </el-dialog>
  </el-container>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { CircleClose } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { useFiltersStore } from '@/stores/filters'
import { useIsMobile } from '@/composables/useIsMobile'
import { api } from '@/api'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const filters = useFiltersStore()
const collapsed = ref(false)

// ---- 顶部筛选字典选项（带条件缓存刷新）----
const deptOptions = ref([])
const majorOptions = ref([])
async function loadDict(field, target) {
  if (!auth.isAdmin) return
  const values = await filters.getDict(field)
  target.value = values
}
async function loadAllDicts() {
  if (!auth.isAdmin) return
  await Promise.all([
    loadDict('department', deptOptions),
    loadDict('major', majorOptions),
  ])
}
function onFormChange() {
  filters.setClassForm(filters.class_form)
  // 班型变了 → 学院/专业字典可能也变，重新拉
  filters.invalidateDict()
  loadAllDicts()
}
function onDeptChange() {
  filters.setDepartment(filters.department)
  // 学院变了 → 专业字典可能也变
  filters.invalidateDict()
  loadDict('major', majorOptions)
}
onMounted(() => { loadAllDicts() })

// ---- 移动端导航：≤768px 时侧边栏变抽屉，头部只留标题与账号 ----
const isMobile = useIsMobile()
const mobileNavOpen = ref(false)
function toggleNav() {
  if (isMobile.value) mobileNavOpen.value = !mobileNavOpen.value
  else collapsed.value = !collapsed.value
}
// 点菜单跳转后自动收起抽屉；回到桌面宽度时复位抽屉状态
watch(() => route.fullPath, () => { mobileNavOpen.value = false })
watch(isMobile, (v) => { if (!v) mobileNavOpen.value = false })

// 徽标：教学任务「导入与确认」与「上课地点导入」各自的待确认批次数，仅管理员轮询
const pendingBadge = ref(0)
const locationBadge = ref(0)
async function refreshBadge() {
  if (!auth.isAdmin) return
  try {
    const res = await api.importSummary()
    pendingBadge.value = res?.batches || 0
    locationBadge.value = res?.location_batches || 0
  } catch {
    /* 徽标失败不影响页面 */
  }
}
function onBadgeEvent() {
  refreshBadge()
}
onMounted(() => {
  refreshBadge()
  window.addEventListener('import-badge-refresh', onBadgeEvent)
})
onUnmounted(() => window.removeEventListener('import-badge-refresh', onBadgeEvent))
watch(() => route.fullPath, refreshBadge)

const GROUP_ICON = {
  基础信息: 'School',
  排课流程: 'Calendar',
  系统管理: 'SetUp'
}

// 角色可见性：hidden 不进菜单，admin 仅管理员，teacher=false 对教师隐藏。
// deptOk 标记的业务页对学院教务员开放（系统维护 / 导入 / 用户管理页除外）。
function canSee(m) {
  if (!m.meta || m.meta.hidden) return false
  if (m.meta.admin && !auth.isAdmin) return false
  if (m.meta.teacher === false && auth.isTeacher) return false
  if (m.meta.teacher === false && auth.isDeptAdmin && m.meta.deptOk !== true) return false
  return true
}

// 菜单按业务模块分组：无 group 的（如统计概览）单独作为一级菜单
const menus = computed(() => {
  const nodes = []
  for (const c of router.options.routes.find((r) => r.path === '/').children) {
    if (!canSee(c)) continue
    const item = { path: '/' + c.path, title: c.meta.title, icon: c.meta.icon, group: c.meta.group }
    // 带子路由的作为可展开分组（如教学任务下分三种授课形式），子项同样按角色过滤
    const kids = (c.children || []).filter(canSee)
    if (kids.length) {
      const children = kids.map((k) => ({
        path: '/' + c.path + '/' + k.path,
        title: k.meta.title,
        icon: k.meta.icon,
        classForm: k.meta.classForm || '',
        badgeKey: k.meta.badge || ''
      }))
      // 归入模块分组的子菜单（如 基础信息 → 教室场地）在组内再嵌一层
      if (item.group) {
        let g = nodes.find((x) => x.type === 'group' && x.title === item.group)
        if (!g) {
          g = { key: 'g-' + item.group, type: 'group', title: item.group, icon: GROUP_ICON[item.group], children: [] }
          nodes.push(g)
        }
        g.children.push({ key: item.path, type: 'sub', ...item, children })
        continue
      }
      nodes.push({ key: item.path, type: 'sub', ...item, children })
      continue
    }
    if (!item.group) {
      nodes.push({ key: item.path, type: 'item', ...item })
      continue
    }
    let g = nodes.find((x) => x.type === 'group' && x.title === item.group)
    if (!g) {
      g = { key: 'g-' + item.group, type: 'group', title: item.group, icon: GROUP_ICON[item.group], children: [] }
      nodes.push(g)
    }
    g.children.push(item)
  }
  return nodes
})

const activePath = computed(() => '/' + route.path.replace(/^\//, ''))
// 当前所在的模块分组默认展开（含三级结构：组 -> 子菜单 -> 页面）
const openedGroups = computed(() =>
  menus.value
    .filter((m) => {
      if (m.type !== 'group' && m.type !== 'sub') return false
      return m.children.some((c) => {
        if (activePath.value === c.path || activePath.value.startsWith(c.path + '/')) return true
        return (c.children || []).some((g) => activePath.value === g.path)
      })
    })
    .map((m) => m.key)
)

/** 面包屑标题：详情页显示自己的名字，一级菜单显示模块名 */
const currentTitle = computed(() => route.meta.title || '')
const initial = computed(() => (auth.user?.full_name || auth.user?.username || 'U').slice(0, 1))
const roleText = computed(() => ({ admin: '管理员', dept_admin: '学院教务员', teacher: '教师', viewer: '只读' }[auth.user?.role] || '用户'))

const pwdVisible = ref(false)
const pwdLoading = ref(false)
// pwdTip=true 时是「首次登录建议改密」的提醒弹窗，可直接关闭
const pwdTip = ref(false)
const pwdForm = ref({ old_password: '', new_password: '' })
const PWD_TIP_KEY = 'pwd_tip_shown'

function onCommand(cmd) {
  if (cmd === 'logout') {
    auth.logout()
    router.push('/login')
  } else if (cmd === 'pwd') {
    pwdForm.value = { old_password: '', new_password: '' }
    pwdTip.value = false
    pwdVisible.value = true
  }
}

async function submitPwd() {
  if (!pwdForm.value.new_password) return ElMessage.warning('请输入新密码')
  pwdLoading.value = true
  try {
    await api.changePassword(pwdForm.value)
    ElMessage.success('修改成功')
    pwdVisible.value = false
    // 同步清除本地的「需改密」标记，避免下次登录继续提醒
    if (auth.user) {
      auth.user = { ...auth.user, must_change_password: 0 }
      localStorage.setItem('user', JSON.stringify(auth.user))
    }
  } finally {
    pwdLoading.value = false
  }
}

// 初始密码仍是工号时提醒一次（仅提醒，不强制修改）
onMounted(() => {
  if (!auth.needPwdTip) return
  const shown = JSON.parse(localStorage.getItem(PWD_TIP_KEY) || '{}')
  if (shown[auth.user?.username]) return
  shown[auth.user.username] = 1
  localStorage.setItem(PWD_TIP_KEY, JSON.stringify(shown))
  pwdForm.value = { old_password: '', new_password: '' }
  pwdTip.value = true
  pwdVisible.value = true
})
</script>

<style scoped>
.menu-badge {
  display: inline-block;
  min-width: 16px;
  height: 16px;
  line-height: 16px;
  padding: 0 5px;
  margin-left: 6px;
  border-radius: 8px;
  background: #f56c6c;
  color: #fff;
  font-size: 12px;
  text-align: center;
  vertical-align: middle;
}

/* ---------- 移动端：抽屉导航 + 紧凑头部 ---------- */
.nav-scrim {
  position: fixed;
  inset: 0;
  z-index: 1400;
  background: rgba(8, 18, 40, 0.45);
  animation: scrim-in 0.2s ease both;
}
@keyframes scrim-in {
  from { opacity: 0; }
  to { opacity: 1; }
}
.aside-mobile {
  position: fixed;
  top: 0;
  left: 0;
  bottom: 0;
  z-index: 1500;
  transform: translateX(-102%);
  visibility: hidden;
  transition: transform 0.24s ease, visibility 0.24s;
  box-shadow: 0 0 40px rgba(2, 9, 22, 0.4);
}
.aside-mobile.aside-open {
  transform: translateX(0);
  visibility: visible;
}
.brand > span:nth-child(2) {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 14px;
}
.brand-close {
  margin-left: auto;
  color: #c3cbdb !important;
  font-size: 18px;
}
.brand-close:hover {
  color: #fff !important;
  background: rgba(255, 255, 255, 0.08) !important;
}
.header-mobile {
  height: 52px;
  padding: 0 10px;
}
.header-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
/* 手机上头像保留、姓名收起，给标题让位 */
.header-mobile .user-name {
  display: none;
}
/* 抽屉里菜单行加高，手指好点 */
.aside-mobile :deep(.el-menu-item),
.aside-mobile :deep(.el-sub-menu__title) {
  height: 46px;
  line-height: 46px;
}

/* 顶部筛选下拉组 */
.header-filters {
  display: flex;
  align-items: center;
  gap: 6px;
  padding-left: 12px;
  margin-left: 4px;
  border-left: 1px solid var(--border, #e4e7ed);
}
.header-filters .filter-clear {
  cursor: pointer;
  color: #909399;
  font-size: 16px;
  transition: color .15s;
}
.header-filters .filter-clear:hover {
  color: #f56c6c;
}
</style>
