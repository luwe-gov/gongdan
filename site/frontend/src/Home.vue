<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight, CircleCheck, Clock, FolderOpened, List, Plus, Tickets } from '@element-plus/icons-vue'
import { api, errorMessage } from './api'
import StatusTag from './StatusTag.vue'
import { dateTime } from './format'
import type { DailyCount, TicketList } from './types'

const router = useRouter()
const list = ref<TicketList>()
const trend = ref<DailyCount[]>([])
const loading = ref(true)
const error = ref('')
const cards = [
  { key: 'all', label: '全部工单', icon: Tickets, color: 'blue' },
  { key: 'unassigned', label: '待分配', icon: FolderOpened, color: 'orange' },
  { key: 'assigned_to_me', label: '待接单', icon: List, color: 'blue' },
  { key: 'active', label: '进行中', icon: Clock, color: 'green' },
  { key: 'paused', label: '暂停', icon: Clock, color: 'purple' },
  { key: 'finished', label: '已完毕', icon: CircleCheck, color: 'green' },
]
const scale = computed(() => Math.max(1, ...trend.value.flatMap(day => [day.created, day.finished])))

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [tickets, counts] = await Promise.all([
      api<TicketList>('/tickets?size=5'),
      api<DailyCount[]>('/reports/home'),
    ])
    list.value = tickets
    trend.value = counts
  } catch (failure) {
    error.value = errorMessage(failure)
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page" v-loading="loading">
    <header class="page-heading">
      <h1>工作台</h1>
      <el-button type="primary" :icon="Plus" @click="router.push('/tickets/new')">新建工单</el-button>
    </header>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon><el-button link type="primary" @click="load">重试</el-button></el-alert>
    <div v-if="list" class="metrics">
      <RouterLink v-for="card in cards" :key="card.key" class="metric panel" :to="{ name: 'tickets', query: { view: card.key } }">
        <div class="metric-label"><span :class="'metric-icon ' + card.color"><el-icon><component :is="card.icon" /></el-icon></span>{{ card.label }}</div>
        <strong>{{ list.views[card.key] ?? 0 }}</strong>
      </RouterLink>
    </div>
    <div v-if="list" class="dashboard-layout">
      <section class="panel dashboard-panel">
        <header class="panel-title"><h2>最近工单</h2><RouterLink to="/tickets" class="text-link">查看全部 <el-icon><ArrowRight /></el-icon></RouterLink></header>
        <div v-if="list.results.length" class="recent-list">
          <RouterLink v-for="ticket in list.results" :key="ticket.number" :to="'/tickets/' + ticket.number" class="recent-row">
            <div class="recent-summary"><strong>{{ ticket.title }}</strong><small>{{ ticket.number }} · {{ dateTime(ticket.created_at) }}</small></div>
            <StatusTag :status="ticket.status" :label="ticket.status_name" />
          </RouterLink>
        </div>
        <el-empty v-else description="暂无工单" :image-size="72" />
      </section>
      <section class="panel dashboard-panel">
        <header class="panel-title"><h2>近 7 天工单走势</h2></header>
        <div class="chart-legend"><span><i></i>新建</span><span><i></i>完毕</span></div>
        <div class="chart" role="list" aria-label="各日新建及完毕工单数">
          <div v-for="day in trend" :key="day.date" class="chart-day" role="listitem" :aria-label="day.date + ' 新建 ' + day.created + ' 完毕 ' + day.finished">
            <div class="chart-bars" :title="'新建 ' + day.created + ' · 完毕 ' + day.finished">
              <div class="bar created" :style="{ height: day.created / scale * 100 + '%' }"><span v-if="day.created">{{ day.created }}</span></div>
              <div class="bar finished" :style="{ height: day.finished / scale * 100 + '%' }"><span v-if="day.finished">{{ day.finished }}</span></div>
            </div>
            <small>{{ day.date.slice(5).replace('-', '/') }}</small>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>
