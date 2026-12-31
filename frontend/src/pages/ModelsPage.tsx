import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from '../api/client'
import * as api from '../api/models'
import { ConfirmDialog } from '../components/ConfirmDialog'
import type { AuditEvent, ModelInfo, PullJobState, ServiceStatus } from '../types'

function errorMessage(err: unknown): string {
  return err instanceof ApiError ? err.message : String(err)
}

const OWNERSHIP_LABEL: Record<ServiceStatus['ownership'], string> = {
  launchd: 'launchd 托管',
  external: '外部进程占用',
  none: '未运行',
}

const PULL_STATUS_LABEL: Record<PullJobState['status'], string> = {
  running: '拉取中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

function gb(bytes: number): string {
  return `${(bytes / 1e9).toFixed(2)} GB`
}

export function ModelsPage() {
  const [service, setService] = useState<ServiceStatus | null>(null)
  const [models, setModels] = useState<ModelInfo[]>([])
  const [audit, setAudit] = useState<AuditEvent[]>([])
  const [pullJob, setPullJob] = useState<PullJobState | null>(null)
  const [pullName, setPullName] = useState('')
  const [notice, setNotice] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<string | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const unsubscribe = useRef<(() => void) | null>(null)

  const refresh = useCallback(async () => {
    try {
      const [status, list, events] = await Promise.all([
        api.fetchServiceStatus(),
        api.fetchModels(),
        api.fetchAudit(12),
      ])
      setService(status)
      setModels(list)
      setAudit(events)
      setLoadError(null)
    } catch (err) {
      setLoadError(errorMessage(err))
    }
  }, [])

  useEffect(() => {
    void refresh()
    const timer = setInterval(() => void refresh(), 5000)
    return () => clearInterval(timer)
  }, [refresh])

  useEffect(() => () => unsubscribe.current?.(), [])

  async function runAction(key: string, fn: () => Promise<unknown>) {
    setBusy(key)
    setNotice(null)
    try {
      const result = await fn()
      const message =
        typeof result === 'object' &&
        result !== null &&
        'message' in result &&
        typeof (result as { message: unknown }).message === 'string'
          ? (result as { message: string }).message
          : '操作完成。'
      setNotice({ kind: 'ok', text: message })
      await refresh()
    } catch (err) {
      setNotice({ kind: 'error', text: errorMessage(err) })
    } finally {
      setBusy(null)
    }
  }

  async function handlePull() {
    const name = pullName.trim()
    if (!name) return
    setBusy('pull')
    setNotice(null)
    try {
      const job = await api.startPull(name)
      setPullJob(job)
      unsubscribe.current?.()
      unsubscribe.current = api.subscribePull(
        job.id,
        (next) => {
          setPullJob(next)
          if (next.status !== 'running') {
            void refresh()
            if (next.status === 'succeeded') {
              setNotice({ kind: 'ok', text: `${next.name} 拉取完成。` })
            } else if (next.status === 'failed') {
              setNotice({ kind: 'error', text: next.error ?? '拉取失败。' })
            }
          }
        },
        (message) => setNotice({ kind: 'error', text: message }),
      )
    } catch (err) {
      setNotice({ kind: 'error', text: errorMessage(err) })
    } finally {
      setBusy(null)
    }
  }

  const externalOwner = service?.ownership === 'external'
  const serviceBusy = busy === 'service'

  return (
    <section className="models-page">
      {notice ? (
        <div className={notice.kind === 'ok' ? 'banner ok' : 'banner danger'}>{notice.text}</div>
      ) : null}
      {loadError ? <div className="banner danger">{loadError}</div> : null}

      <div className="card">
        <div className="card-head">
          <h2>Ollama 服务</h2>
          <div className="btn-row">
            <button
              type="button"
              className="btn primary"
              disabled={serviceBusy || externalOwner || service?.api_online}
              title={externalOwner ? '端口被外部进程占用，请先退出 Ollama 桌面 App' : undefined}
              onClick={() => void runAction('service', api.startService)}
            >
              启动
            </button>
            <button
              type="button"
              className="btn"
              disabled={serviceBusy || !service?.api_online}
              onClick={() => void runAction('service', api.stopService)}
            >
              停止
            </button>
            <button
              type="button"
              className="btn"
              disabled={serviceBusy || externalOwner}
              title={externalOwner ? '端口被外部进程占用，请先退出 Ollama 桌面 App' : undefined}
              onClick={() => void runAction('service', api.restartService)}
            >
              重启
            </button>
          </div>
        </div>
        {service ? (
          <>
            <div className="status-row">
              <span className={service.api_online ? 'pill ok' : 'pill danger'}>
                {service.api_online ? 'API 在线' : 'API 离线'}
              </span>
              <span
                className={
                  service.ownership === 'launchd'
                    ? 'pill ok'
                    : service.ownership === 'external'
                      ? 'pill danger'
                      : 'pill muted'
                }
              >
                {OWNERSHIP_LABEL[service.ownership]}
              </span>
              {service.version ? <span className="muted">v{service.version}</span> : null}
              <span className="muted">launchd：{service.launchd.state}</span>
              {service.launchd.runs !== null ? (
                <span className="muted">启动次数 {service.launchd.runs}</span>
              ) : null}
              {service.launchd.last_exit_code ? (
                <span className="muted">上次退出码 {service.launchd.last_exit_code}</span>
              ) : null}
            </div>
            {service.conflict && service.message ? (
              <p className="conflict-note">⚠ {service.message}</p>
            ) : null}
          </>
        ) : (
          <p className="muted">加载中…</p>
        )}
      </div>

      <div className="card">
        <h2>拉取模型</h2>
        <div className="pull-form">
          <input
            className="input"
            placeholder="模型名，如 qwen3:4b 或 hf.co/用户名/模型"
            value={pullName}
            onChange={(event) => setPullName(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') void handlePull()
            }}
            disabled={busy === 'pull' || pullJob?.status === 'running'}
          />
          <button
            type="button"
            className="btn primary"
            disabled={busy === 'pull' || !pullName.trim() || pullJob?.status === 'running'}
            onClick={() => void handlePull()}
          >
            拉取
          </button>
        </div>
        {pullJob ? (
          <div className="pull-progress">
            <div className="pull-progress-head">
              <span>
                {pullJob.name} · {PULL_STATUS_LABEL[pullJob.status]}
                {pullJob.progress?.status ? ` · ${pullJob.progress.status}` : ''}
              </span>
              {pullJob.status === 'running' ? (
                <button
                  type="button"
                  className="btn small"
                  onClick={() => void runAction('cancel-pull', () => api.cancelPull(pullJob.id))}
                >
                  取消
                </button>
              ) : null}
            </div>
            <div className="progress-track">
              <div
                className={pullJob.status === 'failed' ? 'progress-fill danger' : 'progress-fill'}
                style={{ width: `${pullJob.progress?.percent ?? (pullJob.status === 'succeeded' ? 100 : 0)}%` }}
              />
            </div>
            {pullJob.progress?.percent !== null && pullJob.progress?.percent !== undefined ? (
              <span className="muted">{pullJob.progress.percent}%</span>
            ) : null}
            {pullJob.error ? <p className="conflict-note">{pullJob.error}</p> : null}
          </div>
        ) : null}
      </div>

      <div className="card">
        <div className="card-head">
          <h2>本地模型（{models.length}）</h2>
          <button type="button" className="btn small" onClick={() => void refresh()}>
            刷新
          </button>
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>模型</th>
              <th>大小</th>
              <th>参数</th>
              <th>量化</th>
              <th>驻留</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {models.map((model) => (
              <tr key={model.name}>
                <td>
                  <span className="model-name">{model.name}</span>
                  {model.is_large ? <span className="tag">大模型</span> : null}
                  {model.is_embedding ? <span className="tag">嵌入</span> : null}
                </td>
                <td>{model.size_gb.toFixed(2)} GB</td>
                <td>{model.parameter_size ?? '—'}</td>
                <td>{model.quantization_level ?? '—'}</td>
                <td>
                  {model.resident ? (
                    <span className="pill ok">
                      驻留 {gb(model.resident.size_vram_bytes || model.resident.size_bytes)}
                    </span>
                  ) : (
                    <span className="muted">—</span>
                  )}
                </td>
                <td>
                  <div className="btn-row">
                    <button
                      type="button"
                      className="btn small"
                      disabled={busy !== null || !service?.api_online}
                      onClick={() => void runAction(`load:${model.name}`, () => api.loadModel(model.name))}
                    >
                      {busy === `load:${model.name}` ? '加载中…' : '加载'}
                    </button>
                    <button
                      type="button"
                      className="btn small"
                      disabled={busy !== null || !model.resident}
                      onClick={() => void runAction(`unload:${model.name}`, () => api.unloadModel(model.name))}
                    >
                      {busy === `unload:${model.name}` ? '卸载中…' : '卸载'}
                    </button>
                    <button
                      type="button"
                      className="btn small danger"
                      disabled={busy !== null}
                      onClick={() => setDeleteTarget(model.name)}
                    >
                      删除
                    </button>
                  </div>
                </td>
              </tr>
            ))}
            {models.length === 0 ? (
              <tr>
                <td colSpan={6} className="muted">
                  {service?.api_online ? '暂无已安装模型。' : '服务离线，无法读取模型列表。'}
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
        <p className="muted guard-note">
          16GB 内存护栏：大模型（≥4GB）同一时间只允许一个驻留；加载第二个大模型前需先卸载当前大模型。
        </p>
      </div>

      <div className="card">
        <h2>最近操作（审计）</h2>
        {audit.length === 0 ? (
          <p className="muted">暂无记录。</p>
        ) : (
          <ul className="audit-list">
            {audit.map((event) => (
              <li key={event.id}>
                <span className="muted">{event.ts.replace('T', ' ').replace('Z', '')}</span>{' '}
                <strong>{event.action}</strong> {event.target}{' '}
                <span className={event.status === 'ok' ? 'pill ok' : 'pill danger'}>{event.status}</span>
              </li>
            ))}
          </ul>
        )}
      </div>

      {deleteTarget ? (
        <ConfirmDialog
          title={`删除模型 ${deleteTarget}？`}
          description="删除后模型文件将从本机移除，不可恢复；如需再次使用必须重新拉取。"
          busy={busy === `delete:${deleteTarget}`}
          onCancel={() => setDeleteTarget(null)}
          onConfirm={() => {
            const target = deleteTarget
            void runAction(`delete:${target}`, () => api.deleteModel(target)).then(() =>
              setDeleteTarget(null),
            )
          }}
        />
      ) : null}
    </section>
  )
}