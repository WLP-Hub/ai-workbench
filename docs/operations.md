# AI Workbench 运维文档

适用版本 0.1.0。两种运行形态：**宿主机开发模式**（make）与 **Docker 部署模式**（推荐常驻）。
Ollama 始终运行在宿主机（launchd 或桌面 App），容器经 `host.docker.internal:11434` 访问。

相关文档：[README](../README.md) · [技术文档](technical.md) · [迭代方案](roadmap.md)

---

---

## 1. 快速开始

### Docker 部署（推荐）
```bash
cd ai-workbench
./scripts/deploy.sh            # 自愈部署：检测环境→构建→启动→健康检查
./scripts/deploy.sh --down     # 停止并移除容器（数据卷保留）
./scripts/deploy.sh --rebuild  # 强制重新构建镜像
```
访问：`http://127.0.0.1:8080`（前端由后端托管），API 文档 `http://127.0.0.1:8080/docs`。

### 宿主机开发模式
```bash
make install-backend install-frontend
make backend     # 127.0.0.1:8000
make frontend    # 127.0.0.1:5173（/api 代理到 8000）
make check       # 全量测试
```

> 8000 被占用时：`make backend PORT=8100` 与 `make frontend PORT=8100`（Vite 代理经 `VITE_API_TARGET` 自动跟随）。

## 2. 服务所有权与启停边界（重要）

| 场景 | 工作台行为 |
|---|---|
| launchd 托管（`com.wlp.ollama` 运行中） | ownership=launchd；启动/停止/重启正常 |
| 桌面 App 占用 11434 | ownership=external + conflict=true；启动/重启返回 409，**不会杀桌面 App** |
| Docker 容器内 | 无 launchctl；服务级启停返回 400（提示在宿主机操作）；模型级操作正常 |

**让 launchd 正式接管 Ollama（一次性操作）：**
1. 退出 Ollama 桌面 App（菜单栏图标 → Quit），并关闭其登录自启。
2. 确认 plist 已加载：`launchctl print gui/$(id -u)/com.wlp.ollama`。
3. 在工作台「模型管理」点启动，或 `launchctl kickstart gui/$(id -u)/com.wlp.ollama`。
4. 若任务未加载：`launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.wlp.ollama.plist`。

宿主机手动启停：
```bash
launchctl kickstart -k gui/$(id -u)/com.wlp.ollama   # 重启
launchctl bootout gui/$(id -u)/com.wlp.ollama        # 停止（KeepAlive 需先 bootout）
```
Ollama 服务日志：`~/Library/Logs/ollama-serve.log`。

## 3. Docker 部署细节

- 镜像：单阶段 python:3.13-slim；前端由宿机构建（deploy.sh 自动确保 frontend/dist），单容器同时提供前端与 API。
- 受限网络自愈：基础镜像拉取超时自动回退国内镜像源，再回退「宿主机侧 Registry 下载（断点续传 + SHA256 校验）+ docker load」；构建走 docker build 复用本地基础镜像。
- 端口：宿主 `8080` → 容器 `8000`（`WORKBENCH_PORT` 可改）。
- 持久化：命名卷 `workbench-data` 挂载 `/app/data`（SQLite、审计、运行记录、角色覆盖）；
  `config/gateway.yaml` 以只读 bind mount 注入，改配置后 `docker compose restart workbench` 生效。
- 关键环境变量（compose 内）：
  - `WORKBENCH_OLLAMA_BASE_URL=http://host.docker.internal:11434`
  - `WORKBENCH_DATABASE_URL=sqlite:///./data/workbench.db`
  - `WORKBENCH_AUTH_TOKEN`（可选；设置后前端首次访问需输入令牌）
  - `WORKBENCH_TOOL_ALLOWED_HOSTS`（JSON 数组，默认 `["api.github.com"]`）
