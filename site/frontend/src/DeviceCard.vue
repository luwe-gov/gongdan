<script setup lang="ts">
import { ref, watch } from 'vue'
import { api, errorMessage, post, upload } from './api'
import type { Asset, DeviceModel, TicketDetail } from './types'

const props = defineProps<{ ticket: TicketDetail }>()
const emit = defineEmits<{ updated: [ticket: TicketDetail] }>()
const key = ref('')
const oldKey = ref('')
const reason = ref('')
const note = ref('')
const model = ref<number>()
const models = ref<DeviceModel[]>([])
const checked = ref<(Asset & { can_checkout: boolean }) | null>(null)
const unavailable = ref(false)
const busy = ref(false)
const failure = ref('')
const photos = [
  { key: 'sn', name: '序列号照片' }, { key: 'position', name: '摆放位置照片' },
  { key: 'fault_before', name: '故障前照片' }, { key: 'fault_after', name: '故障后照片' },
]

watch(() => props.ticket.number, () => {
  key.value = ''
  oldKey.value = ''
  checked.value = null
  unavailable.value = false
  model.value = undefined
  reason.value = ''
  note.value = ''
  failure.value = ''
})

async function check() {
  busy.value = true
  checked.value = null
  unavailable.value = false
  failure.value = ''
  try {
    checked.value = await api('/assets/lookup?sn=' + encodeURIComponent(key.value.trim()))
  } catch (error) {
    failure.value = errorMessage(error)
    unavailable.value = true
    try { models.value = await api('/device-models') } catch { models.value = [] }
  } finally { busy.value = false }
}

async function send(action: string, data: object) {
  busy.value = true
  failure.value = ''
  try {
    const value = await post<TicketDetail>('/tickets/' + props.ticket.number + '/device/' + action, data)
    emit('updated', value)
  } catch (error) { failure.value = errorMessage(error) }
  finally { busy.value = false }
}

async function photograph(event: Event, kind: string) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  busy.value = true
  failure.value = ''
  try {
    const route = '/tickets/' + props.ticket.number
    await upload(route + '/attachments', file, { kind })
    emit('updated', await api<TicketDetail>(route))
  } catch (error) { failure.value = errorMessage(error) }
  finally { busy.value = false; input.value = '' }
}
</script>

<template>
  <section v-if="ticket.device" class="panel content-panel">
    <h2>设备更换</h2>
    <div class="device-steps">
      <div>
        <strong>领取出库</strong>
        <span v-if="ticket.device.checkout">{{ ticket.device.new }} · {{ ticket.device.checkout_status === 'approved' ? '已审核' : '待审核' }}</span>
        <template v-else-if="ticket.device.can_change">
          <el-input v-model="key" aria-label="领取设备序列号" placeholder="输入或扫码录入 SN / 设备编号" @input="checked = null; unavailable = false" @keyup.enter="key.trim() && check()" />
          <el-button :disabled="!key.trim() || busy" @click="check">查询设备</el-button>
          <small v-if="checked">{{ checked.name }} · {{ checked.status_name }}{{ checked.occupied ? ' · 已占用 ' + checked.occupied : '' }}</small>
          <el-select v-if="unavailable" v-model="model" placeholder="选择型号做临时登记">
            <el-option v-for="item in models" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
          <el-button type="primary" :disabled="busy || !(checked?.can_checkout || (unavailable && model))" @click="send('checkout', { key: key.trim(), model })">确认领取</el-button>
        </template>
      </div>
      <div>
        <strong>现场更换</strong>
        <span v-if="ticket.device.old">{{ ticket.device.old }} → {{ ticket.device.new }}</span>
        <template v-if="ticket.device.checkout && ticket.device.can_change && !ticket.device.checkin && !ticket.device.return_reason">
          <el-input v-model="oldKey" aria-label="旧设备序列号" placeholder="旧设备 SN" />
          <el-button :disabled="busy || !oldKey.trim()" @click="send('replace', { old_key: oldKey.trim(), new_key: ticket.device.new })">登记更换</el-button>
        </template>
        <div v-if="ticket.device.checkout && ticket.device.can_change" class="file-list">
          <label v-for="photo in photos" :key="photo.key" class="small-text">
            {{ photo.name }}{{ ticket.files.some(file => file.kind === photo.key) ? ' · 已上传' : '' }}
            <input type="file" accept="image/png,image/jpeg,image/webp" :disabled="busy" @change="photograph($event, photo.key)">
          </label>
        </div>
      </div>
      <div>
        <strong>坏件入库</strong>
        <span v-if="ticket.device.checkin">{{ ticket.device.checkin_status === 'approved' ? '已审核' : '已登记 · 待审核' }}</span>
        <span v-else-if="ticket.device.return_reason">已登记不入库原因</span>
        <template v-else-if="ticket.device.old && ticket.device.can_change">
          <el-select v-model="reason" placeholder="坏件入库" clearable>
            <el-option value="no_broken" label="无坏件" /><el-option value="store_keep" label="门店自存" /><el-option value="cannot_bring" label="暂时无法带回" />
          </el-select>
          <el-input v-model="note" aria-label="坏件状况或原因" :placeholder="reason ? '填写原因（必填）' : '填写坏件状况'" />
          <el-button :disabled="busy || Boolean(reason && !note.trim())" @click="send('checkin', reason ? { reason, note } : { condition: note })">确认登记</el-button>
        </template>
      </div>
    </div>
    <el-alert v-if="failure" :title="failure" type="error" :closable="false" show-icon />
  </section>
</template>
