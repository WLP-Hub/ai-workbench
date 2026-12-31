import { useCallback, useEffect, useState } from 'react'
import { ApiError } from '../api/client'
import { approveRun, cancelRun, fetchRun, subscribeRun } from '../api/workbench'
import type { RunEvent, RunRecord, RunStatus } from '../types'

export const RUN_STATUS_LABEL: Record<RunStatus, string> = {
  pending: '排队中',
  running: '运行中',
  awaiting_approval: '待审批',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

export function runStatusPill(status: RunStatus): string {
  if (status === 'succeeded') return 'pill ok'
  if (status === 'failed' || status === 'cancelled') return 'pill danger'
  if (status === 'awaiting_approval') return 'pill warn'
  return 'pill muted'
}

function eventSummary(event: RunEvent): string {
  const p = event.payload
  switch (event.type) {
    case 'plan.ready':
      return `拆解为 ${(p.subtasks as unknown[])?.length ?? 0} 个子任务`
    case 'plan.fallback':
      return `计划降级：${String(p.reason ?? '').slice(0, 80)}`
    case 'worker.started':
      return `开始子任务 ${String(p.task_id ?? '')}`
    case 'worker.tool_call':
      return `调用工具 ${String(p.tool ?? '')}`
    case 'worker.finished':
      return `子任务 ${String(p.task_id ?? '')} 完成（${String(p.chars ?? 0)} 字符）`
    case 'worker.failed':
      return `子任务失败：${String(p.error ?? '')}`
    case 'approval.requested':
      return `请求审批工具 ${String(p.tool ?? '')}`
    case 'approval.decided':
      return p.approved ? '人工批准' : `人工拒绝：${String(p.note ?? '')}`
    case 'run.finished':
      return '运行完成'
    case 'run.failed':
      return `运行失败：${String(p.error ?? '')}`
    default:
      return event.type
  }
}

export function RunDetail({ runId }: { runId: string | null }) {
  const [run, setRun] = useState<RunRecord | null>(null)
  const [events, setEvents] = useState<RunEvent[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    if (!runId) return
    try {
      setRun(await fetchRun(runId))
      setError(null)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err))
    }
  }, [runId])

  useEffect(() => {
    setEvents([])
    setRun(null)
    if (!runId) return
    void load()
    const dispose = subscribeRun(
      runId,
      (event) => setEvents((prev) => [...prev, event]),
      (status) => setRun((prev) => (prev ? { ...prev, ...status } : prev)),
    )
    return dispose
  }, [runId, load])

  if (!runId) return <p className="muted">选择或创建一个运行以查看详情。</p>
  if (error) return <div className="banner danger">{error}</div>
  if (!run) return <p className="muted">加载中…</p>

  const active = ['pending', 'running', 'awaiting_approval'].includes(run.status)
  const pendingApproval = [...events].reverse().find((e) => e.type === 'approval.requested')

  async function act(fn: () => Promise<unknown>) {
    setBusy(true)
    try {
      await fn()
      await load()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="run-detail">
      <div className="card-head">
        <h3>{run.title || run.goal.slice(0, 40)}</h3>
        <div className="btn-row">
          <span className={runStatusPill(run.status)}>{RUN_STATUS_LABEL[run.status]}</span>
          {active ? (
            <button type="button" className="btn small danger" disabled={busy}
              onClick={() => void act(() => cancelRun(run.id))}>
              取消运行
            </button>
          ) : null}
        </div>
      </div>
      <p className="muted goal-text">目标：{run.goal}</p>
      {run.stats?.tokens_used !== undefined ? (
        <p className="muted">Token 用量：{run.stats.tokens_used} · Worker 数：{run.stats.workers ?? '—'}</p>
      ) : null}

      {run.status === 'awaiting_approval' && pendingApproval ? (
        <div className="approval-box">
          <strong>⚠ 需要人工审批</strong>
          <p className="muted">
            工具 {String(pendingApproval.payload.tool)} · 参数{' '}
            {JSON.stringify(pendingApproval.payload.args)}
          </p>
          <div className="btn-row">
            <button type="button" className="btn primary small" disabled={busy}
              onClick={() => void act(() => approveRun(run.id, true))}>
              批准执行
            </button>
            <button type="button" className="btn danger small" disabled={busy}
              onClick={() => void act(() => approveRun(run.id, false, '人工拒绝'))}>
              拒绝
            </button>
          </div>
        </div>
      ) : null}

      <h4>运行轨迹</h4>
      <ul className="timeline">
        {events.map((event, index) => (
          <li key={event.id ?? index}>
            <span className="muted">{event.ts?.replace('T', ' ').replace('Z', '') ?? ''}</span>
            <span className="tag">{event.agent || 'system'}</span>
            {eventSummary(event)}
          </li>
        ))}
        {events.length === 0 ? <li className="muted">等待事件…</li> : null}
      </ul>

      {run.error ? <div className="banner danger">{run.error}</div> : null}
      {run.result ? (
        <>
          <h4>最终交付</h4>
          <pre className="result-box">{run.result}</pre>
        </>
      ) : null}
    </div>
  )
}