- 容器内 `extra_hosts: host.docker.internal:host-gateway` 保证 macOS/Linux 均可达宿主机。
- 模型文件不在容器内：Ollama 模型库留在宿主机，容器重建不丢模型。

## 4. 日常运维

### 健康检查
```bash
curl -fsS http://127.0.0.1:8080/api/health        # 存活
curl -fsS http://127.0.0.1:8080/api/dashboard     # 聚合状态（服务/模型/运行/用量）
docker compose ps                                # 容器状态（healthy 为准）
```

### 日志
```bash
docker compose logs -f workbench                 # 结构化 JSON 日志，含 request_id
docker compose logs --tail 200 workbench         # 最近 200 行
```
按 request_id 串联一次请求：日志字段 `request_id` 与响应头 `x-request-id` 一致。

### 备份与恢复（数据卷）
```bash
# 备份（容器运行中即可，SQLite WAL 已合并；建议低峰执行）
docker run --rm -v ai-workbench_workbench-data:/data -v "$PWD":/backup alpine \
  tar czf /backup/workbench-data-$(date +%Y%m%d).tar.gz -C /data .
# 恢复
./scripts/deploy.sh --down
docker run --rm -v ai-workbench_workbench-data:/data -v "$PWD":/backup alpine \
  sh -c "rm -rf /data/* && tar xzf /backup/workbench-data-YYYYMMDD.tar.gz -C /data"
./scripts/deploy.sh
```
> 卷名以 `docker volume ls | grep workbench` 实际输出为准（compose 项目名前缀）。

### 升级 / 重新部署
```bash
git pull                         # 或更新代码
./scripts/deploy.sh --rebuild    # 重建镜像并滚动替换；数据卷不动
```

### 鉴权
- 启用：compose 中设置 `WORKBENCH_AUTH_TOKEN=<强随机值>` 后 `docker compose up -d`。
- 前端首次访问弹出令牌输入（存 sessionStorage，关页即失）。
- API 调用带 `Authorization: Bearer <token>`；SSE 用 `?token=`。
- 关闭：移除该变量并重启容器。

## 5. 资源护栏（16GB 机器）

- 大模型（≥4GB）单驻留：加载第二个大模型返回 409，先卸载再加载。
- `bge-m3` 等小模型可常驻；加载默认 keep_alive=5m，空闲自动释放。
- 每运行 Token 预算 60000、运行超时 600s、Worker 并行 2、审批等待 300s。
- 思考模型默认 `think:false`；需要深推理改 `config/gateway.yaml` 的 `local.think: true`（更慢更耗 token）。
- 建议常驻组合：1 个 8B 级模型 + bge-m3；避免同时驻留两个 7B+ 模型。

## 6. 故障排查

| 症状 | 定位 | 处置 |
|---|---|---|
| 启动按钮灰色/409「外部进程占用」 | `GET /api/models/service` conflict=true | 退出 Ollama 桌面 App 后再启动（见 §2） |
| launchd 任务反复失败 runs 增长 | `launchctl print gui/501/com.wlp.ollama` last exit code=1 | 多为端口被占；`lsof -nP -iTCP:11434 -sTCP:LISTEN` 找占用者 |
| 容器内模型列表为空/503 | 容器→宿主机网络 | `docker compose exec workbench python -c "import httpx;print(httpx.get('http://host.docker.internal:11434/api/version').text)"`；确认 Ollama 监听 127.0.0.1 且 Docker Desktop 正常 |
| 聊天/运行返回空内容 | qwen3 thinking 耗尽 max_tokens | 确认 `local.think: false`；或增大 max_tokens |
| 运行 failed「预算」 | stats.tokens_used 达上限 | 调大 `WORKBENCH_RUN_TOKEN_BUDGET` 或缩小任务 |
| 运行卡在 awaiting_approval | 前端任务中心审批横幅 | 批准/拒绝；超时 300s 自动拒绝 |
| 拉取失败/网络超时 | `/api/models/pulls/{id}` error | 换镜像源或本地导入；Ollama 拉取走宿主机网络 |
| 401 unauthorized | 鉴权已启用 | 前端输入令牌；API 带 Bearer；SSE 带 ?token |
| 重启后 `ownership=none` / `bootstrap 失败 code=5` | 从后台或 SSH 等非 GUI 会话调用 launchctl（工具沙箱同样会被拒） | 在用户自己的终端执行 `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.wlp.ollama.plist`；或注销重登（plist RunAtLoad 自动加载） |
| 端口 8080 被占 | deploy.sh 自动探测 | 脚本会改用 8081-8090 并提示；或 `WORKBENCH_PORT=9000 ./scripts/deploy.sh` |
| 构建拉包超时 | 国内网络 | 脚本默认清华 PyPI + npmmirror；可 `UV_INDEX=… NPM_REGISTRY=… ./scripts/deploy.sh` 覆盖 |
| 内存压力/换页 | `GET /api/models/resident` | 卸载不用的大模型；降低 worker_concurrency |

