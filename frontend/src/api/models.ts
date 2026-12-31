import { request } from './client'
import type {
  AuditEvent,
  ModelActionResponse,
  ModelInfo,
  PullJobState,
  ServiceActionResponse,
  ServiceStatus,
} from '../types'

const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })

export const fetchServiceStatus = (signal?: AbortSignal) =>
  request<ServiceStatus>('/api/models/service', { signal })

export const startService = () => post<ServiceActionResponse>('/api/models/service/start')
export const stopService = () => post<ServiceActionResponse>('/api/models/service/stop')
export const restartService = () => post<ServiceActionResponse>('/api/models/service/restart')

export const fetchModels = (signal?: AbortSignal) =>
  request<ModelInfo[]>('/api/models', { signal })

export const loadModel = (name: string, keepAlive?: string) =>
  post<ModelActionResponse>('/api/models/load', { name, keep_alive: keepAlive ?? null })

export const unloadModel = (name: string) =>
  post<ModelActionResponse>('/api/models/unload', { name })

export const deleteModel = (name: string) =>
  post<ModelActionResponse>('/api/models/delete', { name, confirm: true })

export const startPull = (name: string) => post<PullJobState>('/api/models/pull', { name })
export const cancelPull = (jobId: string) => post<PullJobState>(`/api/models/pulls/${jobId}/cancel`)
export const fetchPulls = () => request<PullJobState[]>('/api/models/pulls')
export const fetchAudit = (limit = 20) => request<AuditEvent[]>(`/api/models/audit?limit=${limit}`)

/** Subscribe to pull progress via SSE. Returns a disposer. */
export function subscribePull(
  jobId: string,
  onJob: (job: PullJobState) => void,
  onError?: (message: string) => void,
): () => void {
  const source = new EventSource(`/api/models/pulls/${jobId}/events`)
  let done = false
  source.onmessage = (event: MessageEvent<string>) => {
    try {
      const job = JSON.parse(event.data) as PullJobState
      onJob(job)
      if (job.status !== 'running') {
        done = true
        source.close()
      }
    } catch {
      // ignore malformed event
    }
  }
  source.onerror = () => {
    source.close()
    // Server closes the stream after the terminal event; that is not an error.
    if (!done) onError?.('拉取进度连接中断，可刷新任务状态查看结果。')
  }
  return () => source.close()
}