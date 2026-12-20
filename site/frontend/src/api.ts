import { ref } from 'vue'
import type { User } from './types'

interface Session {
  access: string
  refresh: string
  user: User
}
interface Envelope<T> {
  data: T
  message: string
}

const sessionKey = 'gongdan.session'
let storage = localStorage.getItem(sessionKey) ? localStorage : sessionStorage
const session = ref<Session | null>(readSession())
let refreshRequest: Promise<void> | null = null

function readSession(): Session | null {
  try {
    return JSON.parse(storage.getItem(sessionKey) || 'null')
  } catch {
    return null
  }
}

function saveSession(value: Session) {
  session.value = value
  storage.setItem(sessionKey, JSON.stringify(value))
}

export function currentUser() {
  return session.value?.user
}

export function logout() {
  localStorage.removeItem(sessionKey)
  sessionStorage.removeItem(sessionKey)
  session.value = null
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

async function request<T>(path: string, options: RequestInit = {}, binary = false): Promise<T> {
  const headers = new Headers(options.headers)
  if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  const result = await fetch('/api/v1' + path, { ...options, headers })
  if (binary && result.ok) return await result.blob() as T
  const payload: Envelope<T> | null = await result.json().catch(() => null)
  if (!result.ok || !payload) {
    throw new ApiError(payload?.message || '服务暂时不可用，请稍后重试', result.status)
  }
  return payload.data
}

export async function login(identifier: string, password: string, remember: boolean) {
  const value = await request<Session>('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ identifier, password, remember }),
  })
  logout()
  storage = remember ? localStorage : sessionStorage
  saveSession(value)
}

async function renew() {
  const existing = session.value
  if (!existing) return
  try {
    const result = await request<{ access: string }>('/auth/refresh', {
      method: 'POST',
      body: JSON.stringify({ refresh: existing.refresh }),
    })
    if (session.value?.refresh === existing.refresh) saveSession({ ...existing, access: result.access })
  } catch (error) {
    if (session.value?.refresh === existing.refresh) {
      logout()
      window.location.replace('/login')
    }
    throw error
  }
}

export async function api<T>(path: string, options: RequestInit = {}, binary = false): Promise<T> {
  const headers = new Headers(options.headers)
  const access = session.value?.access
  if (access) headers.set('Authorization', 'Bearer ' + access)
  try {
    return await request<T>(path, { ...options, headers }, binary)
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 401 || !session.value) throw error
    if (access === session.value.access) {
      refreshRequest ??= renew().finally(() => { refreshRequest = null })
      await refreshRequest
    }
    if (!session.value) throw error
    const retryToken = session.value.access
    headers.set('Authorization', 'Bearer ' + retryToken)
    try {
      return await request<T>(path, { ...options, headers }, binary)
    } catch (retryError) {
      if (retryError instanceof ApiError && retryError.status === 401 && session.value?.access === retryToken) {
        logout()
        window.location.replace('/login')
      }
      throw retryError
    }
  }
}

export function post<T>(path: string, data: object, headers?: HeadersInit) {
  return api<T>(path, { method: 'POST', body: JSON.stringify(data), headers })
}

export function errorMessage(error: unknown) {
  return error instanceof ApiError ? error.message : '无法完成请求，请检查连接后重试'
}

export function upload<T>(path: string, file: File, fields: Record<string, string> = {}) {
  const body = new FormData()
  body.set('file', file)
  for (const [name, value] of Object.entries(fields)) body.set(name, value)
  return api<T>(path, { method: 'POST', body })
}

export async function download(path: string, filename: string) {
  const blob = await api<Blob>(path, {}, true)
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export async function loadProfile() {
  const existing = session.value
  if (existing) {
    const user = await api<User>('/me')
    const latest = session.value
    if (latest && latest.refresh === existing.refresh) saveSession({ ...latest, user })
  }
}