## 7. 已知限制

- 服务级启停仅 macOS 宿主机模式可用（launchd）；容器与 Linux 不做进程管理。
- 单机 SQLite，无多用户/多机调度；鉴权为单令牌，非完整 RBAC。
- MCP 协议运行时未内置（P3 预留接口），外部集成当前为注册式 HTTP 工具 + OpenAPI 手工注册。
- 云端模型回退需在 `config/gateway.yaml` 配置 cloud 条目并注入对应 env Key。
- 前端运行结果为 Markdown 纯文本展示（未引入渲染库）。
- 容器内服务级启停将在 M1 通过宿主机 host-agent 补齐；备份自动化脚本与 CI 在 M6 规划（见 roadmap）。

## 8. 常用命令速查

```bash
# 部署与容器生命周期
./scripts/deploy.sh [--rebuild] [--down] [--logs]   # 或 make deploy / make deploy-down
docker compose ps                                    # 容器状态（healthy 为准）
docker compose logs -f workbench                     # 实时日志
docker compose restart workbench                     # 改 gateway.yaml 后使其生效

# 健康与状态
curl -fsS http://127.0.0.1:8080/api/health
curl -fsS http://127.0.0.1:8080/api/dashboard
curl -fsS http://127.0.0.1:8080/api/models/service
curl -fsS http://127.0.0.1:8080/api/models/resident

# 宿主机 Ollama（launchd）
launchctl print gui/$(id -u)/com.wlp.ollama          # 任务状态（pid / last exit code）
launchctl kickstart -k gui/$(id -u)/com.wlp.ollama   # 重启
launchctl bootout gui/$(id -u)/com.wlp.ollama        # 停止（KeepAlive 需先 bootout）
lsof -nP -iTCP:11434 -sTCP:LISTEN                    # 查看端口占用者
curl -s http://127.0.0.1:11434/api/ps                # 驻留模型

# 开发回归
make check                                           # pytest + tsc + vite build
```

## 9. 关键文件与路径

| 项 | 路径 |
|---|---|
| 项目根 | `ai-workbench/` |
| SQLite（审计/运行/事件/工具/用量） | 宿主机 `data/workbench.db`；容器内 `/app/data/workbench.db`（卷 `workbench-data`） |
| 角色编辑覆盖 | `data/agent_overrides.json`（同卷持久化） |
| 网关配置（容器只读挂载） | `config/gateway.yaml` |
| 环境变量 | 项目根 `.env`（不入库；样例 `.env.example`） |
| 部署脚本日志 | `deploy.log`（不入库） |
| Ollama 服务日志 | `~/Library/Logs/ollama-serve.log` |
| Ollama launchd plist | `~/Library/LaunchAgents/com.wlp.ollama.plist` |
| Ollama 模型库 | `~/.ollama/models`（宿主机，不入容器） |