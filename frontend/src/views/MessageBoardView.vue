<template>
  <div class="board">
    <!-- ============ 顶部：标题 + 筛选 ============ -->
    <div class="panel">
      <div class="toolbar">
        <span class="panel-title">课表留言板</span>
        <el-tag v-if="auth.isTeacher" size="small" type="success" effect="plain">
          只显示本人的留言和管理员回复
        </el-tag>
        <el-tag v-else size="small" type="warning" effect="plain">
          管理员可见全部留言，共 {{ total }} 条，其中待回复 {{ waiting }} 条
        </el-tag>

        <div class="grow" />

        <template v-if="auth.isAdmin">
          <el-select v-model="filters.status" class="ctrl-sm" placeholder="全部状态" clearable @change="load">
            <el-option v-for="[v, l] in statusPairs" :key="v" :label="l" :value="v" />
          </el-select>
          <el-select v-model="filters.category" class="ctrl-sm" placeholder="全部类型" clearable @change="load">
            <el-option v-for="c in categories" :key="c" :label="c" :value="c" />
          </el-select>
          <el-select v-model="filters.semester" class="ctrl" placeholder="全部学期" clearable @change="load">
            <el-option v-for="s in semesters" :key="s" :label="s" :value="s" />
          </el-select>
          <el-input v-model="filters.keyword" class="ctrl" placeholder="留言内容 / 姓名" clearable
            @keyup.enter="load" @clear="load">
            <template #prefix><el-icon><Search /></el-icon></template>
          </el-input>
        </template>
        <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
      </div>
      <div v-if="auth.isAdmin && (filters.status || filters.category || filters.semester || filters.keyword)"
        class="toolbar" style="margin-bottom: 0">
        <span class="text-soft hint">筛选后 {{ total }} 条 · 条件只作用于留言本身</span>
        <el-button link type="primary" @click="resetFilters">清空筛选</el-button>
      </div>
    </div>

    <!-- ============ 教师：发表留言 ============ -->
    <div v-if="canPost" class="panel block">
      <div class="sub-title">我要留言</div>
      <div class="toolbar" style="margin-bottom: 8px">
        <el-radio-group v-model="form.category" size="small">
          <el-radio-button v-for="c in categories" :key="c" :value="c">{{ c }}</el-radio-button>
        </el-radio-group>
        <el-select v-model="form.semester" class="ctrl" placeholder="相关学期" @change="markSeen">
          <el-option v-for="s in semesters" :key="s" :label="s" :value="s" />
        </el-select>
        <el-select v-model="form.class_form" class="ctrl-sm" placeholder="相关班型" clearable>
          <el-option v-for="f in CLASS_FORMS" :key="f" :label="f" :value="f" />
        </el-select>
      </div>
      <el-input v-model="form.content" type="textarea" :rows="3" maxlength="2000" show-word-limit
        placeholder="例如：希望减少晚上第 7 节课，通勤不便；或集中班教室尽量安排在有空调的楼栋。" />
      <div class="toolbar" style="margin: 10px 0 0">
        <el-button type="primary" :loading="posting" :disabled="!form.content.trim()" @click="submit">
          提交留言
        </el-button>
        <span class="text-soft hint">留言提交后由教务老师处理，回复会显示在下方列表里。</span>
      </div>
    </div>

    <!-- ============ 留言列表 ============ -->
    <div v-loading="loading" class="panel block">
      <div class="sub-title">
        {{ auth.isTeacher ? '我的留言与回复' : `全部留言（${total}）` }}
        <span v-if="auth.isTeacher && unread > 0" class="unread-chip">{{ unread }} 条新回复</span>
      </div>

      <el-empty v-if="!loading && !items.length" :description="emptyText" />

      <div v-for="m in items" :key="m.id" class="msg" :class="{ 'is-new': isReplyNew(m) }">
        <div class="msg-head">
          <el-tag size="small" :type="m.category === '要求' ? 'danger' : 'primary'" effect="plain">
            {{ m.category }}
          </el-tag>
          <el-tag size="small" :type="statusTag(m.status)" effect="dark">{{ m.status_label }}</el-tag>
          <span v-if="!auth.isTeacher" class="who">
            {{ m.author_name || m.author_user }}
            <span class="text-soft">（{{ m.author_user }}）</span>
          </span>
          <span v-if="m.semester" class="text-soft ctx">{{ m.semester }}</span>
          <span v-if="m.class_form" class="text-soft ctx">{{ m.class_form }}</span>
          <span class="text-soft time">{{ fmt(m.created_at) }}</span>
          <div class="grow" />
          <el-button v-if="auth.isAdmin" link type="primary" @click="toggleReply(m)">
            {{ replyOpen[m.id] ? '收起回复' : (m.reply_count ? '继续回复' : '回复') }}
          </el-button>
          <el-button link type="danger" @click="remove(m)">
            {{ auth.isAdmin ? '删除' : '撤回' }}
          </el-button>
        </div>

        <div class="msg-body">{{ m.content }}</div>

        <!-- 管理员视角的状态操作 -->
        <div v-if="auth.isAdmin && m.status !== 'closed'" class="msg-foot">
          <el-button link type="success" size="small" :disabled="m.status === 'replied'" @click="setStatus(m, 'replied')">
            标记已回复
          </el-button>
          <el-button link type="info" size="small" @click="setStatus(m, 'closed')">结案</el-button>
        </div>
        <div v-else-if="auth.isAdmin && m.status === 'closed'" class="msg-foot">
          <el-button link type="warning" size="small" @click="setStatus(m, m.reply_count ? 'replied' : 'open')">
            重新打开
          </el-button>
        </div>

        <!-- 已有回复 -->
        <div v-for="r in m.replies" :key="r.id" class="reply">
          <div class="reply-head">
            <el-icon><Service /></el-icon>
            <span>管理员 {{ r.author_name || r.author_user }}</span>
            <span class="text-soft time">{{ fmt(r.created_at) }}</span>
          </div>
          <div class="reply-body">{{ r.content }}</div>
        </div>

        <!-- 回复输入框 -->
        <div v-if="auth.isAdmin && replyOpen[m.id]" class="reply-box">
          <el-input v-model="replyDraft[m.id]" type="textarea" :rows="2" maxlength="2000" show-word-limit
            placeholder="填写处理意见或答复，教师端只会看到这条留言及其回复。" />
          <div style="margin-top: 8px">
            <el-button size="small" @click="toggleReply(m)">取消</el-button>
            <el-button size="small" type="primary" :loading="replying === m.id"
              :disabled="!(replyDraft[m.id] || '').trim()" @click="sendReply(m)">发送回复</el-button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
