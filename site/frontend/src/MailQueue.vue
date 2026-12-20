<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api, download, errorMessage, post, upload } from './api'
import { dateTime } from './format'
import type { Options, Page } from './types'

interface Snapshot {
  id: number; sender: string; subject: string; status: string; reason: string
  charset: { declared: string | null; used: string; replacement_count: number }
  created_at: string; ticket: string | null; body?: string
}
const statuses: Record<string, string> = { pending: '待处理', created: '已建单', linked: '已关联', discarded: '已丢弃', recalled: '已撤回' }
const options = ref<Options>()
const rows = ref<Snapshot[]>([])
const selected = ref<Snapshot>()
const state = ref('pending')
const busy = ref(false)
const failure = ref('')
const feedback = ref('')
const store = ref<number>()
const title = ref('')
const priority = ref('P3')
const category = ref('business')
const note = ref('')

async function load() {
  rows.value = (await api<Page<Snapshot>>('/pending-tickets?size=100&status=' + state.value)).results
}
async function perform(task: () => Promise<void>) {
  busy.value = true
  failure.value = ''
  try { await task() } catch (error) { failure.value = errorMessage(error) }
  finally { busy.value = false }
}
onMounted(() => perform(async () => {
  options.value = await api('/options')
  await load()
}))
async function choose(id: number) {
  await perform(async () => {
    selected.value = await api<Snapshot>('/pending-tickets/' + id)
    title.value = selected.value.subject
    store.value = options.value?.stores.length === 1 ? options.value.stores[0].id : undefined
    note.value = ''
    feedback.value = ''
  })
}
async function receive(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  await perform(async () => {
    const result = await upload<Snapshot & { duplicate?: boolean }>('/pending-tickets', file)
    feedback.value = result.duplicate ? '重复邮件，未再次建单' : statuses[result.status] + (result.ticket ? ' · ' + result.ticket : '')
    await load()
  })
  input.value = ''
}
async function review(action: 'create' | 'discard') {
  if (!selected.value) return
  const id = selected.value.id
  await perform(async () => {
    selected.value = await post<Snapshot>('/pending-tickets/' + id + '/' + action, action === 'create' ? {
      store: store.value, title: title.value, category: category.value, priority: priority.value,
    } : { note: note.value })
    feedback.value = statuses[selected.value.status]
    await load()
  })
}
</script>

<template>
  <div class="page stack">
    <header class="page-heading"><h1>待人工建单</h1><label class="small-text">导入邮件原文 <input type="file" accept=".eml,message/rfc822" :disabled="busy" @change="receive"></label></header>
    <el-alert v-if="failure || feedback" :title="failure || feedback" :type="failure ? 'error' : 'success'" show-icon :closable="false" />
    <div class="panel data-panel" v-loading="busy">
      <div class="toolbar">
        <el-select v-model="state" aria-label="邮件状态" @change="perform(load)">
          <el-option label="待处理" value="pending" /><el-option label="全部邮件" value="all" />
        </el-select>
        <el-button @click="perform(load)">刷新</el-button>
      </div>
      <el-table :data="rows" empty-text="没有待处理的邮件">
        <el-table-column label="主题" min-width="200"><template #default="{ row }"><el-button link type="primary" @click="choose(row.id)">{{ row.subject || '（无主题）' }}</el-button></template></el-table-column>
        <el-table-column prop="sender" label="发件人" min-width="150" />
        <el-table-column label="状态" width="100"><template #default="{ row }">{{ statuses[row.status] }}</template></el-table-column>
        <el-table-column prop="reason" label="处理原因" min-width="155" />
        <el-table-column label="接收时间" width="165"><template #default="{ row }">{{ dateTime(row.created_at) }}</template></el-table-column>
      </el-table>
    </div>
    <section v-if="selected" class="panel content-panel stack">
      <header class="panel-title"><h2>{{ selected.subject || '邮件详情' }}</h2><el-button @click="perform(() => download('/pending-tickets/' + selected?.id + '/raw', 'mail.eml'))">下载邮件原文</el-button></header>
      <p class="small-text">{{ selected.sender }} · {{ selected.charset.used || '字符集未知' }} · {{ selected.reason }}</p>
      <p class="wrap-text">{{ selected.body }}</p>
      <RouterLink v-if="selected.ticket" class="text-link" :to="'/tickets/' + selected.ticket">查看工单 {{ selected.ticket }}</RouterLink>
      <form v-if="selected.status === 'pending'" class="stack" @submit.prevent="review('create')">
        <div class="form-grid">
          <div class="field"><label>工单标题</label><el-input v-model="title" maxlength="200" /></div>
          <div class="field"><label>门店</label><el-select v-model="store" filterable><el-option v-for="item in options?.stores" :key="item.id" :value="item.id" :label="item.number + ' · ' + item.name" /></el-select></div>
          <div class="field"><label>故障大分类</label><el-select v-model="category"><el-option v-for="(label, value) in options?.categories" :key="value" :value="value" :label="label" /></el-select></div>
          <div class="field"><label>优先级</label><el-select v-model="priority"><el-option v-for="item in ['P1','P2','P3','P4','P5']" :key="item" :value="item" :label="item" /></el-select></div>
        </div>
        <div><el-button type="primary" native-type="submit" :disabled="busy || !store || !title.trim()">补全建单</el-button></div>
        <div class="toolbar"><el-input v-model="note" placeholder="丢弃原因" maxlength="1000" /><el-button :disabled="busy || !note.trim()" @click="review('discard')">丢弃</el-button></div>
      </form>
    </section>
  </div>
</template>
