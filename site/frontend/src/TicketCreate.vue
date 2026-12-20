<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { api, errorMessage, post, upload } from './api'
import type { Asset, Options, Page, TicketDetail } from './types'

const router = useRouter()
const options = ref<Options>()
const form = reactive({
  title: '', description: '', category: '', priority: 'P3', store: undefined as number | undefined,
  service: undefined as number | undefined, assignee: undefined as number | undefined, cc: [] as number[],
  treatment: '', scheduled_on: '', expected_arrival_at: '',
  replacement_needed: false, reported_asset: undefined as number | undefined, solution: '',
})
const availableAssets = ref<Asset[]>([])
const uploads = ref<File[]>([])
const tags = ref('')
const billing = reactive({ ticket_base: '', billing: '', charge_item: '' })

watch(() => form.store, async id => {
  form.reported_asset = undefined
  availableAssets.value = []
  if (id) {
    try {
      const result = await api<Page<Asset>>('/assets?status=in_store&size=100&store=' + id)
      if (id === form.store) availableAssets.value = result.results
    } catch (error) {
      validation.value = errorMessage(error)
    }
  }
})
watch(() => form.service, service => {
  const item = options.value?.services.find(value => value.id === service)
  if (item) form.priority = item.default_priority
  if (item?.code === 'ma-replacement') form.replacement_needed = true
})

function chooseFiles(event: Event) {
  uploads.value = Array.from((event.target as HTMLInputElement).files ?? [])
}
const store = computed(() => options.value?.stores.find(item => item.id === form.store))
const saving = ref(false)
const loading = ref(true)
const failure = ref('')
const validation = ref('')
let submission = { body: '', key: '' }

async function load() {
  try {
    options.value = await api<Options>('/options')
    if (options.value.stores.length === 1) form.store = options.value.stores[0].id
  } catch (error) {
    failure.value = errorMessage(error)
  } finally {
    loading.value = false
  }
}
onMounted(load)

