import { useCallback, useEffect, useState } from 'react'
import { ApiError } from '../api/client'
import { fetchDashboard } from '../api/workbench'
import type { DashboardData } from '../types'
import { RUN_STATUS_LABEL, runStatusPill } from '../components/RunDetail'
import type { RunStatus } from '../types'

export function DashboardPage() {
  const [data, setData] = useState<DashboardData | null>(null)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      setData(await fetchDashboard())
      setError(null)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err))
    }
  }, [])

  useEffect(() => {
    void refresh()
    const timer = setInterval(() => void refresh(), 6000)
    return () => clearInterval(timer)
  }, [refresh])

  if (error) return <div className="banner danger">{error}</div>
  if (!data) return <p className="muted">加载中…</p>

  const { service, models, runs, usage, gateway } = data
  return (
    <section className="dashboard">
      <div className="card">
        <h2>Ollama 服务</h2>
        <div className="status-row">
          <span className={service.api_online ? 'pill ok' : 'pill danger'}>
            {service.api_online ? 'API 在线' : 'API 离线'}
          </span>
          <span className="pill muted">
            {service.ownership === 'launchd' ? 'launchd 托管' : service.ownership === 'external' ? '外部/宿主机' : '未运行'}
          </span>
          {service.version ? <span className="muted">v{service.version}</span> : null}
        </div>
        {service.conflict && service.message ? <p className="conflict-note">⚠ {service.message}</p> : null}
      </div>

      <div className="card">
        <h2>模型与驻留</h2>
        <p>已安装 <strong>{models.total}</strong> 个模型 · 当前驻留 <strong>{models.resident.length}</strong> 个</p>
        {models.resident.length > 0 ? (
          <ul className="muted">
            {models.resident.map((m) => (
              <li key={m.name}>{m.name}（{(m.resident!.size_vram_bytes / 1e9).toFixed(2)} GB）</li>
            ))}
          </ul>
        ) : <p className="muted">无模型驻留，内存空闲。</p>}
      </div>

      <div className="card">
        <h2>多 Agent 运行</h2>
        <p>累计 <strong>{runs.total}</strong> 次运行</p>
        <div className="status-row">
          {Object.entries(runs.by_status).map(([status, count]) => (
            <span key={status} className={runStatusPill(status as RunStatus)}>
              {RUN_STATUS_LABEL[status as RunStatus] ?? status} {count}
            </span>
          ))}
        </div>
        {runs.recent.length > 0 ? (
          <ul className="muted">
            {runs.recent.map((r) => <li key={r.id}>{r.title || r.goal.slice(0, 40)}</li>)}
          </ul>
        ) : null}
      </div>

      <div className="card">
        <h2>模型网关与用量</h2>
        <p className="muted">
          {gateway.provider} · 模型组 {Object.keys(gateway.groups).join(' / ')} · 调用 {usage.calls} 次 ·
          Token 合计 {usage.total_tokens}
        </p>
        {usage.by_model.length > 0 ? (
          <ul className="muted">
            {usage.by_model.slice(0, 5).map((m) => (
              <li key={m.model}>{m.model}：{m.tokens} tokens / {m.calls} 次</li>
            ))}
          </ul>
        ) : null}
      </div>
    </section>
  )
}