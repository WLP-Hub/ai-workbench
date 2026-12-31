# AI Workbench 技术文档

方案 C「薄控制台型」本地多 Agent 工作台。面向 Mac mini M4 / 16GB 单机场景：
Ollama 提供本地推理，工作台提供控制面（模型管理、模型网关、多 Agent 编排、工具集成、审计）。

- 版本：0.1.0（P1+P2+P3 已落地）
- 代码根目录：`ai-workbench/`
- 运行形态：宿主机开发模式（make）或 Docker 单容器部署（见运维文档）
- 相关文档：[README](../README.md) · [运维文档](operations.md) · [迭代方案](roadmap.md)

---

## 1. 总体架构

```text
┌────────────────────────── 前端 React + TS (Vite) ──────────────────────────┐
│ 总览 / 任务中心 / Agent 管理 / 模型管理 / 集成管理 / 运行轨迹              │
│ 类型化 API Client + SSE(EventSource) + Token 鉴权门                        │
└───────────────┬────────────────────────────────────────────────────────────┘
                │ /api/*（开发经 Vite 代理；Docker 由后端托管静态产物）
┌───────────────▼──────────────── FastAPI 控制面 ────────────────────────────┐
│ RequestId 中间件 → Auth 中间件(Bearer) → CORS → 路由 → 全局错误处理        │
│                                                                            │
│ services/models        OllamaClient(httpx) + LaunchdAdapter(launchctl)     │
│                        ModelManager：所有权判定/启停/生命周期/16GB 护栏    │
│ services/gateway       litellm.Router：模型组有序回退链 + Token 预算       │
│ services/orchestrator  LangGraph 显式图 plan→execute→aggregate             │
│                        指挥 Agent + 4 类 Worker + 审批/取消/事件持久化     │
│ services/integrations  工具注册表：内置安全工具 + HTTP 白名单 + 审批门禁   │
│ services/storage       SQLite：audit_events / runs / run_events / tools /  │
│                        model_usage（stdlib sqlite3 + 线程卸载）           │
└───────────────┬────────────────────────────────────────────────────────────┘
                │ OpenAI 兼容 / Ollama REST
        ┌───────▼────────┐          ┌──────────────────┐
        │ Ollama (宿主机) │          │ 云端 LLM（可选）  │
        │ 127.0.0.1:11434│          │ env 注入 API Key  │
        └────────────────┘          └──────────────────┘
```

关键决策：
- **进程所有权归 launchd**：工作台不杀外部进程；桌面 App 占用 11434 时如实报告 `external` 并拒绝启停（409）。
- **Docker 降级**：容器内无 launchctl，服务级启停返回 400 并提示在宿主机操作；模型级操作（加载/卸载/拉取/删除）经 `host.docker.internal:11434` 正常可用。
- **网关在进程内**（litellm.Router 库模式），不单独起 Proxy 进程，降低 16GB 机器常驻开销；云端 Key 只从环境变量读取。
- **思考模型默认 `think:false`**（qwen3 系列），避免推理 token 耗尽预算；可在 `config/gateway.yaml` 打开。

## 2. 目录结构

```text
ai-workbench/
├─ README.md                     # 项目主页（能力概览 / 快速开始 / 文档索引）
├─ Makefile / .env.example / .gitignore / .dockerignore
├─ config/gateway.yaml          # 模型组回退链、think 开关、云端模型
├─ data/                        # SQLite 与 agent_overrides.json（持久化目录）
├─ scripts/deploy.sh            # Docker 自愈部署脚本
├─ scripts/fetch_image.py       # 宿主机侧镜像下载兜底（断点续传+SHA256 校验+docker load）
├─ docker-compose.yml / Dockerfile
├─ docs/                        # technical.md / operations.md / roadmap.md
├─ backend/
│  ├─ pyproject.toml / uv.lock / .python-version
│  ├─ src/workbench/
│  │  ├─ main.py                # create_app/lifespan/中间件/静态托管
│  │  ├─ core/                  # config / logging(JSON+RequestId) / errors / auth
│  │  ├─ api/                   # router / deps / routes(health,models,gateway,runs,agents,tools,dashboard)
│  │  ├─ schemas/               # common / models / workbench（Pydantic）
│  │  └─ services/
│  │     ├─ models/             # ollama_client / launchd / manager / pulls
│  │     ├─ gateway/router.py   # ModelGateway + RunBudget
│  │     ├─ orchestrator/       # roles / engine / graph(LangGraph) / service / agents
│  │     ├─ integrations/registry.py
│  │     └─ storage/            # audit / stores(Run/Tool/Usage)
│  └─ tests/                    # 46 用例：单元 + API + 鉴权 + 编排
└─ frontend/
   ├─ vite.config.ts            # /api 代理 127.0.0.1:8000
   └─ src/
      ├─ api/                   # client(Token/ApiError) / models / workbench(SSE)
      ├─ components/            # StatusPill / ConfirmDialog / RunDetail
      ├─ pages/                 # Dashboard / Tasks / Agents / Models / Integrations / Runs
      └─ styles/global.css
```

