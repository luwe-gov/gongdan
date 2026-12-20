<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api, currentUser, errorMessage, post } from './api'
import { dateTime } from './format'
import type { Asset, DeviceModel, Options, Page, StockRow } from './types'

interface EventRow { from: string; to: string; source: string; note: string; actor: string; created_at: string }
interface AssetDetail extends Asset { events: EventRow[]; tickets: { number: string; title: string }[] }
interface RepairRow { id: number; asset__code: string; asset__name: string; vendor__name: string; started_at: string; returned_at: string | null; result: string; note: string; cost: string }
interface OpenClose { id: number; kind: string; store: string; ticket: string | null; planned_on: string | null; actual_on: string | null; note: string }
interface Vendor { id: number; name: string; address: string; contact: string }
const route = useRoute()
const tab = ref(route.query.tab === 'stock' ? 'stock' : 'assets')
const filters = reactive({ search: '', group: '', store: undefined as number | undefined, state: '' })
const rows = ref<Asset[]>([])
const models = ref<DeviceModel[]>([])
const stock = ref<StockRow[]>([])
const repairs = ref<RepairRow[]>([])
const vendors = ref<Vendor[]>([])
const openClose = ref<OpenClose[]>([])
const counts = ref<{kind: string; status: string; total: number}[]>([])
const inventory = ref<Record<string, number>>({})
const options = ref<Options>()
const chosen = ref<AssetDetail>()
const chosenStock = ref<StockRow>()
const loading = ref(false)
const failure = ref('')
const dialogError = ref('')
const message = ref('')
const dialog = ref('')
const current = ref(1)
const total = ref(0)
const role = computed(() => currentUser()?.role)
const stockAllowed = computed(() => ['admin', 'warehouse', 'desk', 'second_line', 'coordinator'].includes(role.value || ''))
const auditAllowed = computed(() => ['admin', 'warehouse'].includes(role.value || ''))
const isStore = computed(() => role.value === 'store')
const assetForm = reactive({
  name: '', model: undefined as number | undefined, sn: '', code: '', status: 'in_stock',
  store: undefined as number | undefined, group: undefined as number | undefined, zone: 'A',
  warehouse: '', enabled_on: '', custodian: '', attributes: {} as Record<string, string>,
})
const modelForm = reactive({ id: 0, name: '', brand: '', category: '', field_template: '[]' })
const auditNote = ref('')
const repairForm = reactive({ vendor: undefined as number | undefined, result: 'fixed', note: '', cost: '' })
const vendorForm = reactive({ name: '', address: '', contact: '' })
const openForm = reactive({ kind: 'open', store: undefined as number | undefined, planned_on: '', actual_on: '', note: '' })
const moveStatus = ref('')
const moveNote = ref('')
const defaultStatuses: Record<string, string> = {
  in_stock: '在库', spare: '备件', in_store: '在店', pending_arrival: '待到店', to_repair: '待维修',
  repairing: '维修中', sealed: '封存', scrapped: '报废', closed: '闭店', special: '特殊',
}
const template = computed(() => models.value.find(model => model.id === assetForm.model)?.field_template || [])
const summary = computed(() => ({
  approved: counts.value.filter(row => row.status === 'approved').reduce((sum, row) => sum + row.total, 0),
  pending: counts.value.filter(row => row.status === 'pending').reduce((sum, row) => sum + row.total, 0),
}))
let loadId = 0

async function load() {
  const id = ++loadId
  loading.value = true
  failure.value = ''
  try {
    const params = new URLSearchParams({ page: String(current.value) })
    if (tab.value === 'assets') {
      if (filters.search) params.set('q', filters.search)
      if (filters.group) params.set('status_group', filters.group)
      if (filters.store) params.set('store', String(filters.store))
      const result = await api<Page<Asset>>('/assets?' + params)
      if (id === loadId) { rows.value = result.results; total.value = result.total }
    } else if (tab.value === 'models') {
      models.value = await api('/device-models')
    } else if (tab.value === 'stock') {
      if (filters.state) params.set('status', filters.state)
      const result = await api<Page<StockRow> & { counts: typeof counts.value; approved_inventory: Record<string, number> }>('/stock-records?' + params)
      if (id === loadId) { stock.value = result.results; total.value = result.total; counts.value = result.counts; inventory.value = result.approved_inventory }
    } else if (tab.value === 'repairs') {
      const result = await api<Page<RepairRow>>('/repairs?' + params)
      if (id === loadId) { repairs.value = result.results; total.value = result.total }
    } else if (tab.value === 'vendors') {
      vendors.value = await api('/repair-vendors')
    } else if (tab.value === 'open') {
      const result = await api<Page<OpenClose>>('/open-close-records?' + params)
      if (id === loadId) { openClose.value = result.results; total.value = result.total }
    }
  } catch (error) { if (id === loadId) failure.value = errorMessage(error) }
  finally { if (id === loadId) loading.value = false }
}

