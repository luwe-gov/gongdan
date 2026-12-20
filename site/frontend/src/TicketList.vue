<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Filter, Plus, RefreshRight, Search } from '@element-plus/icons-vue'
import { api, errorMessage } from './api'
import { dateTime, slaLabel, ticketViews } from './format'
import type { Options, TicketList } from './types'
import StatusTag from './StatusTag.vue'

const route = useRoute()
const router = useRouter()
const list = ref<TicketList>()
const statuses = ref<Record<string, string>>({})
const options = ref<Options>()
const advanced = ref(false)
const saveOpen = ref(false)
const columnOpen = ref(false)
const viewName = ref('')
const saved = ref<{ name: string; values: Record<string, string> }[]>([])
const columnChoices = [
  { key: 'number', label: '工单编号' }, { key: 'status', label: '状态' }, { key: 'title', label: '标题' },
  { key: 'store', label: '门店' }, { key: 'assignee', label: '处理人' }, { key: 'sla', label: '服务时限' },
  { key: 'created', label: '创建时间' },
]
const columns = ref(columnChoices.map(item => item.key))
const draftColumns = ref<string[]>([])
const selectors = reactive({ source: '', priority: '', zone: '', category: '', store: '', service: '', assignee: '' })
type FilterKey = keyof typeof selectors
const keys = Object.keys(selectors) as FilterKey[]
const selection = computed(() => Object.fromEntries([
  ['q', q.value.trim()], ['status', status.value], ...keys.map(key => [key, selectors[key]]),
].filter(([, value]) => value)))
const loading = ref(false)
const failure = ref('')
const view = computed(() => ticketViews.find(item => item.key === route.query.view) || ticketViews[0])
const page = computed(() => Math.max(1, Number(route.query.page) || 1))
const q = ref('')
const status = ref('')
let requestNumber = 0

function go(params: Record<string, string | number | undefined>) {
  router.push({
    name: 'tickets',
    query: {
      view: view.value.key === 'all' ? undefined : view.value.key,
      q: q.value.trim() || undefined,
      status: status.value || undefined,
      ...selection.value,
      ...params,
    },
  })
}

async function load() {
  const id = ++requestNumber
  loading.value = true
  failure.value = ''
  const params = new URLSearchParams({ view: view.value.key, page: String(page.value), ...selection.value })
  try {
    const result = await api<TicketList>('/tickets?' + params)
    if (requestNumber === id) list.value = result
  } catch (error) {
    if (requestNumber === id) failure.value = errorMessage(error)
  } finally {
    if (requestNumber === id) loading.value = false
  }
}

watch(() => route.fullPath, () => {
  if (route.name !== 'tickets') return
  q.value = typeof route.query.q === 'string' ? route.query.q : ''
  status.value = typeof route.query.status === 'string' ? route.query.status : ''
  for (const key of keys) selectors[key] = typeof route.query[key] === 'string' ? route.query[key] : ''
  load()
}, { immediate: true })

onMounted(async () => {
  try {
    const [values, preference] = await Promise.all([
      api<Options>('/options'), api<{ views: typeof saved.value; columns: string[] }>('/prefs/tickets'),
    ])
    options.value = values
    statuses.value = values.statuses
    saved.value = preference.views
    columns.value = preference.columns
  } catch (error) {
    if (!failure.value) failure.value = errorMessage(error)
  }
})
function applyView(values: Record<string, string>, key = 'all') {
  const cleared = Object.fromEntries(['q', 'status', ...keys].map(field => [field, undefined]))
  go({ ...cleared, ...values, view: key })
}

async function persist(views: typeof saved.value, fields: string[]) {
  try {
    await api('/prefs/tickets', { method: 'PUT', body: JSON.stringify({ views, columns: fields }) })
    saved.value = views
    columns.value = fields
    saveOpen.value = false
    columnOpen.value = false
  } catch (error) { failure.value = errorMessage(error) }
}

function keepView() {
  const name = viewName.value.trim()
  if (name) persist([...saved.value.filter(item => item.name !== name), { name, values: selection.value }], columns.value)
}
</script>

