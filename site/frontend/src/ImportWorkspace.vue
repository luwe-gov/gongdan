<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api, download, errorMessage, post, upload } from './api'
import type { ImportResult, Page } from './types'

const route = useRoute()
const bulk = computed(() => route.name === 'batch')
const choice = ref('ticket')
const period = ref('month')
const start = ref('')
const file = ref<File>()
const batch = ref<ImportResult>()
const batches = ref<ImportResult[]>([])
const busy = ref(false)
const failure = ref('')
const confirm = ref(false)
const labels: Record<string, string> = {
  created: '已创建', uploaded: '已上传', validated: '已校验', queued: '排队中', done: '已完成', rolled_back: '已回滚',
  ok: '可导入', imported: '已导入', skipped: '跳过', error: '错误', retained: '已保留', failed: '失败',
}
const kinds: Record<string, string> = { ticket: '工单', asset: '资产', customer: '门店', stock: '出入库', repair: '维修' }
let timer: number | undefined

async function list() {
  if (!bulk.value) batches.value = (await api<Page<ImportResult>>('/import/batches?size=100')).results
}
async function perform(task: () => Promise<void>) {
  busy.value = true
  failure.value = ''
  try { await task() } catch (error) { failure.value = errorMessage(error) }
  finally { busy.value = false }
}
async function refresh(id: number) { batch.value = await api('/import/batches/' + id + '/report') }

onMounted(() => {
  perform(list)
  timer = window.setInterval(() => {
    if (!bulk.value && batch.value?.status === 'queued' && !busy.value) {
      perform(async () => { await refresh(batch.value!.id); await list() })
    }
  }, 2200)
})
onUnmounted(() => window.clearInterval(timer))

function setFile(event: Event) { file.value = (event.target as HTMLInputElement).files?.[0] }

async function preview() {
  await perform(async () => {
    if (!file.value) return
    if (bulk.value) {
      batch.value = await upload('/tickets/batch/preview', file.value)
    } else {
      const item = await post<ImportResult>('/import/batches', { kind: choice.value, period: period.value, start_on: start.value })
      await upload('/import/batches/' + item.id + '/files', file.value)
      batch.value = await post('/import/batches/' + item.id + '/validate', {})
      await list()
    }
  })
}

async function action(name: 'commit' | 'rollback') {
  if (!batch.value) return
  const id = batch.value.id
  await perform(async () => {
    batch.value = await post((bulk.value ? '/tickets/batch/' : '/import/batches/') + id + '/' + name, {})
    confirm.value = false
    await list()
  })
}
</script>

<template>
  <div class="page stack">
    <header class="page-heading">
      <h1>{{ bulk ? '批量建单' : '历史数据导入' }}</h1>
      <el-button v-if="bulk" @click="perform(() => download('/tickets/batch/template', 'ticket-bulk.xlsx'))">下载 Excel 模板</el-button>
    </header>
    <el-alert v-if="failure" :title="failure" type="error" show-icon :closable="false" />
    <section class="panel content-panel">
      <form class="stack" @submit.prevent="preview">
        <div v-if="!bulk" class="form-grid">
          <div class="field"><label>数据类型</label><el-select v-model="choice"><el-option v-for="(name, key) in kinds" :key="key" :label="name" :value="key" /></el-select></div>
          <div class="field"><label>日期范围</label><el-select v-model="period"><el-option value="day" label="按日" /><el-option value="month" label="按月" /></el-select></div>
          <div class="field"><label for="import-date">批次日期</label><el-input id="import-date" v-model="start" type="date" /></div>
        </div>
        <div class="toolbar"><input type="file" accept=".xlsx,.csv,.json" aria-label="导入文件" @change="setFile">
          <el-button native-type="submit" type="primary" :disabled="!file || (!bulk && !start)" :loading="busy">上传并校验</el-button></div>
      </form>
    </section>
    <section v-if="batch" class="panel data-panel" v-loading="busy">
      <header class="toolbar">
        <h2>批次 {{ batch.id }} · {{ labels[batch.status] || batch.status }}</h2>
        <div class="metrics-small"><span v-for="(value, label) in batch.counts" :key="label">{{ labels[label] || label }} {{ value }}</span></div>
        <el-button v-if="batch.status === 'validated'" type="primary" :disabled="bulk && Boolean(batch.counts.error)" @click="action('commit')">确认导入</el-button>
        <el-button v-if="!bulk && batch.status === 'done'" @click="confirm = true">回滚批次</el-button>
      </header>
      <el-table :data="batch.rows" empty-text="暂无校验结果">
        <el-table-column prop="row_no" label="行号" width="80" />
        <el-table-column prop="legacy_key" label="原编号" />
        <el-table-column label="结果" width="105"><template #default="{ row }">{{ labels[row.status] || row.status }}</template></el-table-column>
        <el-table-column prop="message" label="详情" min-width="200" />
      </el-table>
    </section>
    <section v-if="!bulk" class="panel data-panel">
      <h2>历史批次</h2>
      <el-table :data="batches" empty-text="暂无导入批次">
        <el-table-column prop="id" label="批次" width="75" />
        <el-table-column prop="filename" label="文件" />
        <el-table-column label="对象" width="100"><template #default="{ row }">{{ kinds[row.kind] }}</template></el-table-column>
        <el-table-column prop="start_on" label="起始日期" width="130" />
        <el-table-column label="状态"><template #default="{ row }">{{ labels[row.status] || row.status }}</template></el-table-column>
        <el-table-column width="100"><template #default="{ row }"><el-button link type="primary" @click="perform(() => refresh(row.id))">查看报告</el-button></template></el-table-column>
      </el-table>
    </section>
    <el-dialog v-model="confirm" title="回滚批次" width="min(440px, 90%)">
      <p>未被后续操作引用的记录将逻辑撤销。报告会列出保留的记录。</p>
      <template #footer><el-button @click="confirm = false">取消</el-button><el-button type="danger" :loading="busy" @click="action('rollback')">确认回滚</el-button></template>
    </el-dialog>
  </div>
</template>
