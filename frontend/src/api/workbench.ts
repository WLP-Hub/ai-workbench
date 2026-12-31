import { getToken, request } from './client'
import type {
  AgentInfo,
  DashboardData,
  GatewayStatus,
  RunEvent,
  RunRecord,
  ToolInfo,
} from '../types'

const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })
const put = <T>(path: string, body: unknown) =>
  request<T>(path, { method: 'PUT', body: JSON.stringify(body) })

export const fetchDashboard = (signal?: AbortSignal) =>
  request<DashboardData>('/api/dashboard', { signal })

export const fetchGatewayStatus = () => request<GatewayStatus>('/api/gateway/status')

// -- runs ---------------------------------------------------------------------

export const createRun = (goal: string, title = '') =>
  post<RunRecord>('/api/runs', { goal, title })
export const fetchRuns = (limit = 50) => request<RunRecord[]>(`/api/runs?limit=${limit}`)
export const fetchRun = (id: string) => request<RunRecord>(`/api/runs/${id}`)
export const cancelRun = (id: string) => post<RunRecord>(`/api/runs/${id}/cancel`)
export const approveRun = (id: string, approved: boolean, note = '') =>
  post<{ ok: boolean }>(`/api/runs/${id}/approve`, { approved, note })

/** Subscribe to run events + status via SSE. Returns a disposer. */
export function subscribeRun(
  runId: string,
  onEvent: (event: RunEvent) => void,
  onStatus: (run: Partial<RunRecord>) => void,
): () => void {
  const token = getToken()
  const query = token ? `?token=${encodeURIComponent(token)}` : ''
  const source = new EventSource(`/api/runs/${runId}/events${query}`)
  source.onmessage = (message: MessageEvent<string>) => {
    try {
      const data = JSON.parse(message.data) as RunEvent
      if (data.type === 'run.status') {
        const payload = data.payload as Partial<RunRecord>
        onStatus(payload)
        if (payload.status && ['succeeded', 'failed', 'cancelled'].includes(payload.status)) {
          source.close()
        }
      } else {
        onEvent(data)
      }
    } catch {
      // ignore malformed event
    }
  }
  source.onerror = () => source.close()
  return () => source.close()
}

// -- agents ---------------------------------------------------------------------

export const fetchAgents = () => request<AgentInfo[]>('/api/agents')
export const updateAgent = (role: string, patch: { group?: string; system?: string; enabled?: boolean }) =>
  put<AgentInfo>(`/api/agents/${role}`, patch)

// -- tools ---------------------------------------------------------------------

export const fetchTools = () => request<ToolInfo[]>('/api/tools')
export const registerTool = (spec: {
  name: string
  url: string
  method: string
  description?: string
  requires_approval?: boolean
}) => post<ToolInfo>('/api/tools', spec)
export const deleteTool = (name: string) =>
  request<{ ok: boolean }>(`/api/tools/${name}`, { method: 'DELETE' })
export const testTool = (name: string, args: Record<string, unknown>, approved = false) =>
  post<Record<string, unknown>>(`/api/tools/${name}/test`, { args, approved })