## 3. API 参考（前缀 `/api`）

鉴权：设置 `WORKBENCH_AUTH_TOKEN` 后，除 `/api/health` 外均需 `Authorization: Bearer <token>`；
SSE（EventSource 无法带 header）可用 `?token=<token>`。未设置则免鉴权（本地单用户默认）。

### 系统
| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 存活探针（公开） |
| GET | `/dashboard` | 总览聚合：服务/模型/运行/用量/网关 |

### 模型管理
| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/models/service` | 服务状态：api_online/version/ownership(launchd\|external\|none)/conflict/launchd 详情 |
| POST | `/models/service/start` `/stop` `/restart` | launchd 启停重启（restart 优先 `kickstart -k` 原地重启，未加载时 bootstrap）；外部占用→409；容器内→400 |
| GET | `/models` | 模型清单（大小/参数/量化/驻留/大模型/嵌入标记） |
| GET | `/models/resident` | Ollama `/api/ps` 原始驻留信息 |
| POST | `/models/load` | `{name, keep_alive?}`；大模型护栏冲突→409 |
| POST | `/models/unload` | `{name}`；keep_alive=0 |
| POST | `/models/delete` | `{name, confirm:true}`；缺 confirm→400 |
| POST | `/models/pull` | `{name}`→202 返回任务；重复拉取→409 |
| GET | `/models/pulls` / `/models/pulls/{id}` | 拉取任务列表/详情 |
| GET | `/models/pulls/{id}/events` | SSE 进度流（终态后自动结束） |
| POST | `/models/pulls/{id}/cancel` | 取消拉取 |
| GET | `/models/audit?limit=` | 审计事件 |

### 网关
| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/gateway/status` | provider/模型组回退链/云端配置状态 |
| POST | `/gateway/chat` | `{target, messages[], temperature?, max_tokens?}` 直连对话（测试用） |

### 多 Agent 运行
| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/runs` | `{goal, title?}`→202；指挥 Agent 自动拆解执行 |
| GET | `/runs?limit=` / `/runs/{id}` | 运行列表/详情（含 result/stats） |
| GET | `/runs/{id}/events` | SSE：持久化事件 + 周期 `run.status`，终态结束 |
| POST | `/runs/{id}/cancel` | 取消（终态→409） |
| POST | `/runs/{id}/approve` | `{approved, note?}`；仅 awaiting_approval 有效 |

### Agent 与工具
| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/agents` | 角色列表（label/group/tools/system/enabled） |
| PUT | `/agents/{role}` | `{group?, system?, enabled?}`，持久化到 data/agent_overrides.json |
| GET | `/tools` | 工具注册表 |
| POST | `/tools` | 注册 HTTP 工具（主机必须在白名单；非 GET 默认需审批） |
| DELETE | `/tools/{name}` | 删除（内置工具不可删→400） |
| POST | `/tools/{name}/test` | `{args, approved?}` 试执行；需审批未批准→403 |

错误统一结构：`{"error": {"code", "message", "details"}}`；
code 包括 `bad_request/not_found/conflict/service_unavailable/upstream_error/budget_exceeded/approval_required/unauthorized/launchd_error`。

## 4. 多 Agent 协作机制

- **显式 LangGraph 图**：`plan → execute → aggregate`（MemorySaver checkpointer，thread_id=run_id）。
- **指挥 Agent**（supervisor 模型组）：输出 JSON 计划 `{subtasks:[{id,role,instruction,depends_on}]}`；
  校验角色/依赖/环/数量上限（默认 6）；解析失败自动降级为单 writer 子任务（`plan.fallback` 事件）。
- **Worker 角色**：researcher(fast) / analyst(default) / writer(writer) / coder(coder)，
  各自系统提示词、模型组、工具白名单；角色配置可在前端编辑并热生效。
- **执行**：依赖波次推进 + `worker_concurrency`（默认 2）信号量；Worker 失败不中断全局，
  失败说明进入汇总材料。
