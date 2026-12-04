<template>
  <div class="login">
    <!-- 背景：首页风景图（宽窄屏共用同一图片，按容器裁切） -->
    <div class="login__bg" aria-hidden="true"></div>
    <div class="login__veil" aria-hidden="true"></div>

    <div class="login__shell">
      <!-- 顶栏：系统名称与功能概述 -->
      <header class="login__bar">
        <div class="school">
          <span class="school__mark" aria-hidden="true">教</span>
          <span class="school__name">教务排课系统</span>
        </div>
        <div class="motto">
          <span class="motto__cn">教务管理</span>
        </div>
      </header>

      <main class="login__main">
        <!-- 左侧：只保留系统名，教师和管理员看到的是同一句话，不解释流程 -->
        <section class="pitch">
          <h1 class="pitch__title">
            <span class="pitch__abbr">Academic Affairs</span>
            <span class="pitch__name">Scheduling System</span>
          </h1>
        </section>

        <!-- 右侧：登录面板 -->
        <section class="panel">
          <h2 class="panel__title">登录</h2>
          <p class="panel__sub">如忘记账号或无法登录，请联系排课管理员。</p>

          <!-- 不预填任何账号；name + autocomplete 让浏览器/密码管理器识别并保存凭据 -->
          <form class="form" @submit.prevent="submit" @keyup.enter="submit">
            <label class="field">
              <span class="field__label">账号</span>
              <el-input
                v-model="form.username"
                name="username"
                size="large"
                placeholder="请输入用户名"
                autocomplete="username"
                :prefix-icon="'User'"
              />
            </label>
            <label class="field">
              <span class="field__label">密码</span>
              <el-input
                v-model="form.password"
                name="password"
                size="large"
                type="password"
                show-password
                placeholder="请输入密码"
                autocomplete="current-password"
                :prefix-icon="'Lock'"
              />
            </label>

            <p v-if="error" class="form__error" role="alert">{{ error }}</p>

            <el-button type="primary" size="large" class="form__submit" :loading="loading" native-type="submit">
              {{ loading ? '正在登录' : '登录' }}
            </el-button>
          </form>
        </section>
      </main>

      <footer class="login__foot">
        <span>内部系统，仅限授权人员访问</span>
      </footer>
    </div>
  </div>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()

// 账号密码一律留空，交给浏览器自动填充/保存（不再按环境变量预填演示账号）
const form = reactive({ username: '', password: '' })
const loading = ref(false)
const error = ref('')

// 三类授课形式的说明文字与课表网格装饰都已下线：登录页对教师和管理员是同一张脸，不解释业务流程

