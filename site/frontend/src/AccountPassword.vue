<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { errorMessage, logout, post } from './api'

const route = useRoute()
const router = useRouter()
const mode = computed(() => String(route.name))
const email = ref('')
const oldPassword = ref('')
const password = ref('')
const confirm = ref('')
const busy = ref(false)
const failure = ref('')
const feedback = ref('')

async function submit() {
  failure.value = ''
  if (mode.value !== 'forgot' && password.value !== confirm.value) {
    failure.value = '两次输入的密码不一致'
    return
  }
  busy.value = true
  try {
    if (mode.value === 'forgot') {
      await post('/auth/forgot-password', { email: email.value })
      feedback.value = '如邮箱对应的账号可用且已配置邮件服务，系统将发送重置链接。'
    } else if (mode.value === 'reset') {
      await post('/auth/reset-password', { uid: route.query.uid, token: route.query.token, password: password.value })
      feedback.value = '密码已重置，请返回登录。'
    } else {
      await post('/auth/change-password', { current: oldPassword.value, password: password.value })
      logout()
      await router.replace('/login')
    }
    oldPassword.value = password.value = confirm.value = ''
  } catch (error) { failure.value = errorMessage(error) }
  finally { busy.value = false }
}
</script>

<template>
  <div :class="mode === 'change-password' ? 'page' : 'login-page'">
    <section class="login-panel">
      <h1>{{ mode === 'forgot' ? '找回密码' : mode === 'reset' ? '重置密码' : '修改密码' }}</h1>
      <form class="login-form" @submit.prevent="submit">
        <template v-if="mode === 'forgot'">
          <label for="reset-email">邮箱</label><el-input id="reset-email" v-model="email" type="email" autocomplete="email" required />
        </template>
        <template v-else>
          <template v-if="mode === 'change-password'">
            <label for="password-current">当前密码</label><el-input id="password-current" v-model="oldPassword" type="password" autocomplete="current-password" required />
          </template>
          <label for="password-new">新密码</label><el-input id="password-new" v-model="password" type="password" autocomplete="new-password" required />
          <label for="password-repeat">确认新密码</label><el-input id="password-repeat" v-model="confirm" type="password" autocomplete="new-password" required />
        </template>
        <el-alert v-if="failure || feedback" :title="failure || feedback" :type="failure ? 'error' : 'success'" :closable="false" show-icon />
        <el-button native-type="submit" type="primary" :loading="busy">{{ mode === 'forgot' ? '发送重置链接' : '保存密码' }}</el-button>
        <RouterLink v-if="mode !== 'change-password'" to="/login" class="text-link">返回登录</RouterLink>
      </form>
    </section>
  </div>
</template>
