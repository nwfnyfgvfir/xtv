<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import TvMark from '@/components/TvMark.vue'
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
  <div class="auditorium login-page">
    <div class="login-theme"><ThemeSwitcher compact :show-settings-link="false" /></div>
    <TvMark class="login-mark" />
    <h1>登录</h1>
    <p>{{ authEnabled ? '输入管理员密码，进入私人放映厅。' : '当前未设置管理员密码，可直接进入。' }}</p>
    <el-form @submit.prevent="onSubmit">
      <el-input
        v-model="password"
        type="password"
        autocomplete="current-password"
        show-password
        size="large"
        aria-label="管理员密码"
        placeholder="管理员密码"
      />
      <el-button :loading="loading" class="submit" native-type="submit">进入</el-button>
    </el-form>
  </div>
</template>

<style scoped>
.login-page {
  padding-bottom: 27svh;
  background-image: linear-gradient(#0002 35%, #0009), url('../assets/auditorium.jpg');
}
.login-theme {
  position: absolute;
  top: 20px;
  right: var(--gutter);
  text-align: left;
  color: var(--text);
  z-index: var(--z-sticky);
}
.login-mark {
  margin-bottom: 24px;
}
.login-page h1 {
  font-size: 32px;
}
.login-page p {
  margin: 10px 0 24px;
  font-size: 14px;
}
.el-form {
  width: min(342px, 100%);
  display: grid;
  gap: 14px;
}
.el-form :deep(.el-input__wrapper) {
  border-radius: var(--radius-full);
  min-height: 50px;
  padding-inline: 22px;
  background: rgb(40 40 44 / 86%) !important;
}
.el-form :deep(input) {
  color: white;
  font-size: 16px;
}
.el-form :deep(input::placeholder) {
  color: #b4b4ba;
}
.el-button.submit {
  width: 100%;
  min-height: 50px;
  border-radius: var(--radius-full);
  color: #101014;
  background: white;
  border: 0;
  font-size: 16px;
  font-weight: 600;
}
.el-button.submit:hover {
  background: #dedee1;
}
</style>
