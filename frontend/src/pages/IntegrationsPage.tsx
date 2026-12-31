import { useCallback, useEffect, useState } from 'react'
import { ApiError } from '../api/client'
import { deleteTool, fetchTools, registerTool, testTool } from '../api/workbench'
import { ConfirmDialog } from '../components/ConfirmDialog'
import type { ToolInfo } from '../types'

const EMPTY_FORM = { name: '', url: '', method: 'GET', description: '', requires_approval: false }

export function IntegrationsPage() {
  const [tools, setTools] = useState<ToolInfo[]>([])
  const [form, setForm] = useState({ ...EMPTY_FORM })
  const [notice, setNotice] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<string | null>(null)
  const [testTarget, setTestTarget] = useState<string | null>(null)
  const [testArgs, setTestArgs] = useState('{}')
  const [testResult, setTestResult] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      setTools(await fetchTools())
    } catch (err) {
      setNotice({ kind: 'error', text: err instanceof ApiError ? err.message : String(err) })
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  async function submit() {
    setBusy(true)
    setNotice(null)
    try {
      await registerTool({
        name: form.name.trim(),
        url: form.url.trim(),
        method: form.method,
        description: form.description,
        requires_approval: form.method === 'GET' ? form.requires_approval : true,
      })
      setNotice({ kind: 'ok', text: `工具 ${form.name} 已注册。` })
      setForm({ ...EMPTY_FORM })
      await refresh()
    } catch (err) {
      setNotice({ kind: 'error', text: err instanceof ApiError ? err.message : String(err) })
    } finally {
      setBusy(false)
    }
  }

  async function runTest(approved: boolean) {
    if (!testTarget) return
    setBusy(true)
    setTestResult(null)
    try {
      const args = JSON.parse(testArgs) as Record<string, unknown>
      const result = await testTool(testTarget, args, approved)
      setTestResult(JSON.stringify(result, null, 2).slice(0, 2000))
    } catch (err) {
      setTestResult(err instanceof ApiError ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="integrations-page">
      {notice ? (
        <div className={notice.kind === 'ok' ? 'banner ok' : 'banner danger'}>{notice.text}</div>
      ) : null}

      <div className="card">
        <h2>注册 HTTP 工具</h2>
        <p className="muted">
          Agent 只能调用已注册且主机在白名单（WORKBENCH_TOOL_ALLOWED_HOSTS）内的工具；非 GET 工具默认需要人工审批。
        </p>
        <div className="tool-form">
          <input className="input" placeholder="工具名（小写字母/数字/下划线）" value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <select className="input method" value={form.method}
            onChange={(e) => setForm({ ...form, method: e.target.value })}>
            {['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].map((m) => <option key={m}>{m}</option>)}
          </select>
          <input className="input url" placeholder="https://api.example.com/endpoint（可含 {param} 模板）" value={form.url}
            onChange={(e) => setForm({ ...form, url: e.target.value })} />
          <input className="input" placeholder="描述（会展示给 Agent）" value={form.description}
            onChange={(e) => setForm({ ...form, description: e.target.value })} />
          <button type="button" className="btn primary" disabled={busy || !form.name || !form.url} onClick={() => void submit()}>
            注册
          </button>
        </div>
      </div>

      <div className="card">
        <div className="card-head">
          <h2>工具注册表（{tools.length}）</h2>
          <button type="button" className="btn small" onClick={() => void refresh()}>刷新</button>
        </div>
        <table className="table">
          <thead>
            <tr><th>名称</th><th>类型</th><th>描述</th><th>审批</th><th>操作</th></tr>
          </thead>
          <tbody>
            {tools.map((tool) => (
              <tr key={tool.id}>
                <td><strong>{tool.name}</strong></td>
                <td><span className="tag">{tool.kind}</span></td>
                <td className="muted">{tool.description || String(tool.config.url ?? '')}</td>
                <td>{tool.requires_approval ? <span className="pill warn">需审批</span> : <span className="pill ok">免审批</span>}</td>
                <td>
                  <div className="btn-row">
                    <button type="button" className="btn small" onClick={() => { setTestTarget(tool.name); setTestArgs('{}'); setTestResult(null) }}>测试</button>
                    {tool.kind === 'http' ? (
                      <button type="button" className="btn small danger" onClick={() => setDeleteTarget(tool.name)}>删除</button>
                    ) : null}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {testTarget ? (
        <div className="card">
          <div className="card-head">
            <h2>测试工具 {testTarget}</h2>
            <button type="button" className="btn small" onClick={() => setTestTarget(null)}>关闭</button>
          </div>
          <textarea className="input textarea" rows={3} value={testArgs} onChange={(e) => setTestArgs(e.target.value)} />
          <div className="btn-row" style={{ marginTop: 8 }}>
            <button type="button" className="btn primary small" disabled={busy} onClick={() => void runTest(false)}>执行</button>
            <button type="button" className="btn small" disabled={busy} onClick={() => void runTest(true)}>带审批执行</button>
          </div>
          {testResult ? <pre className="result-box">{testResult}</pre> : null}
        </div>
      ) : null}

      {deleteTarget ? (
        <ConfirmDialog
          title={`删除工具 ${deleteTarget}？`}
          description="删除后 Agent 将无法再调用该工具。"
          busy={busy}
          onCancel={() => setDeleteTarget(null)}
          onConfirm={() => {
            const target = deleteTarget
            setBusy(true)
            void deleteTool(target)
              .then(() => { setNotice({ kind: 'ok', text: `工具 ${target} 已删除。` }); setDeleteTarget(null); return refresh() })
              .catch((err: unknown) => setNotice({ kind: 'error', text: err instanceof ApiError ? err.message : String(err) }))
              .finally(() => setBusy(false))
          }}
        />
      ) : null}
    </section>
  )
}