<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowLeft, ChatLineRound } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { api, ApiError, currentUser, download, errorMessage, post, upload } from './api'
import { dateTime, slaLabel } from './format'
import type { Action, Actions, Options, TicketDetail } from './types'
import StatusTag from './StatusTag.vue'
import DeviceCard from './DeviceCard.vue'

const route = useRoute()
const ticket = ref<TicketDetail>()
const loading = ref(false)
const failure = ref('')
const busy = ref(false)
const dialog = ref<Action>()
const dialogError = ref('')
const panel = ref('timeline')
const message = ref('')
const note = ref('')
const isPrivate = ref(false)
const user = computed(currentUser)
const isStaff = computed(() => user.value?.role !== 'store')
const assignee = ref<number>()
const assignees = ref<Actions['assignees']>([])
const number = computed(() => String(route.params.number))
const actionLabels: Record<Action, string> = { assign: '指派', accept: '接单', pause: '暂停', resume: '恢复', finish: '处理完毕' }
const activityLabels: Record<string, string> = { ...actionLabels, create: '创建工单', reply: '回复', solution: '回复为解决方案', mail_reply: '邮件回复', mail_recall: '邮件撤回', import: '历史导入', edit: '修改字段', urge: '催办', attachment: '上传附件', device_checkout: '领取出库', device_replace: '设备更换', device_checkin: '坏件登记', stock_rejected: '审核驳回', stock_approved: '审核通过' }
const rows = computed(() => ticket.value?.activities.filter(row => panel.value === 'timeline' || !['reply', 'solution'].includes(row.action)) ?? [])
let requestNumber = 0
let timer: number | undefined
const options = ref<Options>()
const editing = ref(false)
const edit = ref({ category: '', service: null as number | null, priority: 'P3', departed_at: '', arrived_at: '', due_at: '', due_reason: '' })
const editError = ref('')

onMounted(() => {
  timer = window.setInterval(() => {
    if (!busy.value && !dialog.value && !editing.value && ticket.value && !ticket.value.finished_at) load()
  }, 60000)
})
onUnmounted(() => window.clearInterval(timer))

function localValue(value: string | null) {
  if (!value) return ''
  return new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).format(new Date(value)).replace(' ', 'T')
}

function iso(value: string) { return value ? new Date(value + '+08:00').toISOString() : null }

async function editTicket() {
  if (!ticket.value) return
  try {
    options.value ??= await api<Options>('/options')
    const value = ticket.value
    edit.value = {
      category: value.category, service: value.service, priority: value.priority,
      departed_at: localValue(value.departed_at), arrived_at: localValue(value.arrived_at),
      due_at: localValue(value.due_at), due_reason: '',
    }
    editError.value = ''
    editing.value = true
  } catch (error) { ElMessage.error(errorMessage(error)) }
}

async function applyEdit() {
  if (!ticket.value) return
  const fields: Record<string, unknown> = { departed_at: iso(edit.value.departed_at), arrived_at: iso(edit.value.arrived_at) }
  if (ticket.value.can_edit === 'all') {
    Object.assign(fields, { category: edit.value.category, priority: edit.value.priority, service: edit.value.service || null })
    if (edit.value.due_at !== localValue(ticket.value.due_at)) {
      fields.due_at = iso(edit.value.due_at)
      fields.due_reason = edit.value.due_reason
    }
  }
  busy.value = true
  try {
    ticket.value = await api<TicketDetail>('/tickets/' + number.value, { method: 'PATCH', body: JSON.stringify(fields) })
    editing.value = false
  } catch (error) { editError.value = errorMessage(error) }
  finally { busy.value = false }
}

async function urgeTicket() {
  busy.value = true
  try { ticket.value = await post<TicketDetail>('/tickets/' + number.value + '/urge', {}) }
  catch (error) { ElMessage.error(errorMessage(error)) }
  finally { busy.value = false }
}

