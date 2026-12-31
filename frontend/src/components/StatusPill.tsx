import type { HealthResponse } from '../api/client'

interface StatusPillProps {
  health: HealthResponse | null
  error: string | null
  loading: boolean
}

export function StatusPill({ health, error, loading }: StatusPillProps) {
  if (loading) {
    return <span className="pill muted">检测中…</span>
  }
  if (error) {
    return <span className="pill danger">后端不可达</span>
  }
  if (health) {
    return <span className="pill ok">后端在线 · v{health.version}</span>
  }
  return <span className="pill muted">未知状态</span>
}