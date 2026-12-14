<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import ThemeSwitcher from '@/components/ThemeSwitcher.vue'
import { useAuth } from '@/composables/useAuth'
import { safeRedirectPath } from '@/router'
import { getErrorMessage } from '@/utils/errors'

const password = ref('')
const loading = ref(false)
const { login, authEnabled } = useAuth()
const router = useRouter()
const route = useRoute()

async function onSubmit() {
  loading.value = true
  try {
    await login(password.value)
    ElMessage.success('登录成功')
    await router.replace(safeRedirectPath(route.query.redirect))
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '密码错误或登录失败'))
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <div class="login-theme">
      <ThemeSwitcher :show-settings-link="false" />
    </div>
    <div class="card">
      <div class="brand">
        <span class="brand-mark">tv<span>·</span></span>
        <span class="brand-divider" aria-hidden="true" />
        <span class="brand-sub">私人影音库<small>YOUR PRIVATE COLLECTION</small></span>
      </div>
      <h1 class="login-title">登录</h1>
      <p class="muted login-hint">
        {{ authEnabled ? '输入管理员密码以继续' : '当前未配置 ADMIN_PASSWORD，开发模式可直接进入' }}
      </p>
      <el-form @submit.prevent="onSubmit">
        <el-form-item>
          <el-input
            v-model="password"
            type="password"
            show-password
            size="large"
            placeholder="管理员密码"
            @keyup.enter="onSubmit"
          />
        </el-form-item>
        <el-button type="primary" size="large" :loading="loading" class="submit" @click="onSubmit">
          进入
        </el-button>
      </el-form>
    </div>
  </div>
</template>

<style scoped>
.login-page {
  position: relative;
  display: flex;
  justify-content: center;
  align-items: center;
  min-height: 100dvh;
  padding: var(--space-6) var(--gutter);
}
.login-theme {
  position: fixed;
  top: 20px;
  right: 20px;
  z-index: var(--z-sticky);
}
.card {
  position: relative;
  overflow: hidden;
  width: min(410px, 100%);
  padding: var(--space-10) var(--space-8) var(--space-8);
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-lg);
}
.card::before {
  content: '';
  position: absolute;
  inset: 0 0 auto;
  height: 3px;
  background: linear-gradient(90deg, var(--accent), color-mix(in oklab, var(--accent) 30%, transparent));
}
.brand {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: var(--space-8);
}
.brand-mark {
  font-family: var(--font-display);
  font-size: 38px;
  font-weight: 700;
  line-height: 1;
  letter-spacing: -0.07em;
  color: var(--text);
}
.brand-mark > span {
  color: var(--accent);
}
.brand-divider {
  width: 1px;
  height: 24px;
  background: var(--border-strong);
}
.brand-sub {
  font-size: var(--text-sm);
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--text-soft);
}
.brand-sub small {
  display: block;
  margin-top: 3px;
  font-size: 7px;
  font-weight: 500;
  letter-spacing: 0.12em;
  color: var(--faint);
}
.login-title {
  margin: 0;
  font-family: var(--font-display);
  font-size: var(--text-xl);
  font-weight: 600;
  letter-spacing: var(--tracking-tight);
  color: var(--text);
}
.login-hint {
  margin: var(--space-2) 0 var(--space-6);
  font-size: var(--text-sm);
}
.submit {
  width: 100%;
}
</style>