async function addFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  busy.value = true
  try {
    await upload('/tickets/' + number.value + '/attachments', file, { private: String(isPrivate.value) })
    await load()
  } catch (error) { ElMessage.error(errorMessage(error)) }
  finally { busy.value = false; input.value = '' }
}

async function getFile(file: { id: number; name: string }) {
  try { await download('/tickets/' + number.value + '/attachments/' + file.id, file.name) }
  catch (error) { ElMessage.error(errorMessage(error)) }
}

async function load() {
  const id = ++requestNumber
  loading.value = true
  failure.value = ''
  try {
    const value = await api<TicketDetail>('/tickets/' + number.value)
    if (id === requestNumber) ticket.value = value
  } catch (error) {
    if (id === requestNumber) failure.value = errorMessage(error)
  } finally {
    if (id === requestNumber) loading.value = false
  }
}

watch(number, () => {
  if (route.name !== 'ticket') return
  ticket.value = undefined
  dialog.value = undefined
  editing.value = false
  message.value = ''
  isPrivate.value = false
  panel.value = 'timeline'
  load()
}, { immediate: true })

async function start(action: Action) {
  if (action === 'accept' || action === 'resume') {
    await run(action)
    return
  }
  dialogError.value = ''
  assignee.value = undefined
  note.value = action === 'finish' ? (ticket.value?.solution || '') : ''
  if (action === 'assign') {
    const path = number.value
    busy.value = true
    try {
      assignees.value = (await api<Actions>('/tickets/' + path + '/available-actions')).assignees
      if (path !== number.value) return
    } catch (error) {
      ElMessage.error(errorMessage(error))
      return
    } finally {
      busy.value = false
    }
  }
  dialog.value = action
}

async function run(action: Action) {
  const path = number.value
  busy.value = true
  dialogError.value = ''
  const fields = action === 'assign' ? { assignee: assignee.value }
    : action === 'finish' ? { solution: note.value } : action === 'pause' ? { reason: note.value } : {}
  try {
    const result = await post<TicketDetail>('/tickets/' + path + '/actions/' + action, fields)
    if (number.value === path) {
      ticket.value = result
      dialog.value = undefined
      ElMessage.success(actionLabels[action] + '成功')
    }
  } catch (error) {
    if (number.value !== path) return
    if (error instanceof ApiError && error.status === 409) {
      dialog.value = undefined
      load()
    }
    if (dialog.value) dialogError.value = errorMessage(error)
    else ElMessage.error(errorMessage(error))
  } finally {
    busy.value = false
  }
}

