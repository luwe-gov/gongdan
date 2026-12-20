<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { api, errorMessage, post } from './api'
import type { Page } from './types'

type Item = { id: number } & Record<string, unknown>
type Field = { key: string; label: string; kind?: 'json' | 'number' | 'checkbox' | 'password'; initial?: string | boolean; optional?: boolean }
const org: Record<string, { label: string; fields: Field[] }> = {
  users: { label: '用户', fields: [
    { key: 'username', label: '用户名' }, { key: 'first_name', label: '显示名' },
    { key: 'email', label: '邮箱', optional: true }, { key: 'phone', label: '手机号', optional: true }, { key: 'external_id', label: 'External ID', optional: true },
    { key: 'role', label: '角色代码', initial: 'desk' }, { key: 'zone', label: '区域', initial: 'A' },
    { key: 'store', label: '门店 ID', kind: 'number', optional: true }, { key: 'skill_groups', label: '技能组 ID 数组', kind: 'json', initial: '[]' },
    { key: 'password', label: '密码（编辑时可留空）', kind: 'password' }, { key: 'is_active', label: '启用', kind: 'checkbox', initial: true },
  ] },
  'skill-groups': { label: '技能组', fields: [{ key: 'name', label: '名称' }] },
  'customer-groups': { label: '客户组', fields: [
    { key: 'name', label: '名称' }, { key: 'project', label: '项目代码', initial: 'OTHER' },
    { key: 'email_domains', label: '邮箱域名数组', kind: 'json', initial: '[]' },
    { key: 'skill_groups', label: '技能组 ID 数组', kind: 'json', initial: '[]' },
  ] },
  stores: { label: '门店', fields: [
    { key: 'number', label: '门店编号' }, { key: 'name', label: '门店名称' }, { key: 'group', label: '客户组 ID', kind: 'number' },
    { key: 'zone', label: '区域', initial: 'A' }, { key: 'contact_email', label: '报修邮箱', optional: true },
    { key: 'aliases', label: '邮件匹配别名数组', kind: 'json', initial: '[]' },
  ] },
  services: { label: '服务目录', fields: [
    { key: 'code', label: '代码' }, { key: 'name', label: '名称' }, { key: 'parent', label: '上级 ID', kind: 'number', optional: true },
    { key: 'default_priority', label: '默认优先级', initial: 'P3' }, { key: 'requires_visit', label: '须现场到达', kind: 'checkbox' },
    { key: 'open_close_kind', label: '开闭店类型代码' },
  ] },
  calendars: { label: 'SLA 日历', fields: [
    { key: 'name', label: '名称' }, { key: 'timezone', label: '时区', initial: 'Asia/Shanghai' },
    { key: 'weekly', label: '每周时段 JSON（0 到 6，分钟）', kind: 'json', initial: '{}' },
    { key: 'exceptions', label: '日期例外 JSON', kind: 'json', initial: '{}' },
  ] },
  packages: { label: 'SLA 规则包', fields: [
    { key: 'scope', label: '范围代码（group、project、default）' }, { key: 'scope_key', label: '客户组 ID 或项目代码' },
    { key: 'calendar', label: '日历 ID', kind: 'number' },
  ] },
  'sla-rules': { label: 'SLA 规则', fields: [
    { key: 'package', label: '规则包 ID', kind: 'number' }, { key: 'service', label: '服务目录 ID', kind: 'number', optional: true },
    { key: 'priority', label: '优先级', initial: 'P3' }, { key: 'response_minutes', label: '响应分钟', kind: 'number' },
    { key: 'resolution_minutes', label: '处理分钟', kind: 'number' },
  ] },
}
const tab = ref('users')
const section = computed(() => org[tab.value])
const rows = ref<Item[]>([])
const form = ref<Record<string, string | boolean>>({})
const edited = ref<Item>()
const dialog = ref(false)
const failure = ref('')
const dialogError = ref('')
const busy = ref(false)
const current = ref(1)
const total = ref(0)

