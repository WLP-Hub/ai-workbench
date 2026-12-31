export type PageKey = 'dashboard' | 'tasks' | 'agents' | 'models' | 'integrations' | 'runs'

export interface NavItem {
  key: PageKey
  label: string
  description: string
}

export const NAV_ITEMS: NavItem[] = [
  { key: 'dashboard', label: '总览', description: '服务、模型驻留、运行与用量摘要。' },
  { key: 'tasks', label: '任务中心', description: '指挥 Agent 的任务拆解、派工与进度。' },
  { key: 'agents', label: 'Agent 管理', description: '指挥 Agent 与专业 Worker 的配置。' },
  { key: 'models', label: '模型管理', description: 'Ollama 服务与本地模型生命周期。' },
  { key: 'integrations', label: '集成管理', description: '外部 API、MCP 与工具注册。' },
  { key: 'runs', label: '运行轨迹', description: '多 Agent 运行记录、审计与回放。' },
]

// -- model management domain types (mirror backend schemas) --------------------

export interface HealthResponse {
  status: string
  service: string
  version: string
}

export type Ownership = 'launchd' | 'external' | 'none'
export type PullStatus = 'running' | 'succeeded' | 'failed' | 'cancelled'

export interface LaunchdJobState {
  loaded: boolean
  state: string
  pid: number | null
  runs: number | null
  last_exit_code: number | null
}

export interface ServiceStatus {
  label: string
  api_online: boolean
  version: string | null
  ownership: Ownership
  conflict: boolean
  message: string | null
  launchd: LaunchdJobState
}

export interface ServiceActionResponse {
  ok: boolean
  message: string
  service: ServiceStatus
}

export interface ResidentInfo {
  size_bytes: number
  size_vram_bytes: number
  expires_at: string | null
  context_length: number | null
}

export interface ModelInfo {
  name: string
  size_bytes: number
  size_gb: number
  parameter_size: string | null
  quantization_level: string | null
  family: string | null
  families: string[]
  modified_at: string | null
  is_large: boolean
  is_embedding: boolean
  resident: ResidentInfo | null
}

export interface ModelActionResponse {
  ok: boolean
  name: string
  message: string
}

export interface PullProgress {
  status: string
  total: number | null
  completed: number | null
  percent: number | null
}

export interface PullJobState {
  id: string
  name: string
  status: PullStatus
  progress: PullProgress | null
  error: string | null
  created_at: string
  updated_at: string
}

export interface AuditEvent {
  id: number
  ts: string
  action: string
  target: string
  status: string
  detail: Record<string, unknown>
}

// -- runs / agents / tools / gateway (P2/P3) ------------------------------------

export type RunStatus =
  | 'pending'
  | 'running'
  | 'awaiting_approval'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

export interface RunRecord {
  id: string
  title: string
  goal: string
  status: RunStatus
  created_at: string
  updated_at: string
  result: string
  error: string
  stats: { tokens_used?: number; workers?: number }
}

export interface RunEvent {
  id?: number
  run_id?: string
  ts?: string
  type: string
  agent: string
  payload: Record<string, unknown>
}

export interface AgentInfo {
  role: string
  label: string
  group: string
  tools: string[]
  system: string
  enabled: boolean
}

export interface ToolInfo {
  id: string
  name: string
  kind: 'builtin' | 'http'
  description: string
  config: Record<string, unknown>
  requires_approval: boolean
  enabled: boolean
  created_at: string
}

export interface GatewayStatus {
  provider: string
  ollama_base_url: string
  groups: Record<string, string[]>
  models: string[]
  cloud: { name: string; configured: boolean }[]
}

export interface DashboardData {
  version: string
  auth_enabled: boolean
  service: ServiceStatus
  models: { total: number; resident: ModelInfo[] }
  runs: { total: number; by_status: Record<string, number>; recent: RunRecord[] }
  usage: {
    calls: number
    prompt_tokens: number
    completion_tokens: number
    total_tokens: number
    by_model: { model: string; tokens: number; calls: number }[]
  }
  gateway: GatewayStatus
}