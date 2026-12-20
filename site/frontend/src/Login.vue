<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Grid, Lock, User } from '@element-plus/icons-vue'
import { errorMessage, login } from './api'

const route = useRoute()
const router = useRouter()
const identifier = ref('')
const password = ref('')
const remember = ref(false)
const saving = ref(false)
const failure = ref('')

async function submit() {
  saving.value = true
  failure.value = ''
  try {
    await login(identifier.value, password.value, remember.value)
    const next = route.query.next
    await router.replace(typeof next === 'string' && next.startsWith('/') && !next.startsWith('//') ? next : '/home')
  } catch (error) {
    failure.value = errorMessage(error)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <main class="login-page">
    <section class="login-panel">
      <div class="brand"><span class="brand-mark"><el-icon><Grid /></el-icon></span><span>IT 服务台</span></div>
      <h1>登录工作台</h1>
      <form class="login-form" @submit.prevent="submit">
        <label for="login-account">账号</label>
        <el-input id="login-account" v-model="identifier" :prefix-icon="User" placeholder="邮箱、手机号或 External ID" autocomplete="username" required />
        <label for="login-password">密码</label>
        <el-input id="login-password" v-model="password" :prefix-icon="Lock" type="password" autocomplete="current-password" show-password required />
        <el-checkbox v-model="remember">保持登录</el-checkbox>
        <el-alert v-if="failure" :title="failure" type="error" :closable="false" show-icon />
        <el-button native-type="submit" type="primary" size="large" :loading="saving">登录</el-button>
        <RouterLink to="/forgot-password" class="text-link">忘记密码</RouterLink>
      </form>
    </section>
  </main>
</template>
