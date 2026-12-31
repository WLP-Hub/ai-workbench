# AI Workbench

> 本地优先的多 Agent AI 工作台 —— 一个面向 **Mac mini M4 / 16GB** 单机场景的「薄控制台型」（方案 C）实现。

把本地模型管理、模型网关、指挥式多 Agent 编排、外部工具接入与审计收敛到一个控制面里：
**Ollama 负责推理，工作台负责全部管控。**

- 后端：FastAPI + LangGraph + LiteLLM（进程内库模式）+ SQLite
- 前端：React 18 + TypeScript + Vite（6 个功能页）
- 部署：开发模式 `make` 或 Docker 单容器持久化部署（`./scripts/deploy.sh`）

---

## 核心能力

| 模块 | 能力 |
|---|---|
| **本地模型管理** | 服务状态（`api_online / launchd / external / conflict`）、启停重启、模型列表/拉取（SSE 进度+取消）/加载/卸载/删除（二次确认）、驻留监控、16GB 大模型单驻留护栏、全部写操作审计 |
| **模型网关** | 5 个模型组（default/supervisor/fast/coder/writer）有序回退链、每运行 Token 预算、用量统计、思考模型默认 `think:false`、云端模型可配置回退（Key 仅环境变量） |
| **多 Agent 编排** | LangGraph 显式图 `plan → execute → aggregate`；指挥 Agent 拆解/派工/验收/汇总；4 类 Worker（researcher / analyst / writer / coder）独立模型组、提示词与工具白名单；依赖波次并行、人工审批门禁、取消、超时/预算护栏 |
| **工具集成** | 工具注册表、HTTP 主机白名单（参数替换后二次校验）、非 GET 默认人工审批、内置 AST 安全计算器与时钟、工具试运行 |
| **运行与存储** | SQLite 五表（`audit_events / runs / run_events / tools / model_usage`）；运行轨迹事件落库，SSE 断线可回放（`after_id` 游标）；历史运行可回放 |
| **安全** | 可选 Bearer Token（SSE 支持 `?token=`）、恒时比较、CORS 显式白名单、密钥不落盘不进前端、所有写操作审计 |
| **容器化** | 单容器同时托管前端与 API、命名卷持久化（重建不丢数据）、自愈部署脚本（环境检测/端口冲突换端口/源回退/镜像三级兜底/健康检查） |

## 架构

```text
┌────────────────────── 前端 React + TS (Vite) ──────────────────────┐
│ 总览 / 任务中心 / Agent 管理 / 模型管理 / 集成管理 / 运行轨迹      │
└──────────────┬─────────────────────────────────────────────────────┘
               │ /api/*（开发经 Vite 代理；Docker 由后端托管静态产物）
┌──────────────▼──────────────── FastAPI 控制面 ─────────────────────┐
│ RequestId → Auth(Bearer) → CORS → 路由 → 全局错误处理              │
│                                                                    │
│ models        OllamaClient + LaunchdAdapter + ModelManager         │
│ gateway       litellm.Router：回退链 + 预算 + 用量                 │
│ orchestrator  LangGraph 图：指挥 Agent + Worker + 审批 + 事件       │
│ integrations  工具注册表：白名单 + 审批门禁                         │
│ storage       SQLite（审计 / 运行 / 事件 / 工具 / 用量）            │
└──────┬──────────────────────────────────────────┬──────────────────┘
       │ Ollama REST / OpenAI 兼容                  │ HTTP 工具
┌──────▼──────────────┐                    ┌───────▼─────────────────┐
│ Ollama（宿主机）     │                    │ 外部 API（白名单主机）   │
│ 127.0.0.1:11434     │                    │ 云端 LLM（可选）         │
└─────────────────────┘                    └─────────────────────────┘
```

关键设计决策：
- **进程所有权归 launchd**：工作台不杀外部进程；桌面 App 占用 11434 时如实报告 `external` 并拒绝启停（409）。
- **网关在进程内**：不起独立 Proxy 进程，降低 16GB 机器常驻开销。
- **Docker 降级**：容器内无 launchctl，服务级启停返回 400（宿主机操作）；模型级操作经 `host.docker.internal:11434` 正常可用。

## 快速开始

### Docker 部署（推荐常驻）

```bash
cd ai-workbench
./scripts/deploy.sh              # 自愈部署：检测→构建→启动→健康检查
./scripts/deploy.sh --down       # 停止并移除容器（数据卷保留）
./scripts/deploy.sh --rebuild    # 强制重建镜像
./scripts/deploy.sh --logs       # 查看容器日志
```

访问 **http://127.0.0.1:8080**（API 文档 `/docs`）。Ollama 留在宿主机，模型库不丢。

前置条件：Docker Desktop 运行中；宿主机 Ollama 在线（默认 `127.0.0.1:11434`）。

### 宿主机开发模式

```bash
cd ai-workbench
make install-backend install-frontend   # uv sync + npm install（国内镜像可覆盖）
make backend                            # http://127.0.0.1:8000/docs
make frontend                           # http://127.0.0.1:5173
make check                              # pytest + tsc + vite build
```