async function submit() {
  if (loading.value) return
  const username = form.username.trim()
  const password = form.password
  if (!username) {
    error.value = '请输入用户名。'
    return
  }
  if (!password) {
    error.value = '请输入密码。'
    return
  }

  error.value = ''
  loading.value = true
  try {
    form.username = username
    await auth.login(username, password)
    // 只接受站内路径，避免 ?redirect=//example.com 把用户带出系统
    const back = String(route.query.redirect || '')
    router.replace(back.startsWith('/') && !back.startsWith('//') ? back : '/')
  } catch (e) {
    // 后端凭据错误返回 400 +「用户名或密码错误」，这里换成可执行的下一步
    error.value = /用户名或密码/.test(e.message || '')
      ? '用户名或密码不正确，请检查后重试。'
      : e.message || '登录失败，请稍后重试。'
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
/* ---------- 设计令牌（品牌色与课表色块） ---------- */
.login {
  --brand-blue: #003690;
  --blue: #3b6ef5;
  --blue-soft: #a9c4ff;
  --navy: #04122b;
  --ink: #eaf1ff;
  --ink-soft: rgba(206, 222, 255, 0.66);
  --ink-faint: rgba(206, 222, 255, 0.42);
  --line: rgba(255, 255, 255, 0.14);
  --danger: #ffb1a8;
  --font-serif: 'Songti SC', 'STSong', 'STZhongsong', 'SimSun', 'Source Han Serif SC', serif;
  --font-sans: 'PingFang SC', 'Microsoft YaHei', 'Helvetica Neue', Arial, sans-serif;
  --font-mono: 'SF Mono', Consolas, Menlo, monospace;

  position: relative;
  min-height: 100vh;
  min-height: 100dvh;
  overflow: hidden;
  color: var(--ink);
  font-family: var(--font-sans);
}

/* ---------- 背景层 ---------- */
/* 绝对定位铺满 .login：内容比视口高时照片跟着一起长，不会留出黑边 */
.login__bg {
  position: absolute;
  inset: 0;
  background-image: url('../assets/login-campus.jpg');
  background-size: cover;
  background-position: 50% 48%;
  animation: bg-drift 54s ease-in-out infinite alternate;
  will-change: transform;
}

/* 只剩大标题需要托底，暗角整体调亮，让天空和楼体透出来 */
.login__veil {
  position: absolute;
  inset: 0;
  background:
    linear-gradient(100deg, rgba(3, 12, 28, 0.74) 0%, rgba(4, 18, 43, 0.52) 34%, rgba(4, 18, 43, 0.14) 58%, rgba(4, 18, 43, 0.34) 100%),
    linear-gradient(180deg, rgba(3, 12, 28, 0.42) 0%, rgba(3, 12, 28, 0) 26%, rgba(2, 9, 22, 0) 72%, rgba(2, 9, 22, 0.4) 100%);
}

@keyframes bg-drift {
  from {
    transform: scale(1.05);
  }
  to {
    transform: scale(1.13) translate3d(-1.4%, -1%, 0);
  }
}

/* ---------- 骨架 ---------- */
.login__shell {
  position: relative;
  z-index: 1;
  min-height: inherit;
  display: grid;
  grid-template-rows: auto 1fr auto;
  gap: 34px;
  max-width: 1380px;
  margin: 0 auto;
  padding: 34px clamp(24px, 4.4vw, 72px) 26px;
}

/* ---------- 顶栏 ---------- */
.login__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  animation: rise 0.7s cubic-bezier(0.2, 0.7, 0.3, 1) both;
}

.school {
  display: flex;
  align-items: center;
  gap: 14px;
  min-width: 0;
}

.school__mark {
  width: 46px;
  height: 46px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 12px;
  background: var(--brand-blue);
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.22);
  font-family: var(--font-serif);
  font-size: 26px;
  color: #fff;
}

.school__name {
  font-family: var(--font-serif);
  font-size: clamp(24px, 2.1vw, 30px);
  font-weight: 600;
  letter-spacing: 0.2em;
  white-space: nowrap;
  text-shadow: 0 2px 16px rgba(2, 9, 22, 0.5);
}

.motto {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  line-height: 1.3;
}

.motto__cn {
  font-family: var(--font-serif);
  font-size: 24px;
  letter-spacing: 0.34em;
  text-indent: 0.34em;
  color: #fff;
  text-shadow: 0 2px 16px rgba(2, 9, 22, 0.5);
}

/* ---------- 主体 ---------- */
.login__main {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 452px;
  align-items: center;
  gap: clamp(36px, 5vw, 84px);
}

.pitch__title {
  flex-wrap: wrap;
  display: flex;
  align-items: baseline;
  gap: clamp(14px, 1.8vw, 24px);
  margin: 0;
  animation: rise 0.7s 0.12s cubic-bezier(0.2, 0.7, 0.3, 1) both;
}

.pitch__abbr {
  font-family: var(--font-serif);
  font-size: clamp(32px, 3.4vw, 48px);
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--blue-soft);
  text-shadow: 0 3px 20px rgba(2, 9, 22, 0.75);
}

.pitch__name {
  font-size: clamp(38px, 5vw, 72px);
  font-weight: 700;
  letter-spacing: 0.03em;
  line-height: 1.04;
  color: #fff;
  text-shadow: 0 6px 32px rgba(2, 9, 22, 0.6);
}

/* ---------- 登录面板 ---------- */
.panel {
  padding: 36px 36px 38px;
  border-radius: 18px;
  background: rgba(4, 16, 38, 0.8);
  border: 1px solid var(--line);
  box-shadow: 0 30px 70px rgba(0, 8, 24, 0.45);
  animation: rise 0.7s 0.1s cubic-bezier(0.2, 0.7, 0.3, 1) both;
}

.panel__title {
  margin: 0 0 10px;
  font-size: 28px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: #fff;
}

