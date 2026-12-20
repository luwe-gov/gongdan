const formatter = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})

export function dateTime(value: string | null) {
  return value ? formatter.format(new Date(value)) : '—'
}

export const ticketViews = [
  { key: 'all', label: '全部工单' },
  { key: 'mine', label: '我的工单' },
  { key: 'copied', label: '抄送我的' },
  { key: 'unassigned', label: '待分配' },
  { key: 'assigned_to_me', label: '待接单' },
  { key: 'active', label: '进行中' },
  { key: 'paused', label: '暂停' },
  { key: 'finished', label: '已完毕' },
]


export function slaLabel(sla: { state: string; remaining_seconds: number | null }) {
  const states: Record<string, string> = { paused: '暂停计时', historical: '历史工单', unmatched: '无 SLA', closed: '已结算' }
  if (states[sla.state]) return states[sla.state]
  const seconds = Math.abs(sla.remaining_seconds ?? 0)
  const time = Math.floor(seconds / 3600) + ' 小时 ' + Math.floor(seconds / 60 % 60) + ' 分钟'
  return (sla.state === 'overdue' ? '超时 ' : '剩余 ') + time
}
