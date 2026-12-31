import { useCallback, useEffect, useState } from 'react'
import { ApiError } from '../api/client'
import { createRun, fetchRuns } from '../api/workbench'
import { RunDetail, RUN_STATUS_LABEL, runStatusPill } from '../components/RunDetail'
import type { RunRecord } from '../types'

export function TasksPage() {
  const [goal, setGoal] = useState('')
  const [runs, setRuns] = useState<RunRecord[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      setRuns(await fetchRuns(20))
    } catch {
      // dashboard-level errors are surfaced elsewhere
    }
  }, [])

  useEffect(() => {
    void refresh()
    const timer = setInterval(() => void refresh(), 5000)
    return () => clearInterval(timer)
  }, [refresh])

  async function submit() {
    const text = goal.trim()
    if (!text) return
    setBusy(true)
    setNotice(null)
    try {
      const run = await createRun(text)
      setSelected(run.id)
      setGoal('')
      await refresh()
    } catch (err) {
      setNotice(err instanceof ApiError ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="tasks-page">
      <div className="card">
        <h2>新建任务</h2>
        <p className="muted">指挥 Agent 会拆解目标、派工给 Worker（调研/分析/写作/编码），并汇总交付。</p>
        <textarea
          className="input textarea"
          rows={3}
          placeholder="例如：调研 Ollama 与 llama.cpp 的差异，输出一份对比简报"
          value={goal}
          onChange={(event) => setGoal(event.target.value)}
          disabled={busy}
        />
        <div className="btn-row" style={{ marginTop: 10 }}>
          <button type="button" className="btn primary" disabled={busy || !goal.trim()} onClick={() => void submit()}>
            {busy ? '提交中…' : '提交给指挥 Agent'}
          </button>
        </div>
        {notice ? <div className="banner danger" style={{ marginTop: 10 }}>{notice}</div> : null}
      </div>

      <div className="tasks-columns">
        <div className="card">
          <h2>最近运行</h2>
          <ul className="run-list">
            {runs.map((run) => (
              <li key={run.id}>
                <button
                  type="button"
                  className={run.id === selected ? 'run-item active' : 'run-item'}
                  onClick={() => setSelected(run.id)}
                >
                  <span className={runStatusPill(run.status)}>{RUN_STATUS_LABEL[run.status]}</span>
                  <span className="run-title">{run.title || run.goal.slice(0, 30)}</span>
                </button>
              </li>
            ))}
            {runs.length === 0 ? <li className="muted">暂无运行。</li> : null}
          </ul>
        </div>
        <div className="card">
          <RunDetail runId={selected} />
        </div>
      </div>
    </section>
  )
}