.panel__sub {
  margin: 0 0 28px;
  font-size: 14.5px;
  line-height: 1.7;
  color: var(--ink-soft);
}

/* ---------- 表单 ---------- */
.form {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.field__label {
  font-size: 14px;
  letter-spacing: 0.12em;
  color: var(--ink-soft);
}

.form :deep(.el-input__wrapper) {
  padding: 8px 15px;
  background: rgba(255, 255, 255, 0.06);
  border-radius: 11px;
  box-shadow: inset 0 0 0 1px var(--line);
  transition: background 0.18s, box-shadow 0.18s;
}

.form :deep(.el-input__wrapper:hover) {
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.28);
}

.form :deep(.el-input__wrapper.is-focus) {
  background: rgba(255, 255, 255, 0.09);
  box-shadow: inset 0 0 0 1px var(--blue), 0 0 0 3px rgba(59, 110, 245, 0.24);
}

.form :deep(.el-input__inner) {
  color: var(--ink);
  font-size: 17px;
}

.form :deep(.el-input__inner::placeholder) {
  color: var(--ink-faint);
  font-size: 15.5px;
}

.form :deep(.el-input__prefix),
.form :deep(.el-input__suffix) {
  color: rgba(206, 222, 255, 0.55);
  font-size: 16px;
}

.form__error {
  margin: -4px 0 0;
  padding-left: 2px;
  font-size: 14px;
  line-height: 1.6;
  color: var(--danger);
}

.form__submit {
  width: 100%;
  height: 54px;
  margin-top: 8px;
  font-size: 18px;
  font-weight: 600;
  letter-spacing: 0.18em;
  border: none;
  border-radius: 11px;
  background: var(--blue);
  transition: background 0.18s, transform 0.18s;
}

.form__submit:hover {
  background: #4d7cf7;
}

.form__submit:active {
  transform: translateY(1px);
}

/* ---------- 页脚（靠右，与登录卡同侧） ---------- */
.login__foot {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 12px;
  font-size: 14px;
  letter-spacing: 0.05em;
  color: var(--ink-soft);
  text-shadow: 0 2px 14px rgba(2, 9, 22, 0.7);
}

@keyframes rise {
  from {
    opacity: 0;
    transform: translateY(14px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

/* ---------- 窄屏 ---------- */
@media (max-width: 1080px) {
  .login__main {
    grid-template-columns: minmax(0, 1fr);
    align-content: center;
    gap: 34px;
  }

  .panel {
    max-width: 540px;
  }

  /* 文字纵向排布后会压在明亮的楼体上，整片压深保证可读 */
  .login__veil {
    background: linear-gradient(180deg, rgba(3, 12, 28, 0.74) 0%, rgba(4, 18, 43, 0.56) 45%, rgba(2, 9, 22, 0.76) 100%);
  }
}

@media (max-width: 760px) {
  .login__bg {
    background-position: 50% 42%;
  }

  .login__shell {
    padding: 24px 20px 18px;
    gap: 22px;
  }

  .school {
    gap: 10px;
  }

  .school__mark {
    width: 38px;
    height: 38px;
    border-radius: 10px;
    font-size: 21px;
  }

  .school__name {
    font-size: 20px;
    letter-spacing: 0.12em;
  }

  .motto__cn {
    font-size: 19px;
  }

  .pitch__title {
    gap: 14px;
  }

  .panel {
    padding: 26px 22px 28px;
  }

  .panel__title {
    font-size: 24px;
  }

  .panel__sub {
    margin-bottom: 22px;
    font-size: 13.5px;
  }

  .form :deep(.el-input__inner) {
    font-size: 16px;
  }

  .form__submit {
    height: 50px;
    font-size: 17px;
  }

  .login__foot {
    font-size: 13px;
  }
}

/* ---------- 动效降级 ---------- */
@media (prefers-reduced-motion: reduce) {
  .login__bg,
  .login__bar,
  .pitch__title,
  .panel {
    animation: none;
  }
}

/* 焦点可见：输入框用 wrapper 的蓝色描边+光环，按钮单独给 outline */
.form :deep(.el-input__inner:focus-visible) {
  outline: none;
}

.form__submit:focus-visible {
  outline: 2px solid var(--blue-soft);
  outline-offset: 2px;
}
</style>