<template>
  <div class="page">
    <header class="page-heading">
      <h1>工单列表</h1>
      <el-button type="primary" :icon="Plus" @click="router.push('/tickets/new')">新建工单</el-button>
    </header>
    <div class="ticket-grid">
      <aside class="panel view-panel">
        <h2>工单视图</h2>
        <button v-for="item in ticketViews" :key="item.key" type="button" class="view-button" :class="{ 'view-selected': item.key === view.key }" @click="applyView({}, item.key)">
          {{ item.label }}<span>{{ list?.views[item.key] ?? '—' }}</span>
        </button>
        <div v-if="saved.length">
          <h2>个人视图</h2>
          <button v-for="item in saved" :key="item.name" type="button" class="view-button" @click="applyView(item.values)">{{ item.name }}</button>
        </div>
        <button type="button" class="view-button" @click="viewName = ''; saveOpen = true">管理个人视图</button>
      </aside>
      <section class="panel table-panel" v-loading="loading">
        <header class="panel-title table-header">
          <h2>{{ view.label }}</h2>
          <form class="filters" @submit.prevent="go({})">
            <el-input v-model="q" aria-label="搜索工单" :prefix-icon="Search" placeholder="搜索编号、标题或店铺编号" clearable @clear="go({ q: undefined })" />
            <el-select v-model="status" aria-label="筛选状态" placeholder="状态" clearable @change="go({})">
              <template #prefix><el-icon><Filter /></el-icon></template>
              <el-option v-for="(label, key) in statuses" :key="key" :label="label" :value="key" />
            </el-select>
            <el-button native-type="submit">搜索</el-button>
            <el-button @click="advanced = !advanced">高级筛选</el-button>
            <el-button @click="draftColumns = [...columns]; columnOpen = true">列表设置</el-button>
            <el-button :icon="RefreshRight" aria-label="刷新列表" @click="load" />
          </form>
        </header>
        <form v-if="advanced" class="toolbar data-panel" @submit.prevent="go({})">
          <el-select v-model="selectors.source" placeholder="渠道" clearable><el-option value="web" label="网页" /><el-option value="mail" label="邮件" /><el-option value="import" label="历史导入" /></el-select>
          <el-select v-model="selectors.priority" placeholder="优先级" clearable><el-option v-for="item in ['P1','P2','P3','P4','P5']" :key="item" :value="item" :label="item" /></el-select>
          <el-select v-model="selectors.zone" placeholder="区域" clearable><el-option value="A" label="A 区" /><el-option value="B" label="B 区" /></el-select>
          <el-select v-model="selectors.category" placeholder="故障大分类" clearable><el-option v-for="(label, key) in options?.categories" :key="key" :label="label" :value="key" /></el-select>
          <el-select v-model="selectors.store" placeholder="门店" clearable filterable><el-option v-for="item in options?.stores" :key="item.id" :label="item.name" :value="String(item.id)" /></el-select>
          <el-select v-model="selectors.service" placeholder="服务目录" clearable filterable><el-option v-for="item in options?.services" :key="item.id" :label="item.name" :value="String(item.id)" /></el-select>
          <el-select v-model="selectors.assignee" placeholder="处理人" clearable filterable><el-option v-for="item in options?.people" :key="item.id" :label="item.name" :value="String(item.id)" /></el-select>
          <el-button native-type="submit" type="primary">应用筛选</el-button>
        </form>
        <el-alert v-if="failure"  :title="failure" type="error" :closable="false" show-icon />
        <el-table v-if="list" :data="list.results" row-key="number" empty-text="没有符合条件的工单">
          <el-table-column v-if="columns.includes('number')" prop="number" label="工单编号" width="128" />
          <el-table-column v-if="columns.includes('status')" label="状态" width="96">
            <template #default="{ row }"><StatusTag :status="row.status" :label="row.status_name" /></template>
          </el-table-column>
          <el-table-column v-if="columns.includes('title')" label="店铺编号及故障描述" min-width="225" show-overflow-tooltip>
            <template #default="{ row }"><RouterLink class="text-link" :to="'/tickets/' + row.number">{{ row.title }}</RouterLink></template>
          </el-table-column>
          <el-table-column v-if="columns.includes('store')" label="客户 / 门店" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">{{ row.store.name }}</template>
          </el-table-column>
          <el-table-column v-if="columns.includes('assignee')" label="处理人" width="116">
            <template #default="{ row }">{{ row.assignee_name || '未指派' }}</template>
          </el-table-column>
          <el-table-column v-if="columns.includes('sla')" label="服务时限" width="148">
            <template #default="{ row }"><span :class="'ticket-sla-' + row.sla.state">{{ slaLabel(row.sla) }}</span></template>
          </el-table-column>
          <el-table-column v-if="columns.includes('created')" label="创建于" width="160">
            <template #default="{ row }">{{ dateTime(row.created_at) }}</template>
          </el-table-column>
        </el-table>
        <div v-if="list" class="pagination">
          <el-pagination layout="total, prev, pager, next" :total="list.total" :page-size="20" :current-page="page" @current-change="go({ page: $event })" />
        </div>
      </section>
    </div>
    <el-dialog v-model="saveOpen" title="个人视图" width="min(500px, 92%)">
      <div class="toolbar"><el-input v-model="viewName" maxlength="40" placeholder="保存当前筛选为个人视图" /><el-button type="primary" :disabled="!viewName.trim()" @click="keepView">保存</el-button></div>
      <div v-for="item in saved" :key="item.name" class="toolbar"><span>{{ item.name }}</span><el-button link type="danger" @click="persist(saved.filter(view => view.name !== item.name), columns)">移除</el-button></div>
    </el-dialog>
    <el-dialog v-model="columnOpen" title="列表设置" width="min(440px, 92%)">
      <div class="inline-grid">
        <el-checkbox v-for="option in columnChoices" :key="option.key" :disabled="option.key === 'title'" :model-value="draftColumns.includes(option.key)"
          @change="$event ? draftColumns.push(option.key) : draftColumns = draftColumns.filter(key => key !== option.key)">{{ option.label }}</el-checkbox>
      </div>
      <template #footer><el-button type="primary" @click="persist(saved, columnChoices.filter(item => draftColumns.includes(item.key)).map(item => item.key))">保存</el-button></template>
    </el-dialog>
  </div>
</template>