需要 Python 3.13、Node 22、[uv](https://github.com/astral-sh/uv)。若 8000 被占用，用 `PORT` 统一改端口：

```bash
make backend PORT=8100      # 后端 8100
make frontend PORT=8100     # 前端 5173，/api 代理自动指向 8100
```

## 配置

环境变量前缀 `WORKBENCH_`，复制 `.env.example` 为 `.env` 后按需修改。最常用的几项：

| 变量 | 默认 | 说明 |
|---|---|---|
| `WORKBENCH_OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Docker 内用 `http://host.docker.internal:11434` |
| `WORKBENCH_AUTH_TOKEN` | 空（免鉴权） | 设置后启用 Bearer 鉴权（前端弹令牌输入） |
| `WORKBENCH_TOOL_ALLOWED_HOSTS` | `["api.github.com"]` | HTTP 工具主机白名单（JSON 数组） |
| `WORKBENCH_RUN_TOKEN_BUDGET` | `60000` | 单次运行 Token 预算 |
| `WORKBENCH_LARGE_MODEL_THRESHOLD_GB` | `4.0` | 大模型单驻留护栏阈值 |
| `WORKBENCH_WORKER_CONCURRENCY` | `2` | Worker 并行度 |

完整变量表见 [docs/technical.md §6](docs/technical.md#6-配置参考环境变量前缀-workbench_)；模型组与云端回退在 [`config/gateway.yaml`](config/gateway.yaml) 中配置。

## 文档

| 文档 | 内容 |
|---|---|
| [docs/technical.md](docs/technical.md) | 总体架构、目录结构、API 参考、多 Agent 协作机制、数据模型、配置参考、安全模型、测试与验证 |
| [docs/operations.md](docs/operations.md) | 快速开始、服务所有权与启停边界、Docker 部署细节、日常运维（健康检查/日志/备份恢复/升级/鉴权）、16GB 资源护栏、故障排查表、已知限制 |
| [docs/roadmap.md](docs/roadmap.md) | 后续迭代方案 M1–M6：环境收口 → MCP/OpenAPI → 编排增强 → 多用户安全 → RAG → 可观测与 CI |

## 迭代路线（摘要）

| 里程碑 | 主题 | 优先级 |
|---|---|---|
| M1 | 环境收口：launchd 正式接管 Ollama、容器内服务管理、稳定性护栏 | P0 |
| M2 | MCP 运行时 + OpenAPI 导入 + 审批中心 | P1 |
| M3 | 编排增强：Checkpointer 持久化、HITL、结构化输出验收、任务模板 | P1 |
| M4 | 多用户 RBAC、密钥托管、审计导出 | P2 |
| M5 | 知识库 RAG | P2 |
| M6 | 指标/追踪、GitHub Actions CI、备份自动化、前端体验 | P2 |

详见 [docs/roadmap.md](docs/roadmap.md)。

## 目录结构

```text
ai-workbench/
├─ backend/                 # FastAPI 控制面（uv 管理）
│  ├─ src/workbench/
│  │  ├─ main.py            # create_app / lifespan / 中间件 / 静态托管
│  │  ├─ core/              # config / logging / errors / auth
│  │  ├─ api/               # router / deps / routes
│  │  ├─ schemas/           # Pydantic 模型
│  │  └─ services/          # models / gateway / orchestrator / integrations / storage
│  └─ tests/                # 44 用例
├─ frontend/                # React + TS + Vite（6 页）
├─ config/gateway.yaml      # 模型组回退链、think 开关、云端模型
├─ docs/                    # technical / operations / roadmap
├─ scripts/deploy.sh        # Docker 自愈部署脚本
├─ scripts/fetch_image.py   # 宿主机侧镜像下载兜底（断点续传 + SHA256 + docker load）
├─ Dockerfile / docker-compose.yml
├─ Makefile / .env.example
└─ data/                    # 运行时 SQLite 与角色覆盖（git 忽略，卷挂载）
```

## 测试与验证

- 后端 **44 用例**全绿（模型管理/网关/编排/工具/鉴权/API 错误结构），`ruff` 通过
- 前端 `tsc --noEmit` + `vite build` 通过
- 真机冒烟（Mac mini M4 16GB）：网关聊天正常；完整多 Agent 运行「Mac mini 本地大模型优势简报」6 个 Worker 全部完成并汇总成稿（8224 tokens）；大模型护栏 409 拦截验证通过
- Docker 持久化验证：注册工具 → `docker restart` → 数据仍在

```bash
make test        # 后端 pytest
make check       # pytest + 前端类型检查 + 构建
```

## 已知限制

- 服务级启停仅 macOS 宿主机模式可用（launchd）；容器与 Linux 不做进程管理（M1 规划 host-agent）
- 单机 SQLite、单令牌鉴权，非多用户 RBAC
- MCP 协议运行时未内置（接口已预留），外部集成当前为注册式 HTTP 工具
- 运行结果为 Markdown 纯文本展示（未引入渲染库）
- Ollama 桌面 App 与 launchd 双所有权时工作台只报告不处置，需手动退出桌面 App

## 许可证

当前仓库未附带 LICENSE 文件，默认保留所有权利；如需开源请补充许可证文件（如 MIT）。