/**
 * 课表留言板。
 * 教师：发表「要求 / 意见」，列表只包含本人留言及其管理员回复（可见性由后端强制）；
 * 管理员：查看全部留言（可按学期 / 类型 / 状态 / 关键词筛选），回复、结案、删除。
 * 入口在「我的课表」工具条，也可从侧边菜单直接进入。
 */
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh, Search, Service } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { api } from '@/api'
import { CONCENTRATED_FORM, WEEKEND_FORM } from '@/utils/schedule'

const CLASS_FORMS = ['全日制', WEEKEND_FORM, CONCENTRATED_FORM]

const auth = useAuthStore()

const loading = ref(false)
const posting = ref(false)
const replying = ref(0)
const items = ref([])
const total = ref(0)
const waiting = ref(0)
const categories = ref(['要求', '意见', '其他'])
const statusPairs = [['open', '待回复'], ['replied', '已回复'], ['closed', '已结案']]

const semesters = ref([])
const filters = ref({ semester: '', category: '', status: '', keyword: '' })
const form = ref({ content: '', category: '意见', semester: '', class_form: '' })

const replyOpen = ref({})
const replyDraft = ref({})

/** 只读账号不开放发言；管理员用回复，不用留言 */
const canPost = computed(() => auth.isTeacher)

const emptyText = computed(() =>
  auth.isTeacher ? '还没有留言，可在上方提交排课要求或意见' : '暂无留言'
)

function statusTag(status) {
  return { open: 'warning', replied: 'success', closed: 'info' }[status] || 'info'
}

