import { useCallback, useEffect, useState } from 'react'
import { ApiError } from '../api/client'
import { fetchAgents, fetchGatewayStatus, updateAgent } from '../api/workbench'
import type { AgentInfo, GatewayStatus } from '../types'

export function AgentsPage() {
  const [agents, setAgents] = useState<AgentInfo[]>([])
  const [gateway, setGateway] = useState<GatewayStatus | null>(null)
  const [editing, setEditing] = useState<string | null>(null)
  const [draft, setDraft] = useState<{ group: string; system: string }>({ group: '', system: '' })
  const [notice, setNotice] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null)
  const [busy, setBusy] = useState(false)

  const refresh = useCallback(async () => {
    try {
      const [list, status] = await Promise.all([fetchAgents(), fetchGatewayStatus()])
      setAgents(list)
      setGateway(status)
    } catch (err) {
      setNotice({ kind: 'error', text: err instanceof ApiError ? err.message : String(err) })
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  function startEdit(agent: AgentInfo) {
    setEditing(agent.role)
    setDraft({ group: agent.group, system: agent.system })
  }

  async function save(role: string) {
    setBusy(true)
    try {
      await updateAgent(role, { group: draft.group, system: draft.system })
      setNotice({ kind: 'ok', text: `角色 ${role} 已更新。` })
      setEditing(null)
      await refresh()
    } catch (err) {
      setNotice({ kind: 'error', text: err instanceof ApiError ? err.message : String(err) })
    } finally {
      setBusy(false)
    }
  }

  const groups = gateway ? Object.keys(gateway.groups) : []

  return (
    <section className="agents-page">
      {notice ? (
        <div className={notice.kind === 'ok' ? 'banner ok' : 'banner danger'}>{notice.text}</div>
      ) : null}
      <div className="card">
        <h2>指挥机制</h2>
        <p className="muted">
          指挥 Agent（Supervisor）负责拆解、派工、验收与汇总；下列 Worker 角色各自绑定模型组与工具白名单。
          模型组为有序回退链（见集成管理/网关状态）。
        </p>
        {gateway ? (
          <p className="muted">
            网关：{gateway.provider} · 模型组：{groups.join(' / ')} · 云端模型：
            {gateway.cloud.length === 0 ? '未配置' : gateway.cloud.map((c) => `${c.name}${c.configured ? '' : '(缺密钥)'}`).join(', ')}
          </p>
        ) : null}
      </div>
      {agents.map((agent) => (
        <div className="card" key={agent.role}>
          <div className="card-head">
            <h2>{agent.label}（{agent.role}）</h2>
            <div className="btn-row">
              <span className="pill muted">模型组 {agent.group}</span>
              <span className="pill muted">工具 {agent.tools.join(', ') || '无'}</span>
              {editing === agent.role ? (
                <>
                  <button type="button" className="btn small" disabled={busy} onClick={() => setEditing(null)}>取消</button>
                  <button type="button" className="btn primary small" disabled={busy} onClick={() => void save(agent.role)}>保存</button>
                </>
              ) : (
                <button type="button" className="btn small" onClick={() => startEdit(agent)}>编辑</button>
              )}
            </div>
          </div>
          {editing === agent.role ? (
            <>
              <label className="field-label">模型组</label>
              <select className="input" value={draft.group} onChange={(e) => setDraft({ ...draft, group: e.target.value })}>
                {[...new Set([...groups, draft.group])].map((g) => (
                  <option key={g} value={g}>{g}</option>
                ))}
              </select>
              <label className="field-label">系统提示词</label>
              <textarea className="input textarea" rows={5} value={draft.system}
                onChange={(e) => setDraft({ ...draft, system: e.target.value })} />
            </>
          ) : (
            <p className="muted system-text">{agent.system}</p>
          )}
        </div>
      ))}
    </section>
  )
}