async function save(after = 'submit') {
  validation.value = ''
  if (!form.title.trim() || !form.store || !form.category) {
    validation.value = '请填写工单标题、门店和故障大分类。'
    return
  }
  if (after !== 'submit' && uploads.value.length) {
    validation.value = '有附件时请先提交工单，再暂停或处理完毕。'
    return
  }
  const payload = {
    ...form, after, title: form.title.trim(),
    scheduled_on: form.scheduled_on || null,
    expected_arrival_at: form.expected_arrival_at ? new Date(form.expected_arrival_at + '+08:00').toISOString() : null,
    reported_asset: form.replacement_needed ? form.reported_asset : null,
    tags: tags.value.split(/[,，]/).map(tag => tag.trim()).filter(Boolean),
    extra: billing,
  }
  const body = JSON.stringify(payload)
  if (body !== submission.body) submission = { body, key: crypto.randomUUID() }
  saving.value = true
  try {
    const ticket = await post<TicketDetail>('/tickets', payload, { 'Idempotency-Key': submission.key })
    for (const file of uploads.value) {
      try {
        await upload('/tickets/' + ticket.number + '/attachments', file)
      } catch (error) {
        ElMessage.warning('工单已创建。部分附件上传失败，请在详情页重试：' + errorMessage(error))
        break
      }
    }
    ElMessage.success('工单已创建')
    await router.push('/tickets/' + ticket.number)
  } catch (error) {
    validation.value = errorMessage(error)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div class="page" v-loading="loading">
    <header class="page-heading">
      <h1>新建工单</h1>
      <RouterLink to="/tickets" class="text-link">返回工单列表</RouterLink>
    </header>
    <el-alert v-if="failure" :title="failure" type="error" :closable="false" show-icon />
    <form v-if="options" class="work-area" @submit.prevent="save()">
      <section class="panel content-panel">
        <h2>报修信息</h2>
        <div class="field">
          <label for="ticket-title">店铺编号及故障描述 <span>*</span></label>
          <el-input id="ticket-title" v-model="form.title" maxlength="200" show-word-limit placeholder="填写工单标题" />
        </div>
        <div class="field">
          <label for="description">描述</label>
          <el-input id="description" v-model="form.description" type="textarea" :rows="9" maxlength="20000" placeholder="请写明使用的功能、操作步骤和出现的提示。" />
        </div>
        <div class="field"><label for="create-files">附件</label><input id="create-files" type="file" multiple @change="chooseFiles"></div>
        <div v-if="options.can_bulk" class="field"><label for="create-solution">解决方案</label><el-input id="create-solution" v-model="form.solution" type="textarea" /></div>
        <el-alert v-if="validation"  :title="validation" type="error" :closable="false" show-icon />
        <div class="form-footer">
          <el-button native-type="submit" type="primary" :loading="saving">提交工单</el-button>
          <el-button v-if="options.can_bulk" :disabled="saving" @click="save('pause')">提交并暂停</el-button>
          <el-button v-if="options.can_bulk" :disabled="saving || !form.solution.trim()" @click="save('finish')">提交并处理完毕</el-button>
          <el-button @click="router.push('/tickets')">取消</el-button>
        </div>
      </section>
      <section class="panel content-panel create-fields">
        <h2>工单字段</h2>
        <div class="field">
          <label for="ticket-store">客户 / 门店 <span>*</span></label>
          <el-select id="ticket-store" v-model="form.store" aria-label="客户 / 门店" placeholder="搜索并选择门店" filterable>
            <el-option v-for="option in options.stores" :key="option.id" :value="option.id" :label="option.number + ' · ' + option.name" />
          </el-select>
          <small v-if="store">{{ store.group_name }} · {{ store.zone }} 区</small>
        </div>
        <div class="field">
          <label for="ticket-category">故障大分类 <span>*</span></label>
          <el-select id="ticket-category" v-model="form.category" aria-label="故障大分类" placeholder="请选择故障大分类">
            <el-option v-for="(label, value) in options.categories" :key="value" :value="value" :label="label" />
          </el-select>
        </div>
        <div class="field">
          <label for="ticket-service">服务目录</label>
          <el-select id="ticket-service" v-model="form.service" filterable clearable><el-option v-for="service in options.services" :key="service.id" :value="service.id" :label="service.name" /></el-select>
        </div>
        <div v-if="options.can_bulk" class="field">
          <label for="ticket-assignee">处理人</label>
          <el-select id="ticket-assignee" v-model="form.assignee" filterable clearable><el-option v-for="person in options.people" :key="person.id" :value="person.id" :label="person.name" /></el-select>
        </div>
        <div v-if="options.can_bulk" class="field">
          <label for="ticket-cc">抄送</label>
          <el-select id="ticket-cc" v-model="form.cc" filterable multiple><el-option v-for="person in options.people" :key="person.id" :value="person.id" :label="person.name" /></el-select>
        </div>
        <div class="field">
          <label for="ticket-priority">优先级</label>
          <el-select id="ticket-priority" v-model="form.priority" aria-label="优先级">
            <el-option v-for="priority in ['P1', 'P2', 'P3', 'P4', 'P5']" :key="priority" :value="priority" :label="priority" />
          </el-select>
        </div>
        <div v-if="options.can_bulk" class="field">
          <label for="ticket-treatment">处理类型</label>
          <el-select id="ticket-treatment" v-model="form.treatment" clearable>
            <el-option value="remote" label="远程处理" /><el-option value="onsite" label="现场处理" /><el-option value="df_dispatch" label="转派 DF 第三方" />
          </el-select>
        </div>
        <div class="inline-grid">
          <div class="field"><label for="ticket-date">预计作业日期</label><el-input id="ticket-date" v-model="form.scheduled_on" type="date" /></div>
          <div class="field"><label for="ticket-arrival">预计到店时间（上海）</label><el-input id="ticket-arrival" v-model="form.expected_arrival_at" type="datetime-local" /></div>
        </div>
        <div class="field"><el-checkbox v-model="form.replacement_needed">更换设备</el-checkbox>
          <el-select v-if="form.replacement_needed" v-model="form.reported_asset" aria-label="原设备" placeholder="选择在店设备" filterable>
            <el-option v-for="asset in availableAssets" :key="asset.id" :label="asset.name + ' · ' + (asset.sn || asset.code)" :value="asset.id" />
          </el-select>
        </div>
        <div v-if="options.can_bulk" class="field"><label for="ticket-tags">标签</label><el-input id="ticket-tags" v-model="tags" placeholder="以逗号分隔" /></div>
        <details v-if="options.can_bulk">
          <summary>计费字段</summary>
          <div class="field"><label>工单基数</label><el-input v-model="billing.ticket_base" /></div>
          <div class="field"><label>工单计费</label><el-input v-model="billing.billing" /></div>
          <div class="field"><label>收费项目</label><el-input v-model="billing.charge_item" /></div>
        </details>
      </section>
    </form>
  </div>
</template>