function fmt(value) {
  if (!value) return ''
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return String(value)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** 「新回复」标记：与本地已读时间比较，进入页面即刷新已读点 */
const seenKey = computed(() => `board_seen_${auth.user?.username || 'anon'}`)
const seenAt = ref(Number(localStorage.getItem(seenKey.value) || 0))
const unread = computed(() => items.value.filter((m) => m.replied_at && new Date(m.replied_at).getTime() > seenAt.value).length)
function isReplyNew(m) {
  return !!m.replied_at && new Date(m.replied_at).getTime() > seenAt.value
}
function markSeen() {
  const now = Date.now()
  localStorage.setItem(seenKey.value, String(now))
  seenAt.value = now
}

async function loadSemesters() {
  try {
    const res = await api.schedSemesters()
    semesters.value = res.items || []
    const cur = res.current || semesters.value[0] || ''
    if (!form.value.semester) form.value.semester = cur
  } catch {
    semesters.value = []
  }
}

async function load() {
  loading.value = true
  try {
    const res = await api.boardList({
      semester: filters.value.semester || '',
      category: filters.value.category || '',
      status: filters.value.status || '',
      keyword: (filters.value.keyword || '').trim()
    })
    items.value = res.items || []
    total.value = res.total || 0
    waiting.value = res.waiting || 0
    if (res.categories?.length) categories.value = res.categories
    if (auth.isTeacher) markSeen()
  } catch (e) {
    ElMessage.error(e.message || '留言加载失败')
  } finally {
    loading.value = false
  }
}

function resetFilters() {
  filters.value = { semester: '', category: '', status: '', keyword: '' }
  load()
}

async function submit() {
  const content = form.value.content.trim()
  if (!content) return ElMessage.warning('请填写留言内容')
  posting.value = true
  try {
    await api.boardCreate({
      content,
      category: form.value.category,
      semester: form.value.semester,
      class_form: form.value.class_form || ''
    })
    form.value.content = ''
    ElMessage.success('已提交，教务老师回复后会显示在这里')
    await load()
  } catch (e) {
    ElMessage.error(e.message || '提交失败')
  } finally {
    posting.value = false
  }
}

function toggleReply(m) {
  replyOpen.value = { ...replyOpen.value, [m.id]: !replyOpen.value[m.id] }
}

async function sendReply(m) {
  const content = (replyDraft.value[m.id] || '').trim()
  if (!content) return ElMessage.warning('请填写回复内容')
  replying.value = m.id
  try {
    await api.boardReply(m.id, content)
    replyDraft.value = { ...replyDraft.value, [m.id]: '' }
    replyOpen.value = { ...replyOpen.value, [m.id]: false }
    ElMessage.success('回复已发送')
    // 重新拉取：状态标签与「待回复」数量一起更新
    await load()
  } catch (e) {
    ElMessage.error(e.message || '回复失败')
  } finally {
    replying.value = 0
  }
}

async function setStatus(m, status) {
  try {
    await api.boardStatus(m.id, status)
    ElMessage.success(status === 'closed' ? '已结案' : '状态已更新')
    await load()
  } catch (e) {
    ElMessage.error(e.message || '操作失败')
  }
}

async function remove(m) {
  const isMine = !auth.isAdmin
  try {
    await ElMessageBox.confirm(
      isMine ? '撤回后该留言将不再显示，确认撤回？' : '删除该留言及其全部回复，确认删除？',
      isMine ? '撤回留言' : '删除留言',
      { type: 'warning', confirmButtonText: isMine ? '撤回' : '删除' }
    )
  } catch {
    return
  }
  try {
    await api.boardRemove(m.id)
    ElMessage.success(isMine ? '已撤回' : '已删除')
    await load()
  } catch (e) {
    ElMessage.error(e.message || '操作失败')
  }
}

onMounted(async () => {
  await loadSemesters()
  await load()
})
</script>

<style scoped>
.board {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.panel-title { font-size: 16px; font-weight: 600; margin-right: 6px; }
/* ctrl 走全局 .ctrl（200px）；ctrl-sm 是本页特有的窄筛选（130px） */
.ctrl-sm { width: 130px; }
.sub-title { font-size: 14px; font-weight: 600; margin-bottom: 10px; }
.unread-chip {
  margin-left: 8px;
  padding: 1px 8px;
  border-radius: 10px;
  background: #f56c6c;
  color: #fff;
  font-size: 11px;
  font-weight: 500;
}

/* ---- 留言卡片 ---- */
.msg {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 14px;
  background: #fff;
}
.msg + .msg { margin-top: 12px; }
.msg.is-new { border-color: var(--el-color-primary-light-5); box-shadow: 0 0 0 2px rgba(0, 54, 144, 0.1); }
.msg-head { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.msg-head .who { font-size: 13px; font-weight: 600; }
.msg-head .ctx,
.msg-head .time { font-size: 12px; }
.msg-head .grow { flex: 1; }
.msg-body {
  margin-top: 8px;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}
.msg-foot { margin-top: 6px; display: flex; gap: 4px; }

/* ---- 回复 ---- */
.reply {
  margin-top: 10px;
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--brand-softer);
  border-left: 3px solid var(--brand);
}
.reply-head {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
  color: var(--brand-600);
}
.reply-body { margin-top: 4px; font-size: 13px; line-height: 1.6; white-space: pre-wrap; }
.reply-box { margin-top: 10px; }

/* ---------- 移动端：筛选弹性宽、留言卡片收紧间距 ---------- */
@media (max-width: 768px) {
  .board { gap: 10px; }
  .ctrl-sm { flex: 1 1 120px; width: auto; min-width: 0; }
  .msg { padding: 10px 12px; }
  .msg + .msg { margin-top: 10px; }
  .msg-head { gap: 6px; }
  .reply { padding: 8px 10px; }
}
</style>
