import type { HealthResponse } from '../types'

const TOKEN_KEY = 'workbench_token'

export function getToken(): string {
  return sessionStorage.getItem(TOKEN_KEY) ?? ''
}

export function setToken(token: string): void {
  if (token) sessionStorage.setItem(TOKEN_KEY, token)
  else sessionStorage.removeItem(TOKEN_KEY)
}

/** Registered by App to show the token gate on 401. */
let unauthorizedHandler: (() => void) | null = null
export function onUnauthorized(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

export class ApiError extends Error {
  code: string
  status: number
  details: Record<string, unknown>

  constructor(message: string, code: string, status: number, details: Record<string, unknown> = {}) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.details = details
  }
}

interface ErrorPayload {
  error?: { code?: string; message?: string; details?: Record<string, unknown> }
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  let response: Response
  try {
    response = await fetch(path, { headers, ...init })
  } catch {
    throw new ApiError('无法连接工作台后端，请确认后端已启动（make backend）。', 'network_error', 0)
  }
  if (!response.ok) {
    let payload: ErrorPayload = {}
    try {
      payload = (await response.json()) as ErrorPayload
    } catch {
      // non-JSON error body
    }
    const err = payload.error
    if (response.status === 401) unauthorizedHandler?.()
    throw new ApiError(
      err?.message ?? `请求失败（HTTP ${response.status}）`,
      err?.code ?? 'http_error',
      response.status,
      err?.details ?? {},
    )
  }
  return (await response.json()) as T
}

export function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return request<HealthResponse>('/api/health', { signal })
}

export type { HealthResponse }