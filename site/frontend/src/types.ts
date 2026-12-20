export interface User {
  name: string
  role: string
  role_name: string
  menus?: { route: string; label: string }[]
}

export interface Store {
  id: number
  number: string
  name: string
  group_name: string
  zone: string
}

export interface Ticket {
  number: string
  title: string
  status: string
  status_name: string
  category_name: string
  priority: string
  store: Store
  assignee_name: string | null
  created_at: string
  responded_at: string | null
  finished_at: string | null
  due_at: string | null
  response_due_at: string | null
  service_name: string | null
  source: string
  sla: { state: string; remaining_seconds: number | null }
}

export interface Activity {
  id: number
  actor: string
  action: string
  body: string
  private: boolean
  created_at: string
}

export type Action = 'assign' | 'accept' | 'pause' | 'resume' | 'finish'

export interface TicketDetail extends Ticket {
  description: string
  solution: string
  activities: Activity[]
  available_actions: Action[]
  can_reply: boolean
  can_edit: string
  device: null | { checkout: number | null; checkin: number | null; new: string | null; old: string | null; return_reason: string; can_change: boolean; checkout_status: string | null; checkin_status: string | null }
  files: { id: number; name: string; kind: string; private: boolean }[]
  category: string
  service: number | null
  treatment: string
  tags: string[]
  extra: Record<string, string>
  scheduled_on: string | null
  expected_arrival_at: string | null
  departed_at: string | null
  arrived_at: string | null
  external_reference: string | null
  legacy_no: string | null
  cc_names: string[]
}

export interface TicketList {
  results: Ticket[]
  total: number
  views: Record<string, number>
}

export interface Options {
  stores: Store[]
  categories: Record<string, string>
  statuses: Record<string, string>
  services: { id: number; code: string; name: string; parent_id: number | null; default_priority: string; requires_visit: boolean }[]
  people: { id: number; name: string }[]
  groups: { group_id: number; group__name: string; zone: string }[]
  can_bulk: boolean
}

export interface Actions {
  actions: Action[]
  assignees: { id: number; name: string; role: string }[]
}

export interface DailyCount {
  date: string
  created: number
  finished: number
}

export interface Page<T> { results: T[]; total: number }

export interface Asset {
  id: number
  code: string
  legacy_code: string | null
  name: string
  model: number
  model_name: string
  sn: string | null
  status: string
  status_name: string
  status_group: string
  store: number | null
  store_name: string | null
  customer_group: number
  group_name: string
  zone: string
  warehouse: string
  custodian: string
  enabled_on: string | null
  occupied: string | null
}

export interface DeviceModel {
  id: number
  brand: string
  name: string
  category: string
  field_template: { key: string; label?: string; type: string; required?: boolean }[]
}

export interface StockRow {
  id: number
  number: string
  asset_code: string
  serial_number: string
  ticket_number: string | null
  store_name: string | null
  operator_name: string
  kind_name: string
  status: string
  status_name: string
  condition: string
  audit_note: string
  created_at: string
}

export interface ImportResult {
  id: number
  kind: string
  period: string
  start_on: string
  end_on: string
  status: string
  filename: string
  counts: Record<string, number>
  rows: { row_no: number; legacy_key: string; status: string; message: string; target_id: number | null }[]
}