async function send(solution: boolean) {
  const body = message.value.trim()
  if (!body) return
  const path = number.value
  busy.value = true
  try {
    const value = await post<TicketDetail>('/tickets/' + path + '/messages', { body, solution, private: isPrivate.value })
    if (path === number.value) {
      ticket.value = value
      message.value = ''
      isPrivate.value = false
      panel.value = 'timeline'
    }
  } catch (error) {
    ElMessage.error(errorMessage(error))
    if (path === number.value && error instanceof ApiError && error.status === 409) load()
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="page-heading detail-breadcrumb">
      <RouterLink to="/tickets" class="text-link"><el-icon><ArrowLeft /></el-icon> 工单列表</RouterLink>
      <span v-if="ticket">/ {{ ticket.number }}</span>
    </div>
    <el-alert v-if="failure" :title="failure" type="error" :closable="false" show-icon><el-button link type="primary" @click="load">重试</el-button></el-alert>
    <template v-if="ticket">
      <header class="panel detail-header">
        <div class="detail-meta"><span>{{ ticket.number }}</span><StatusTag :status="ticket.status" :label="ticket.status_name" /><span class="priority">{{ ticket.priority }}</span><span :class="'ticket-sla-' + ticket.sla.state">{{ slaLabel(ticket.sla) }}</span></div>
        <h1>{{ ticket.title }}</h1>
        <div class="detail-bottom">
          <p>{{ ticket.store.name }} · {{ ticket.store.group_name }}</p>
          <div class="actions">
            <el-button v-for="action in ticket.available_actions" :key="action" :type="action === 'pause' ? 'default' : 'primary'" :disabled="busy" @click="start(action)">{{ actionLabels[action] }}</el-button>
            <el-button v-if="ticket.can_reply" :disabled="busy" @click="urgeTicket">催办</el-button>
          </div>
        </div>
      </header>
      <div class="work-area">
        <section class="panel content-panel conversation">
          <el-tabs v-model="panel" aria-label="工单记录">
            <el-tab-pane label="会话" name="timeline" />
            <el-tab-pane label="流转日志" name="audit" />
            <el-tab-pane label="附件" name="files" />
          </el-tabs>
          <div v-if="panel === 'timeline' && ticket.description" class="original"><h3>故障描述</h3><p>{{ ticket.description }}</p></div>
          <div v-if="panel === 'files'" class="file-list">
            <p v-if="!ticket.files.length" class="small-text">暂无附件</p>
            <el-button v-for="file in ticket.files" :key="file.id" link type="primary" @click="getFile(file)">{{ file.name }}</el-button>
          </div>
          <ol v-else class="timeline">
            <li v-for="row in rows" :key="row.id">
              <span class="timeline-icon"><el-icon><ChatLineRound /></el-icon></span>
              <div>
                <strong>{{ row.actor }}</strong>
                <span>{{ activityLabels[row.action] || row.action }}</span>
                <el-tag v-if="row.private" size="small" type="info">私密</el-tag>
                <time :datetime="row.created_at">{{ dateTime(row.created_at) }}</time>
                <p v-if="row.body">{{ row.body }}</p>
              </div>
            </li>
          </ol>
          <form v-if="ticket.can_reply && panel === 'timeline'" class="reply-form" @submit.prevent="send(false)">
            <el-input v-model="message" type="textarea" :rows="3" maxlength="20000" placeholder="添加回复" aria-label="添加回复" />
            <div class="reply-actions">
              <label class="small-text">添加附件 <input type="file" :disabled="busy" @change="addFile"></label>
              <el-checkbox v-if="isStaff" v-model="isPrivate">私密回复</el-checkbox>
              <div>
                <el-button v-if="isStaff" :disabled="busy || !message.trim() || isPrivate" @click="send(true)">回复为解决方案</el-button>
                <el-button native-type="submit" type="primary" :disabled="busy || !message.trim()">回复</el-button>
              </div>
            </div>
          </form>
        </section>
        <div class="stack">
        <aside class="panel content-panel">
          <div class="panel-title"><h2>工单字段</h2><el-button v-if="ticket.can_edit" link type="primary" @click="editTicket">{{ ticket.can_edit === 'all' ? '编辑' : '登记现场时间' }}</el-button></div>
          <dl class="facts">
            <div><dt>客户 / 门店</dt><dd>{{ ticket.store.number }} · {{ ticket.store.name }}</dd></div>
            <div><dt>客户组</dt><dd>{{ ticket.store.group_name }} · {{ ticket.store.zone }} 区</dd></div>
            <div><dt>处理人</dt><dd>{{ ticket.assignee_name || '未指派' }}</dd></div>
            <div><dt>故障大分类</dt><dd>{{ ticket.category_name }}</dd></div>
            <div v-if="ticket.service_name"><dt>服务目录</dt><dd>{{ ticket.service_name }}</dd></div>
            <div v-if="ticket.cc_names.length"><dt>抄送</dt><dd>{{ ticket.cc_names.join('、') }}</dd></div>
            <div v-if="ticket.departed_at || ticket.arrived_at"><dt>出发 / 到达</dt><dd>{{ dateTime(ticket.departed_at) }} / {{ dateTime(ticket.arrived_at) }}</dd></div>
            <div v-if="ticket.external_reference || ticket.legacy_no"><dt>外部 / 历史编号</dt><dd>{{ ticket.external_reference || ticket.legacy_no }}</dd></div>
            <div><dt>要求响应时间</dt><dd>{{ dateTime(ticket.response_due_at) }}</dd></div>
            <div><dt>要求完成时间</dt><dd>{{ dateTime(ticket.due_at) }}</dd></div>
            <div><dt>优先级</dt><dd>{{ ticket.priority }}</dd></div>
            <div><dt>创建时间</dt><dd>{{ dateTime(ticket.created_at) }}</dd></div>
            <div><dt>首次响应</dt><dd>{{ dateTime(ticket.responded_at) }}</dd></div>
            <div><dt>完成时间</dt><dd>{{ dateTime(ticket.finished_at) }}</dd></div>
            <div v-if="ticket.solution"><dt>解决方案</dt><dd>{{ ticket.solution }}</dd></div>
          </dl>
        </aside>
        <DeviceCard :ticket="ticket" @updated="ticket = $event" />
        </div>
      </div>
    </template>

    <el-dialog v-model="editing" title="编辑工单字段" width="min(550px, calc(100% - 30px))">
      <div class="form-grid">
        <template v-if="ticket?.can_edit === 'all'">
          <div class="field"><label>故障大分类</label><el-select v-model="edit.category"><el-option v-for="(label, key) in options?.categories" :key="key" :label="label" :value="key" /></el-select></div>
          <div class="field"><label>服务目录</label><el-select v-model="edit.service" clearable><el-option v-for="item in options?.services" :key="item.id" :label="item.name" :value="item.id" /></el-select></div>
          <div class="field"><label>优先级</label><el-select v-model="edit.priority"><el-option v-for="level in ['P1','P2','P3','P4','P5']" :key="level" :value="level" :label="level" /></el-select></div>
          <div class="field"><label>要求完成时间（上海）</label><el-input v-model="edit.due_at" type="datetime-local" /></div>
          <div class="field"><label>修改完成时间原因</label><el-input v-model="edit.due_reason" /></div>
        </template>
        <div class="field"><label for="departed">出发时间（上海）</label><el-input id="departed" v-model="edit.departed_at" type="datetime-local" /></div>
        <div class="field"><label for="arrived">到达时间（上海）</label><el-input id="arrived" v-model="edit.arrived_at" type="datetime-local" /></div>
      </div>
      <el-alert v-if="editError" :title="editError" type="error" :closable="false" show-icon />
      <template #footer><el-button type="primary" :loading="busy" @click="applyEdit">保存</el-button></template>
    </el-dialog>
    <el-dialog :model-value="Boolean(dialog)"  :title="dialog ? actionLabels[dialog] : ''" width="min(460px, calc(100% - 30px))" @update:model-value="!$event && (dialog = undefined)">
      <div v-if="dialog === 'assign'" class="field">
        <label for="assign-to">处理人</label>
        <el-select id="assign-to" v-model="assignee" aria-label="处理人" placeholder="选择处理人" filterable>
          <el-option v-for="person in assignees" :key="person.id" :label="person.name + ' · ' + person.role" :value="person.id" />
        </el-select>
      </div>
      <div v-else class="field">
        <label for="action-note">{{ dialog === 'finish' ? '解决方案' : '暂停原因（选填）' }}</label>
        <el-input id="action-note" v-model="note" type="textarea" :rows="4" :maxlength="dialog === 'finish' ? 20000 : 2000" />
      </div>
      <el-alert v-if="dialogError" :title="dialogError" type="error" :closable="false" show-icon />
      <template #footer>
        <el-button :disabled="busy" @click="dialog = undefined">取消</el-button>
        <el-button type="primary" :loading="busy" :disabled="(dialog === 'assign' && !assignee) || (dialog === 'finish' && !note.trim())" @click="dialog && run(dialog)">确认{{ dialog ? actionLabels[dialog] : '' }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>
