<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowDown, Bell, Box, Close, DataAnalysis, Files, Grid, House, Message, OfficeBuilding, Plus, Setting, Tickets } from '@element-plus/icons-vue'
import { api, currentUser, loadProfile, logout } from './api'

const route = useRoute()
const router = useRouter()
const user = computed(currentUser)
const unread = ref(0)
const icons: Record<string, typeof House> = {
  '/home': House, '/tickets': Tickets, '/assets': Box, '/notifications': Bell,
  '/tickets/pending': Message, '/tickets/batch': Files, '/customers': OfficeBuilding,
  '/reports': DataAnalysis, '/imports': Files, '/settings': Setting,
}
const menus = computed(() => user.value?.menus ?? [{ route: '/home', label: '工作台' }, { route: '/tickets', label: '工单' }])
let poll: number | undefined

async function loadNotices() {
  try {
    unread.value = (await api<{ unread: number }>('/notifications')).unread
  } catch {
    unread.value = 0
  }
}

onMounted(() => {
  loadProfile().catch(() => undefined)
  loadNotices()
  poll = window.setInterval(loadNotices, 45000)
})
onUnmounted(() => window.clearInterval(poll))
const homeTab = { id: 'home', label: '工作台', path: '/home' }
const tabKey = 'gongdan.tabs'
type Tab = typeof homeTab
const tabs = ref<Tab[]>([homeTab, ...restoreTabs()])
const active = computed(() => route.name === 'ticket' ? String(route.params.number) : String(route.name))

function restoreTabs(): Tab[] {
  try {
    return JSON.parse(sessionStorage.getItem(tabKey) || '[]')
  } catch {
    return []
  }
}

watch(() => route.fullPath, () => {
  const label = typeof route.meta.label === 'string' ? route.meta.label : route.name === 'tickets' ? '工单列表' : route.name === 'create' ? '新建工单' : String(route.params.number)
  if (active.value === 'home') return
  const tab = tabs.value.find(item => item.id === active.value)
  if (tab) tab.path = route.fullPath
  else tabs.value.push({ id: active.value, label, path: route.fullPath })
}, { immediate: true })

watch(tabs, value => sessionStorage.setItem(tabKey, JSON.stringify(value.slice(1))), { deep: true })

function closeTab(index: number) {
  const tab = tabs.value[index]
  if (!tab || index === 0) return
  tabs.value.splice(index, 1)
  if (tab.id === active.value) router.push(tabs.value[index - 1]?.path || '/home')
}

function signOut() {
  logout()
  tabs.value = [homeTab]
  sessionStorage.removeItem(tabKey)
  router.replace('/login')
}
</script>

<template>
  <div class="shell">
    <aside class="sidebar" aria-label="主导航">
      <RouterLink to="/home" class="brand sidebar-brand">
        <span class="brand-mark"><el-icon><Grid /></el-icon></span>
        <span>IT 服务台</span>
      </RouterLink>
      <RouterLink v-if="user?.role !== 'warehouse'" to="/tickets/new" class="add-link"><el-icon><Plus /></el-icon> 添加</RouterLink>
      <nav>
        <RouterLink v-for="item in menus" :key="item.route" :to="item.route" :class="{ selected: route.path === item.route }">
          <el-icon><component :is="icons[item.route] || Grid" /></el-icon>{{ item.label }}
        </RouterLink>
      </nav>
    </aside>
    <div class="shell-body">
      <header class="topbar">
        <nav class="tabs" aria-label="打开的页面">
          <div v-for="(tab, index) in tabs" :key="tab.id" class="tab" :class="{ 'tab-selected': active === tab.id }">
            <RouterLink :to="tab.path" :aria-current="active === tab.id ? 'page' : undefined">{{ tab.label }}</RouterLink>
            <button v-if="index" type="button" class="tab-close" :aria-label="'关闭 ' + tab.label" @click="closeTab(index)"><el-icon><Close /></el-icon></button>
          </div>
        </nav>
        <div class="topbar-actions">
        <RouterLink class="notice-link" to="/notifications" aria-label="通知中心"><el-icon><Bell /></el-icon><span v-if="unread">{{ unread > 99 ? '99+' : unread }}</span></RouterLink>
        <el-dropdown trigger="click" @command="$event === 'logout' ? signOut() : router.push('/me/password')">
          <button type="button" class="profile" aria-label="账号菜单">
            <span class="avatar">{{ user?.name.charAt(0) }}</span>
            <span><strong>{{ user?.name }}</strong><small>{{ user?.role_name }}</small></span>
            <el-icon><ArrowDown /></el-icon>
          </button>
          <template #dropdown><el-dropdown-menu><el-dropdown-item command="password">修改密码</el-dropdown-item><el-dropdown-item command="logout">退出登录</el-dropdown-item></el-dropdown-menu></template>
        </el-dropdown>
        </div>
      </header>
      <main class="main"><RouterView /></main>
    </div>
  </div>
</template>