- **工具协议**：Worker 输出 ```json {"tool","args"} ``` 代码块触发工具；最多 `run_max_tool_rounds`（默认 2）轮。
- **审批**：`requires_approval` 工具触发 `approval.requested` 事件，运行置 `awaiting_approval`；
  人工批准/拒绝（超时默认 300s 自动拒绝）后继续。
- **护栏**：每运行 Token 预算（默认 60000，超出→failed/budget_exceeded）、运行超时（默认 600s）、
  可取消；所有事件落库 `run_events`，SSE 断线重连可回放（after_id 游标）。

## 5. 数据模型（SQLite，`data/workbench.db`）

| 表 | 关键字段 | 用途 |
|---|---|---|
| audit_events | ts/action/target/status/detail | 控制面写操作审计（追加式） |
| runs | id/goal/status/result/error/stats | 运行主记录 |
| run_events | run_id/ts/type/agent/payload | 运行轨迹（SSE 回放源） |
| tools | name/kind/config/requires_approval/enabled | 工具注册表 |
| model_usage | ts/model/agent/run_id/prompt_tokens/completion_tokens | 网关用量统计 |

全部使用绑定参数；sqlite3 经 `asyncio.to_thread` 卸载，避免阻塞事件循环。
`data/agent_overrides.json` 保存角色编辑覆盖。

## 6. 配置参考（环境变量，前缀 `WORKBENCH_`）

| 变量 | 默认 | 说明 |
|---|---|---|
| HOST / PORT | 127.0.0.1 / 8000 | 监听地址 |
| OLLAMA_BASE_URL | http://127.0.0.1:11434 | Docker 内用 http://host.docker.internal:11434 |
| DATABASE_URL | sqlite:///./data/workbench.db | 仅支持 sqlite:/// |
| AUTH_TOKEN | 空（免鉴权） | 设置后启用 Bearer 鉴权 |
| OLLAMA_LAUNCHD_LABEL / OLLAMA_PLIST_PATH | com.wlp.ollama / ~/Library/LaunchAgents/… | launchd 服务 |
| MODEL_KEEP_ALIVE | 5m | 加载默认驻留时长 |
| LARGE_MODEL_THRESHOLD_GB | 4.0 | 大模型护栏阈值（单驻留） |
| SERVICE_ACTION_WAIT_SECONDS | 20 | 启停后等待 API 上线窗口 |
| GATEWAY_CONFIG_PATH | config/gateway.yaml | 模型组配置 |
| GATEWAY_TIMEOUT_SECONDS | 120 | 单次推理超时 |
| RUN_MAX_SUBTASKS / RUN_MAX_TOOL_ROUNDS | 6 / 2 | 编排上限 |
| RUN_TOKEN_BUDGET / RUN_TIMEOUT_SECONDS | 60000 / 600 | 运行护栏 |
| WORKER_CONCURRENCY | 2 | Worker 并行度 |
| APPROVAL_TIMEOUT_SECONDS | 300 | 审批等待 |
| TOOL_ALLOWED_HOSTS | []（全拒） | HTTP 工具主机白名单，JSON 数组 |
| FRONTEND_DIST | frontend/dist | 存在 index.html 时后端托管前端 |

`config/gateway.yaml`：`local.think`（思考开关）、`groups`（有序回退链）、`cloud`（name/model/api_key_env/api_base）。
完整样例与默认值见项目根 `.env.example`；Docker 注入的关键变量见运维文档 §3。

## 6.1 模型组配置说明（`config/gateway.yaml`）

| 模型组 | 默认回退链 | 使用方 |
|---|---|---|
| `default` | qwen3:8b → qwen3:4b | 兜底目标 |
| `supervisor` | qwen3:8b → qwen3:4b | 指挥 Agent（计划/汇总） |
| `fast` | qwen3:4b | researcher 调研 Worker、轻量对话 |
| `coder` | qwen2.5-coder:7b → qwen3:8b | coder 编码 Worker |
| `writer` | qwen3:8b → qwen3:4b | writer 写作 Worker |

- 回退语义：组内按序尝试，首个失败自动切下一个（litellm.Router 负责超时与重试）。
- `local.think: false`：qwen3 等思考模型默认关闭 thinking，避免推理 token 耗尽预算；深度推理可改 `true`。
- `cloud`：可选云端条目，`api_key_env` 指向环境变量名，**密钥永不写入配置文件**。
- 本地 `api_base` 以 `WORKBENCH_OLLAMA_BASE_URL` 为准（env 优先），同一份配置可在宿主机与容器通用。

## 7. 安全模型

