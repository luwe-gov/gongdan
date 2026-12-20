<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api, download, errorMessage } from './api'

interface Group { customer_group__name: string; zone: string; created: number; finished: number; overdue: number }
interface Agent { assignee__first_name: string; assignee__username: string; assigned: number; accepted: number; finished: number }
const start = ref('')
const end = ref('')
const results = ref<{ groups: Group[]; agents: Agent[] }>()
const failure = ref('')
const busy = ref(false)

function query() {
  const search = new URLSearchParams()
  if (start.value) search.set('from', start.value)
  if (end.value) search.set('to', end.value)
  return search
}
async function load() {
  busy.value = true
  failure.value = ''
  try { results.value = await api('/reports/tickets?' + query()) }
  catch (error) { failure.value = errorMessage(error) }
  finally { busy.value = false }
}
async function save() {
  try {
    const params = query()
    params.set('export', 'xlsx')
    await download('/reports/tickets?' + params, 'ticket-report.xlsx')
  } catch (error) { failure.value = errorMessage(error) }
}
onMounted(load)
</script>

<template>
  <div class="page stack">
    <header class="page-heading"><h1>工单报表</h1><el-button :disabled="!results" @click="save">导出 Excel</el-button></header>
    <div class="panel data-panel" v-loading="busy">
      <form class="toolbar" @submit.prevent="load">
        <label for="report-start">开始日期</label><el-input id="report-start" v-model="start" type="date" />
        <label for="report-end">结束日期</label><el-input id="report-end" v-model="end" type="date" />
        <el-button native-type="submit" type="primary">筛选</el-button>
        <small class="small-text">默认最近 30 天</small>
      </form>
      <el-alert v-if="failure" :title="failure" type="error" show-icon :closable="false" />
      <el-tabs>
        <el-tab-pane label="工单统计">
          <el-table :data="results?.groups || []" empty-text="没有相关数据">
            <el-table-column prop="customer_group__name" label="客户组" /><el-table-column prop="zone" label="区域" />
            <el-table-column prop="created" label="创建" sortable /><el-table-column prop="finished" label="完成" sortable /><el-table-column prop="overdue" label="超时" sortable />
          </el-table>
        </el-tab-pane>
        <el-tab-pane label="处理人工作量">
          <el-table :data="results?.agents || []" empty-text="没有相关数据">
            <el-table-column label="处理人"><template #default="{ row }">{{ row.assignee__first_name || row.assignee__username }}</template></el-table-column>
            <el-table-column prop="assigned" label="指派" sortable /><el-table-column prop="accepted" label="接单" sortable /><el-table-column prop="finished" label="完成" sortable />
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>
