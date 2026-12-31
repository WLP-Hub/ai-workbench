import { useCallback, useEffect, useState } from 'react'
import { fetchRuns } from '../api/workbench'
import { RunDetail, RUN_STATUS_LABEL, runStatusPill } from '../components/RunDetail'
import type { RunRecord } from '../types'

export function RunsPage() {
  const [runs, setRuns] = useState<RunRecord[]>([])
  const [selected, setSelected] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      setRuns(await fetchRuns(100))
    } catch {
      // ignore transient errors
    }
  }, [])

  useEffect(() => {
    void refresh()
    const timer = setInterval(() => void refresh(), 6000)
    return () => clearInterval(timer)
  }, [refresh])

  return (
    <section className="tasks-page">
      <div className="card">
        <div className="card-head">
          <h2>运行历史（{runs.length}）</h2>
          <button type="button" className="btn small" onClick={() => void refresh()}>刷新</button>
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>标题</th>
              <th>状态</th>
              <th>Token</th>
              <th>创建时间</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((run) => (
              <tr
                key={run.id}
                className={run.id === selected ? 'row-active' : ''}
                onClick={() => setSelected(run.id)}
                style={{ cursor: 'pointer' }}
              >
                <td>{run.title || run.goal.slice(0, 40)}</td>
                <td><span className={runStatusPill(run.status)}>{RUN_STATUS_LABEL[run.status]}</span></td>
                <td>{run.stats?.tokens_used ?? '—'}</td>
                <td className="muted">{run.created_at.replace('T', ' ').replace('Z', '')}</td>
              </tr>
            ))}
            {runs.length === 0 ? (
              <tr><td colSpan={4} className="muted">暂无运行记录。</td></tr>
            ) : null}
          </tbody>
        </table>
      </div>
      <div className="card">
        <RunDetail runId={selected} />
      </div>
    </section>
  )
}