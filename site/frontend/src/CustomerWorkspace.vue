<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api, errorMessage } from './api'
import type { Asset, Page, Store, TicketList } from './types'

const stores = ref<Store[]>([])
const selected = ref<Store>()
const assets = ref<Asset[]>([])
const tickets = ref<TicketList>()
const filter = ref('')
const failure = ref('')
const busy = ref(false)
const grouped = computed(() => {
  const groups = new Map<string, Store[]>()
  for (const store of stores.value) {
    if ((store.name + store.number + store.group_name).toLowerCase().includes(filter.value.toLowerCase())) {
      groups.set(store.group_name, [...(groups.get(store.group_name) || []), store])
    }
  }
  return groups
})

async function choose(store: Store) {
  selected.value = store
  busy.value = true
  failure.value = ''
  try {
    const [items, related] = await Promise.all([
      api<Page<Asset>>('/assets?store=' + store.id), api<TicketList>('/tickets?store=' + store.id),
    ])
    if (selected.value.id === store.id) { assets.value = items.results; tickets.value = related }
  } catch (error) { failure.value = errorMessage(error) }
  finally { busy.value = false }
}
onMounted(async () => {
  try {
    stores.value = await api('/customers')
    if (stores.value.length) await choose(stores.value[0])
  } catch (error) { failure.value = errorMessage(error) }
})
</script>

<template>
  <div class="page stack">
    <header class="page-heading"><h1>客户 / 门店</h1></header>
    <el-alert v-if="failure" :title="failure" type="error" show-icon :closable="false" />
    <div class="work-area customer-layout">
      <aside class="panel content-panel stack">
        <el-input v-model="filter" placeholder="搜索门店或客户组" aria-label="搜索门店" clearable />
        <section v-for="[group, items] in grouped" :key="group">
          <h3>{{ group }}</h3>
          <button v-for="store in items" :key="store.id" class="view-button" :class="{ 'view-selected': store.id === selected?.id }" @click="choose(store)">{{ store.number }} · {{ store.name }}</button>
        </section>
      </aside>
      <section v-if="selected" class="panel data-panel" v-loading="busy">
        <h2>{{ selected.name }}</h2>
        <el-tabs>
          <el-tab-pane label="资产">
            <div class="toolbar"><RouterLink class="text-link" :to="{ name: 'assets', query: { store: selected.id } }">进入资产台账</RouterLink></div>
            <el-table :data="assets" empty-text="暂无资产">
              <el-table-column prop="name" label="设备" /><el-table-column prop="code" label="编号" /><el-table-column prop="status_name" label="状态" />
            </el-table>
          </el-tab-pane>
          <el-tab-pane label="工单">
            <el-table :data="tickets?.results || []" empty-text="暂无工单">
              <el-table-column label="标题"><template #default="{ row }"><RouterLink class="text-link" :to="'/tickets/' + row.number">{{ row.title }}</RouterLink></template></el-table-column>
              <el-table-column prop="status_name" label="状态" />
            </el-table>
          </el-tab-pane>
          <el-tab-pane label="基本信息"><p>{{ selected.number }} · {{ selected.group_name }} · {{ selected.zone }} 区</p></el-tab-pane>
        </el-tabs>
      </section>
    </div>
  </div>
</template>