async function load() {
  busy.value = true
  failure.value = ''
  try {
    const result = await api<Page<Item>>('/config/' + tab.value + '?page=' + current.value)
    rows.value = result.results
    total.value = result.total
  } catch (error) { failure.value = errorMessage(error) }
  finally { busy.value = false }
}
watch(tab, () => { current.value = 1; load() })
onMounted(load)
function stringify(value: unknown) { return typeof value === 'object' ? JSON.stringify(value) : String(value ?? '') }
function edit(item?: Item) {
  edited.value = item
  dialogError.value = ''
  form.value = Object.fromEntries(section.value.fields.map(field => {
    const value = item?.[field.key]
    return [field.key, field.kind === 'checkbox' ? Boolean(value ?? field.initial)
      : value !== undefined && value !== null ? stringify(value) : field.initial ?? '']
  }))
  dialog.value = true
}
async function save() {
  dialogError.value = ''
  busy.value = true
  try {
    const fields: Record<string, unknown> = {}
    for (const field of section.value.fields) {
      const value = form.value[field.key]
      if (field.kind === 'password' && !value && edited.value) continue
      if (field.kind === 'checkbox') fields[field.key] = Boolean(value)
      else if (field.kind === 'json') fields[field.key] = JSON.parse(String(value))
      else if (field.kind === 'number') {
        if (String(value).trim() === '') {
          if (!field.optional) throw new Error(field.label + '为必填字段')
          fields[field.key] = null
        } else fields[field.key] = Number(value)
      } else fields[field.key] = field.optional && !value ? null : value
    }
    const path = '/config/' + tab.value
    if (edited.value) await api(path + '/' + edited.value.id, { method: 'PATCH', body: JSON.stringify(fields) })
    else await post(path, fields)
    dialog.value = false
    await load()
  } catch (error) {
    dialogError.value = error instanceof SyntaxError ? '请检查 JSON 格式' : error instanceof Error ? error.message : '保存失败'
  } finally { busy.value = false }
}
</script>

<template>
  <div class="page stack">
    <header class="page-heading"><h1>设置</h1><el-button type="primary" @click="edit()">添加{{ section.label }}</el-button></header>
    <el-alert v-if="failure" :title="failure" type="error" show-icon :closable="false" />
    <section class="panel data-panel" v-loading="busy">
      <div class="toolbar"><el-select v-model="tab" aria-label="设置分类"><el-option v-for="(item, key) in org" :key="key" :label="item.label" :value="key" /></el-select>
        <small v-if="tab === 'users'" class="small-text">角色代码：store、desk、coordinator、second_line、engineer、warehouse、admin</small></div>
      <el-table :data="rows">
        <el-table-column prop="id" label="ID" width="75" />
        <el-table-column v-for="field in section.fields.filter(field => field.kind !== 'password').slice(0, 6)" :key="field.key" :label="field.label" min-width="115" show-overflow-tooltip>
          <template #default="{ row }">{{ stringify(row[field.key]) }}</template>
        </el-table-column>
        <el-table-column width="90"><template #default="{ row }"><el-button link type="primary" @click="edit(row)">编辑</el-button></template></el-table-column>
      </el-table>
      <div class="pagination"><el-pagination layout="total, prev, pager, next" :page-size="20" :total="total" v-model:current-page="current" @current-change="load" /></div>
    </section>
    <el-dialog v-model="dialog" :title="(edited ? '编辑' : '添加') + section.label" width="min(660px, 94%)">
      <div class="form-grid">
        <div v-for="field in section.fields" :key="field.key" class="field">
          <label :for="'config-' + field.key">{{ field.label }}</label>
          <el-checkbox v-if="field.kind === 'checkbox'" :id="'config-' + field.key" :model-value="Boolean(form[field.key])" @change="form[field.key] = Boolean($event)">{{ field.label }}</el-checkbox>
          <el-input v-else :id="'config-' + field.key" :model-value="String(form[field.key] ?? '')" :type="field.kind === 'json' ? 'textarea' : field.kind === 'password' ? 'password' : field.kind === 'number' ? 'number' : 'text'" @update:model-value="form[field.key] = $event" />
        </div>
      </div>
      <el-alert v-if="dialogError" :title="dialogError" type="error" show-icon :closable="false" />
      <template #footer><el-button type="primary" :loading="busy" @click="save">保存</el-button></template>
    </el-dialog>
  </div>
</template>