function first() { current.value = 1; load() }
watch(tab, first)
onMounted(async () => {
  const value = Number(route.query.store)
  if (value) filters.store = value
  if (tab.value === 'stock' && !stockAllowed.value) tab.value = 'assets'
  await load()
  try { [options.value, models.value] = await Promise.all([api<Options>('/options'), api<DeviceModel[]>('/device-models')]) }
  catch (error) { failure.value = errorMessage(error) }
})

function openDialog(name: string) {
  dialogError.value = ''
  message.value = ''
  dialog.value = name
}
function newAsset() {
  Object.assign(assetForm, {
    name: '', model: undefined, sn: '', code: '', status: 'in_stock', store: filters.store, group: undefined,
    zone: 'A', warehouse: '', enabled_on: '', custodian: '', attributes: {},
  })
  openDialog('asset')
}
function editModel(model?: DeviceModel) {
  Object.assign(modelForm, model ? { ...model, field_template: JSON.stringify(model.field_template, null, 2) }
    : { id: 0, name: '', brand: '', category: '', field_template: '[]' })
  openDialog('model')
}
async function selectAsset(code: string) {
  try {
    chosen.value = await api('/assets/' + encodeURIComponent(code))
    openDialog('detail')
  } catch (error) { failure.value = errorMessage(error) }
}
function selectAudit(record: StockRow) {
  chosenStock.value = record
  auditNote.value = ''
  openDialog('audit')
}
async function prepareRepair(which: string) {
  try {
    if (which === 'repair-start') vendors.value = await api('/repair-vendors')
    Object.assign(repairForm, { vendor: undefined, result: 'fixed', note: '', cost: '' })
    openDialog(which)
  } catch (error) { dialogError.value = errorMessage(error) }
}
async function submit(approve?: boolean) {
  loading.value = true
  dialogError.value = ''
  try {
    if (dialog.value === 'asset') {
      const { group, ...fields } = assetForm
      await post('/assets', { ...fields, code: fields.code || undefined, sn: fields.sn || null,
        customer_group: fields.store ? undefined : group, zone: fields.store ? undefined : fields.zone, enabled_on: fields.enabled_on || null })
    } else if (dialog.value === 'model') {
      const { id, ...fields } = modelForm
      const payload = { ...fields, field_template: JSON.parse(fields.field_template) }
      if (id) await api('/device-models/' + id, { method: 'PATCH', body: JSON.stringify(payload) })
      else await post('/device-models', payload)
      models.value = await api('/device-models')
    } else if (dialog.value === 'audit') {
      await post('/stock-records/' + chosenStock.value?.id + '/audit', { approved: approve, note: auditNote.value })
    } else if (dialog.value === 'move') {
      await post('/assets/' + encodeURIComponent(chosen.value!.code) + '/move', { status: moveStatus.value, note: moveNote.value })
    } else if (dialog.value.startsWith('repair-')) {
      const action = dialog.value === 'repair-start' ? 'start' : 'return'
      await post('/repairs/' + encodeURIComponent(chosen.value!.code), { ...repairForm, action, cost: repairForm.cost || undefined })
    } else if (dialog.value === 'open') {
      await post('/open-close-records', { ...openForm, planned_on: openForm.planned_on || undefined, actual_on: openForm.actual_on || undefined })
    } else if (dialog.value === 'vendor') {
      await post('/repair-vendors', vendorForm)
    }
    dialog.value = ''
    message.value = '已保存'
    await load()
  } catch (error) { dialogError.value = error instanceof SyntaxError ? '字段模板须使用 JSON 格式' : errorMessage(error) }
  finally { loading.value = false }
}
</script>

