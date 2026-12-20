<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api, errorMessage, post } from './api'
import { dateTime } from './format'

interface Notice { id: number; title: string; read_at: string | null; created_at: string; ticket__number: string | null }
const notices = ref<Notice[]>([])
const failure = ref('')
const unread = ref(0)

async function load(force = false, id?: number) {
  failure.value = ''
  try {
    if (force) await post('/notifications', id ? { id } : {})
    const result = await api<{ unread: number; results: Notice[] }>('/notifications')
    notices.value = result.results
    unread.value = result.unread
  } catch (error) { failure.value = errorMessage(error) }
}
onMounted(load)
</script>

<template>
  <div class="page stack">
    <header class="page-heading"><h1>通知</h1><el-button :disabled="!unread" @click="load(true)">全部标记已读</el-button></header>
    <el-alert v-if="failure" :title="failure" type="error" show-icon :closable="false" />
    <div class="panel data-panel">
      <el-table :data="notices" empty-text="暂无通知">
        <el-table-column label="通知" min-width="180"><template #default="{ row }"><RouterLink v-if="row.ticket__number" class="text-link" :to="'/tickets/' + row.ticket__number" @click="load(true, row.id)">{{ row.title }}</RouterLink><span v-else>{{ row.title }}</span></template></el-table-column>
        <el-table-column label="时间" width="170"><template #default="{ row }">{{ dateTime(row.created_at) }}</template></el-table-column>
        <el-table-column label="状态" width="100"><template #default="{ row }"><el-button v-if="!row.read_at" link type="primary" @click="load(true, row.id)">标为已读</el-button><span v-else>已读</span></template></el-table-column>
      </el-table>
    </div>
  </div>
</template>