- 云端密钥仅环境变量注入，不落盘、不进前端；前端只持有会话级 Token（sessionStorage）。
- Agent 不能访问任意 URL：HTTP 工具必须注册 + 主机白名单（参数替换后二次校验）；非 GET 默认人工审批。
- calculator 使用 AST 白名单求值，禁止任意代码执行。
- 删除模型需 `confirm:true` + 前端二次确认弹窗；所有写操作留审计。
- 鉴权使用 `hmac.compare_digest` 恒时比较；CORS 显式 origin 列表。

## 8. 开发与测试

```bash
make install-backend install-frontend   # uv sync（清华镜像可覆盖 UV_INDEX）+ npm（npmmirror）
make backend                            # http://127.0.0.1:8000/docs
make frontend                           # http://127.0.0.1:5173
make check                              # pytest + tsc + vite build
```

测试覆盖（46 用例）：模型管理（所有权/护栏/生命周期/拉取/SSE）、网关（回退链/预算/用量）、
编排（计划解析/降级/依赖波次/工具轮/审批拒绝/运行成败/取消）、工具（白名单/AST 安全/审批）、
鉴权（401/Bearer/query token/公开路径）、API 错误结构。
测试使用 Fake Ollama/launchd/gateway，不依赖真实模型；`--basetemp` 指向项目内目录。

真实冒烟记录（2026-12-31，Mac mini M4 16GB）：
- `fast` 组聊天返回正常内容（think:false，29 completion tokens）。
- 完整运行「Mac mini 本地大模型优势简报」：6 Worker 全部完成，汇总成稿，8224 tokens，status=succeeded。
- 大模型护栏：qwen3:8b 驻留时加载 qwen2.5-coder:7b 被 409 拦截；卸载后显存释放。
- Docker 部署：单容器 healthy（127.0.0.1:8080），容器内访问宿主机 Ollama、前端托管、网关聊天、
  持久化（注册工具→重启容器→数据仍在）、容器内 GitHub HTTP 工具返回 200 均验证通过。

## 9. 部署拓扑与持久化

```text
宿主机 macOS（Mac mini M4）
├─ Ollama（launchd: com.wlp.ollama 或桌面 App）── 127.0.0.1:11434
├─ Docker Desktop
│  └─ 容器 ai-workbench（127.0.0.1:8080 → 8000）
│     ├─ /app/data            ← 命名卷 workbench-data（SQLite / 角色覆盖）
│     └─ /app/config/gateway.yaml ← 只读 bind mount（改后需重启容器）
└─ 数据卷 workbench-data（持久化，重建容器不丢）
```

| 数据 | 位置（容器内） | 持久化方式 | 说明 |
|---|---|---|---|
| SQLite（审计/运行/事件/工具/用量） | `/app/data/workbench.db` | 命名卷 `workbench-data` | 重建容器不丢 |
| 角色编辑覆盖 | `/app/data/agent_overrides.json` | 命名卷 | 前端 Agent 管理页写入 |
| 网关配置 | `/app/config/gateway.yaml` | 只读 bind mount | 宿主机文件即真相源 |
| Ollama 模型库 | 宿主机 `~/.ollama` | 宿主机 | 不在容器内，重建不丢 |

- 容器以 `host.docker.internal:host-gateway`（compose `extra_hosts`）访问宿主机 Ollama。
- 端口仅绑定 `127.0.0.1`；对外暴露须自行加 TLS 反向代理（规划见 roadmap M4）。
- 镜像构建：前端由 `deploy.sh` 在宿主机构建（`frontend/dist`），后端单阶段 `python:3.13-slim`；
  受限网络下基础镜像三级回退，详见运维文档 §3。

## 10. 前端页面一览

| 页面 | 路由/入口（侧栏） | 核心功能 |
|---|---|---|
| 总览 Dashboard | 总览 | 服务/模型/运行/用量/网关聚合状态实时展示 |
| 任务中心 Tasks | 任务中心 | 提交目标 → 实时轨迹（SSE）→ 审批横幅 → 成稿结果 |
| 运行轨迹 Runs | 运行轨迹 | 多 Agent 运行记录、审计与回放 |
| Agent 管理 Agents | Agent 管理 | 4 类角色：模型组、系统提示词、启用开关（热生效并持久化） |
| 模型管理 Models | 模型管理 | 服务状态卡+启停、模型表格、拉取进度条、加载/卸载、删除二次确认、审计列表 |
| 集成管理 Integrations | 集成管理 | HTTP 工具注册/删除/试运行、主机白名单说明 |
| 令牌门 | 全局 | 启用鉴权后首次访问输入令牌（sessionStorage） |