<template>
  <div class="page stack">
    <header class="page-heading">
      <h1>资产管理</h1>
      <div v-if="stockAllowed">
        <el-button v-if="tab === 'assets'" type="primary" @click="newAsset">添加资产</el-button>
        <el-button v-if="tab === 'models'" type="primary" @click="editModel()">添加型号</el-button>
        <el-button v-if="tab === 'open'" type="primary" @click="openDialog('open')">登记开闭店</el-button>
        <el-button v-if="tab === 'vendors'" type="primary" @click="openDialog('vendor')">添加维修商</el-button>
      </div>
    </header>
    <el-alert v-if="failure || message" :title="failure || message" :type="failure ? 'error' : 'success'" show-icon :closable="false" />
    <div class="panel data-panel" v-loading="loading">
      <el-tabs v-model="tab">
        <el-tab-pane label="资产设备" name="assets">
          <form class="toolbar" @submit.prevent="first">
            <el-input v-model="filters.search" placeholder="搜索名称、编号、SN 或型号" clearable @clear="first" />
            <el-select v-model="filters.group" aria-label="状态分组" placeholder="状态分组" clearable @change="first">
              <el-option value="assignable" label="可分配" /><el-option value="assigned" label="已分配" />
              <el-option value="unassignable" label="不可分配" /><el-option value="other" label="其他" />
            </el-select>
            <el-select v-model="filters.store" aria-label="门店" placeholder="门店" clearable filterable @change="first">
              <el-option v-for="store in options?.stores" :key="store.id" :label="store.name" :value="store.id" />
            </el-select>
            <el-button native-type="submit">搜索</el-button>
          </form>
          <el-table :data="rows" empty-text="没有符合条件的设备">
            <el-table-column label="资产名称" min-width="165"><template #default="{ row }"><el-button link type="primary" @click="selectAsset(row.code)">{{ row.name }}</el-button></template></el-table-column>
            <el-table-column prop="code" label="编号" min-width="160" /><el-table-column prop="sn" label="序列号" min-width="120" />
            <el-table-column prop="model_name" label="型号" width="120" /><el-table-column prop="status_name" label="状态" width="100" />
            <el-table-column label="门店 / 仓库" min-width="145"><template #default="{ row }">{{ row.store_name || row.warehouse || '—' }}</template></el-table-column>
            <el-table-column prop="zone" label="区域" width="75" />
          </el-table>
        </el-tab-pane>
        <el-tab-pane v-if="!isStore" label="设备型号" name="models">
          <el-table :data="models"><el-table-column prop="brand" label="品牌" /><el-table-column prop="name" label="型号" /><el-table-column prop="category" label="设备类别" />
            <el-table-column v-if="stockAllowed" label="操作" width="95"><template #default="{ row }"><el-button link type="primary" @click="editModel(row)">编辑</el-button></template></el-table-column>
          </el-table>
        </el-tab-pane>
        <el-tab-pane v-if="stockAllowed" label="出入库与审核" name="stock">
          <div class="toolbar">
            <div class="metrics-small"><span>已审核 {{ summary.approved }}</span><span>待审核 {{ summary.pending }}</span><span>已审核库存 {{ inventory.in_stock || 0 }} · 备件 {{ inventory.spare || 0 }}</span></div>
            <el-select v-model="filters.state" placeholder="全部审核状态" clearable @change="first">
              <el-option value="pending" label="未审核" /><el-option value="approved" label="已审核" /><el-option value="rejected" label="已驳回" />
            </el-select>
          </div>
          <el-table :data="stock">
            <el-table-column prop="number" label="记录号" width="110" /><el-table-column prop="kind_name" label="类型" width="108" />
            <el-table-column prop="serial_number" label="序列号" min-width="120" /><el-table-column prop="status_name" label="状态" width="90" />
            <el-table-column label="关联工单" width="125"><template #default="{ row }"><RouterLink v-if="row.ticket_number" class="text-link" :to="'/tickets/' + row.ticket_number">{{ row.ticket_number }}</RouterLink><span v-else>—</span></template></el-table-column>
            <el-table-column prop="operator_name" label="操作人" min-width="80" />
            <el-table-column label="操作" width="80"><template #default="{ row }"><el-button link type="primary" @click="selectAudit(row)">{{ auditAllowed && row.status === 'pending' ? '审核' : '详情' }}</el-button></template></el-table-column>
          </el-table>
        </el-tab-pane>
        <el-tab-pane v-if="stockAllowed" label="维修记录" name="repairs">
          <el-table :data="repairs">
            <el-table-column label="设备"><template #default="{ row }"><el-button link type="primary" @click="selectAsset(row.asset__code)">{{ row.asset__name }}</el-button></template></el-table-column>
            <el-table-column prop="vendor__name" label="维修商" /><el-table-column prop="result" label="结果" />
            <el-table-column label="开始时间"><template #default="{ row }">{{ dateTime(row.started_at) }}</template></el-table-column>
            <el-table-column label="返回时间"><template #default="{ row }">{{ dateTime(row.returned_at) }}</template></el-table-column>
            <el-table-column prop="note" label="记录" />
          </el-table>
        </el-tab-pane>
        <el-tab-pane v-if="stockAllowed" label="维修商" name="vendors">
          <el-table :data="vendors"><el-table-column prop="name" label="维修商" /><el-table-column prop="address" label="地址" /><el-table-column prop="contact" label="联系人" /></el-table>
        </el-tab-pane>
        <el-tab-pane v-if="!isStore" label="开闭店记录" name="open">
          <el-table :data="openClose"><el-table-column prop="kind" label="类型" /><el-table-column prop="store" label="门店" />
            <el-table-column label="关联工单" width="135"><template #default="{ row }"><RouterLink v-if="row.ticket" class="text-link" :to="'/tickets/' + row.ticket">{{ row.ticket }}</RouterLink></template></el-table-column>
            <el-table-column prop="planned_on" label="计划日期" /><el-table-column prop="actual_on" label="实际日期" /><el-table-column prop="note" label="备注" />
          </el-table>
        </el-tab-pane>
      </el-tabs>
      <div v-if="['assets','stock','repairs','open'].includes(tab)" class="pagination">
        <el-pagination layout="total, prev, pager, next" :total="total" :page-size="20" v-model:current-page="current" @current-change="load" />
      </div>
    </div>

    <el-dialog :model-value="Boolean(dialog)" :title="({asset:'添加资产',model:'设备型号',detail:'设备详情',audit:'出入库审核',move:'设备状态登记','repair-start':'开始维修','repair-return':'维修返回',vendor:'添加维修商',open:'开闭店记录'} as Record<string,string>)[dialog]" width="min(650px, 94%)" @update:model-value="!$event && (dialog = '')">
      <div v-if="dialog === 'asset'" class="form-grid">
        <div class="field"><label>资产名称</label><el-input v-model="assetForm.name" /></div>
        <div class="field"><label>设备型号</label><el-select v-model="assetForm.model" filterable><el-option v-for="model in models" :key="model.id" :value="model.id" :label="model.brand + ' ' + model.name" /></el-select></div>
        <div class="field"><label>序列号</label><el-input v-model="assetForm.sn" /></div>
        <div class="field"><label>资产编号</label><el-input v-model="assetForm.code" placeholder="留空自动生成" /></div>
        <div class="field"><label>初始状态</label><el-select v-model="assetForm.status"><el-option v-for="key in ['in_stock','spare','in_store','special']" :key="key" :value="key" :label="defaultStatuses[key]" /></el-select></div>
        <div class="field"><label>门店</label><el-select v-model="assetForm.store" clearable filterable><el-option v-for="item in options?.stores" :key="item.id" :value="item.id" :label="item.name" /></el-select></div>
        <template v-if="!assetForm.store">
          <div class="field"><label>客户组</label><el-select v-model="assetForm.group"><el-option v-for="item in options?.groups" :key="item.group_id + item.zone" :value="item.group_id" :label="item.group__name" /></el-select></div>
          <div class="field"><label>区域</label><el-select v-model="assetForm.zone"><el-option value="A" label="A 区" /><el-option value="B" label="B 区" /></el-select></div>
        </template>
        <div class="field"><label>仓库 / 库位</label><el-input v-model="assetForm.warehouse" /></div>
        <div class="field"><label>启用日期</label><el-input v-model="assetForm.enabled_on" type="date" /></div>
        <div class="field"><label>保管人</label><el-input v-model="assetForm.custodian" /></div>
        <div v-for="field in template" :key="field.key" class="field"><label>{{ field.label || field.key }}</label><el-input v-model="assetForm.attributes[field.key]" /></div>
      </div>
      <div v-else-if="dialog === 'model'" class="form-grid">
        <div class="field"><label>品牌</label><el-input v-model="modelForm.brand" /></div>
        <div class="field"><label>型号</label><el-input v-model="modelForm.name" /></div>
        <div class="field"><label>设备类别</label><el-input v-model="modelForm.category" /></div>
        <div class="field"><label>字段模板（JSON）</label><el-input v-model="modelForm.field_template" type="textarea" :rows="4" /></div>
      </div>
      <div v-else-if="dialog === 'detail' && chosen" class="stack">
        <h2>{{ chosen.name }}</h2>
        <p>{{ chosen.code }} · {{ chosen.sn || '无序列号' }} · {{ chosen.status_name }} · {{ chosen.group_name }}</p>
        <div v-if="stockAllowed" class="toolbar">
          <el-button @click="moveStatus = ''; moveNote = ''; openDialog('move')">登记状态变更</el-button>
          <el-button v-if="chosen.status === 'to_repair'" @click="prepareRepair('repair-start')">开始维修</el-button>
          <el-button v-if="chosen.status === 'repairing'" @click="prepareRepair('repair-return')">登记返回</el-button>
        </div>
        <RouterLink v-for="ticket in chosen.tickets" :key="ticket.number" class="text-link" :to="'/tickets/' + ticket.number">{{ ticket.number }} · {{ ticket.title }}</RouterLink>
        <el-table :data="chosen.events" empty-text="暂无资产变更记录">
          <el-table-column label="变更"><template #default="{ row }">{{ defaultStatuses[row.from] || '—' }} → {{ defaultStatuses[row.to] }}</template></el-table-column>
          <el-table-column prop="actor" label="操作人" /><el-table-column prop="note" label="说明" />
          <el-table-column label="时间" width="150"><template #default="{ row }">{{ dateTime(row.created_at) }}</template></el-table-column>
        </el-table>
      </div>
      <div v-else-if="dialog === 'audit' && chosenStock" class="stack">
        <p>{{ chosenStock.number }} · {{ chosenStock.kind_name }} · {{ chosenStock.status_name }}</p>
        <p>设备 {{ chosenStock.asset_code }} · {{ chosenStock.serial_number }} · 门店 {{ chosenStock.store_name || '—' }}</p>
        <p>工单 {{ chosenStock.ticket_number || '—' }} · 操作人 {{ chosenStock.operator_name }}</p>
        <p v-if="chosenStock.condition || chosenStock.audit_note">{{ chosenStock.condition }} {{ chosenStock.audit_note }}</p>
        <div v-if="auditAllowed && chosenStock.status === 'pending'" class="field"><label for="audit-note">审核备注（驳回必填）</label><el-input id="audit-note" v-model="auditNote" type="textarea" /></div>
      </div>
      <div v-else-if="dialog === 'move'" class="form-grid">
        <div class="field"><label>目标状态</label><el-select v-model="moveStatus"><el-option v-for="(label, key) in defaultStatuses" :key="key" :label="label" :value="key" /></el-select></div>
        <div class="field"><label>说明</label><el-input v-model="moveNote" /></div>
      </div>
      <div v-else-if="dialog.startsWith('repair-')" class="form-grid">
        <div v-if="dialog === 'repair-start'" class="field"><label>维修商（留空为自行维修）</label><el-select v-model="repairForm.vendor" clearable><el-option v-for="item in vendors" :key="item.id" :value="item.id" :label="item.name" /></el-select></div>
        <template v-else><div class="field"><label>维修结果</label><el-select v-model="repairForm.result"><el-option value="fixed" label="修复" /><el-option value="scrapped" label="无法修复" /></el-select></div>
          <div class="field"><label>费用</label><el-input v-model="repairForm.cost" type="number" /></div></template>
        <div class="field"><label>维修说明</label><el-input v-model="repairForm.note" /></div>
      </div>
      <div v-else-if="dialog === 'vendor'" class="form-grid">
        <div class="field"><label>名称</label><el-input v-model="vendorForm.name" /></div><div class="field"><label>地址</label><el-input v-model="vendorForm.address" /></div><div class="field"><label>联系人</label><el-input v-model="vendorForm.contact" /></div>
      </div>
      <div v-else-if="dialog === 'open'" class="form-grid">
        <div class="field"><label>类型</label><el-select v-model="openForm.kind"><el-option value="open" label="开店" /><el-option value="close" label="闭店" /><el-option value="renovate_out" label="整改撤机" /><el-option value="renovate_in" label="整改安装" /></el-select></div>
        <div class="field"><label>门店</label><el-select v-model="openForm.store"><el-option v-for="item in options?.stores" :key="item.id" :value="item.id" :label="item.name" /></el-select></div>
        <div class="field"><label>计划日期</label><el-input v-model="openForm.planned_on" type="date" /></div><div class="field"><label>实际日期</label><el-input v-model="openForm.actual_on" type="date" /></div>
        <div class="field"><label>备注</label><el-input v-model="openForm.note" /></div>
      </div>
      <el-alert v-if="dialogError" :title="dialogError" type="error" :closable="false" show-icon />
      <template #footer>
        <el-button @click="dialog = ''">关闭</el-button>
        <template v-if="dialog === 'audit' && auditAllowed && chosenStock?.status === 'pending'">
          <el-button type="danger" :disabled="!auditNote.trim()" :loading="loading" @click="submit(false)">驳回</el-button><el-button type="primary" :loading="loading" @click="submit(true)">通过</el-button>
        </template>
        <el-button v-else-if="!['detail','audit'].includes(dialog)" type="primary" :loading="loading" @click="submit()">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>
