import { useEffect, useState } from 'react'
import { NAV_ITEMS, type PageKey } from './types'
import { onUnauthorized, setToken } from './api/client'
import { DashboardPage } from './pages/DashboardPage'
import { ModelsPage } from './pages/ModelsPage'
import { TasksPage } from './pages/TasksPage'
import { AgentsPage } from './pages/AgentsPage'
import { IntegrationsPage } from './pages/IntegrationsPage'
import { RunsPage } from './pages/RunsPage'
import { PlaceholderPage } from './components/PlaceholderPage'

function TokenGate({ onDone }: { onDone: () => void }) {
  const [value, setValue] = useState('')
  return (
    <div className="modal-backdrop">
      <div className="modal" role="dialog" aria-modal="true" aria-label="访问令牌">
        <h3>需要访问令牌</h3>
        <p className="muted">后端已启用鉴权（WORKBENCH_AUTH_TOKEN）。请输入令牌继续。</p>
        <input
          className="input"
          type="password"
          value={value}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && value.trim()) {
              setToken(value.trim())
              onDone()
            }
          }}
          placeholder="访问令牌"
        />
        <div className="modal-actions">
          <button
            type="button"
            className="btn primary"
            disabled={!value.trim()}
            onClick={() => {
              setToken(value.trim())
              onDone()
            }}
          >
            进入工作台
          </button>
        </div>
      </div>
    </div>
  )
}

export default function App() {
  const [page, setPage] = useState<PageKey>('dashboard')
  const [needToken, setNeedToken] = useState(false)
  const active = NAV_ITEMS.find((item) => item.key === page) ?? NAV_ITEMS[0]

  useEffect(() => {
    onUnauthorized(() => setNeedToken(true))
    return () => onUnauthorized(null)
  }, [])

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">AI Workbench</div>
        <nav className="nav-list">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.key}
              type="button"
              className={item.key === page ? 'nav active' : 'nav'}
              onClick={() => setPage(item.key)}
            >
              {item.label}
            </button>
          ))}
        </nav>
      </aside>
      <main className="main">
        <header className="topbar">
          <h1>{active.label}</h1>
          <span className="muted">方案 C · 本地多 Agent 工作台</span>
        </header>
        {page === 'dashboard' ? (
          <DashboardPage />
        ) : page === 'models' ? (
          <ModelsPage />
        ) : page === 'tasks' ? (
          <TasksPage />
        ) : page === 'agents' ? (
          <AgentsPage />
        ) : page === 'integrations' ? (
          <IntegrationsPage />
        ) : page === 'runs' ? (
          <RunsPage />
        ) : (
          <PlaceholderPage title={active.label} description={active.description} />
        )}
      </main>
      {needToken ? <TokenGate onDone={() => window.location.reload()} /> : null}
    </div>
  )
}