#!/usr/bin/env bash
# AI Workbench 自愈部署脚本
# 用法: ./scripts/deploy.sh [--rebuild] [--down] [--logs] [--help]
# 自愈能力: Docker 缺失/未启动检测与拉起、端口冲突自动换端口、
#           镜像源失败自动回退官方源、健康检查等待、失败自动输出日志。
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

REBUILD=0
ACTION="up"
for arg in "$@"; do
  case "$arg" in
    --rebuild) REBUILD=1 ;;
    --down) ACTION="down" ;;
    --logs) ACTION="logs" ;;
    --help|-h)
      grep '^#' "$0" | head -n 5; exit 0 ;;
    *) echo "未知参数: $arg（--help 查看用法）"; exit 2 ;;
  esac
done

log()  { printf '\033[1;34m[deploy]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[deploy]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[deploy]\033[0m %s\n' "$*" >&2; exit 1; }

dump_logs() {
  warn "最近容器日志（排障用）:"
  $COMPOSE logs --tail 60 workbench 2>/dev/null || true
}
trap 'dump_logs' ERR

# ---------- 1. Docker 环境检测 ----------
command -v docker >/dev/null 2>&1 || die "未找到 docker。请先安装 Docker Desktop（macOS）或 docker engine（Linux）。"

if docker compose version >/dev/null 2>&1; then
  COMPOSE="docker compose"
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE="docker-compose"
else
  die "未找到 docker compose 插件或 docker-compose。"
fi

if ! docker info >/dev/null 2>&1; then
  warn "Docker daemon 未运行。"
  if [[ "$(uname)" == "Darwin" && -d "/Applications/Docker.app" ]]; then
    log "尝试启动 Docker Desktop…"
    open -a Docker
    for _ in $(seq 1 45); do
      docker info >/dev/null 2>&1 && break
      sleep 2
    done
  fi
  docker info >/dev/null 2>&1 || die "Docker daemon 仍不可用，请手动启动后重试。"
fi
log "Docker 就绪: $(docker version --format '{{.Server.Version}}' 2>/dev/null || echo unknown)"

# ---------- down / logs 分支 ----------
if [[ "$ACTION" == "down" ]]; then
  $COMPOSE down
  log "容器已停止并移除。数据卷保留（docker volume ls | grep workbench）。"
  exit 0
fi
if [[ "$ACTION" == "logs" ]]; then
  exec $COMPOSE logs -f workbench
fi

# ---------- 2. 端口冲突自愈 ----------
port_in_use() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null && { exec 3>&-; return 0; } || return 1; }
PORT="${WORKBENCH_PORT:-8080}"
if port_in_use "$PORT"; then
  warn "端口 $PORT 已被占用，自动寻找替代端口…"
  FOUND=""
  for p in $(seq 8081 8090); do
    if ! port_in_use "$p"; then FOUND="$p"; break; fi
  done
  [[ -n "$FOUND" ]] || die "8080-8090 均被占用，请释放端口或指定 WORKBENCH_PORT。"
  PORT="$FOUND"
  warn "改用端口 $PORT。"
fi
export WORKBENCH_PORT="$PORT"

# ---------- 2.5 前端产物（宿机构建，避免容器内拉 node 基础镜像） ----------
if [[ ! -f frontend/dist/index.html || "$REBUILD" == "1" ]]; then
  log "宿机构建前端…"
  if [[ ! -d frontend/node_modules ]]; then
    npm --prefix frontend ci --no-audit --no-fund || npm --prefix frontend install --no-audit --no-fund
  fi
  npm --prefix frontend run build || die "前端构建失败。"
fi

# ---------- 2.6 基础镜像自愈（Docker Hub 限速/被墙时回退国内镜像/宿主机侧下载） ----------
pull_with_timeout() { # <seconds> <image>
  python3 - "$1" "$2" <<'PY'
import subprocess, sys
try:
    subprocess.run(["docker", "pull", sys.argv[2]], timeout=int(sys.argv[1]), check=True)
except Exception:
    sys.exit(1)
PY
}
ensure_base() {
  local img="$1"
  docker image inspect "$img" >/dev/null 2>&1 && return 0
  log "拉取基础镜像 $img …"
  if pull_with_timeout 60 "$img"; then return 0; fi
  local m
  for m in docker.m.daocloud.io docker.1ms.run; do
    warn "直拉超时/失败，尝试镜像源 $m …"
    if pull_with_timeout 90 "$m/library/$img"; then
      docker tag "$m/library/$img" "$img"
      return 0
    fi
  done
  warn "守护进程拉取均失败，改用宿主机侧 Registry 下载 + docker load…"
  if python3 scripts/fetch_image.py "$img"; then return 0; fi
  die "基础镜像 $img 获取失败，请检查网络。"
}
ensure_base python:3.13-slim

# ---------- 3. 构建（镜像源自愈） ----------
# 用 docker build（复用本地基础镜像）而非 compose build：后者经 bake 强制从
# Registry 解析元数据，在限速网络下会重复下载基础层。
BUILD_FLAGS=()
[[ "$REBUILD" == "1" ]] && BUILD_FLAGS+=(--no-cache)
log "构建镜像（PyPI=${UV_INDEX:-清华镜像}）…"
if ! docker build ${BUILD_FLAGS[@]+"${BUILD_FLAGS[@]}"} \
     --build-arg UV_INDEX="${UV_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}" \
     -t ai-workbench:0.1.0 "$ROOT"; then
  warn "构建失败，回退官方 PyPI 源重试一次…"
  if ! docker build ${BUILD_FLAGS[@]+"${BUILD_FLAGS[@]}"} \
       --build-arg UV_INDEX=https://pypi.org/simple \
       -t ai-workbench:0.1.0 "$ROOT"; then
    die "两次构建均失败，请检查网络与上方日志。"
  fi
fi

# ---------- 4. 启动并等待健康 ----------
log "启动容器…"
if ! $COMPOSE up -d --wait --wait-timeout 180; then
  warn "容器未在 180s 内达到 healthy。"
  dump_logs
  die "启动失败。可执行 ./scripts/deploy.sh --logs 查看完整日志。"
fi

# ---------- 5. 冒烟验证 ----------
BASE="http://127.0.0.1:$PORT"
curl -fsS --max-time 10 "$BASE/api/health" >/dev/null || die "健康检查失败: $BASE/api/health"
log "健康检查通过。"
if curl -fsS --max-time 10 "$BASE/api/dashboard" >/dev/null 2>&1; then
  log "总览聚合接口正常。"
else
  warn "总览接口暂不可用（Ollama 可能离线），不影响工作台启动。"
fi

log "部署完成 ✅"
echo "  工作台:  $BASE"
echo "  API 文档: $BASE/docs"
echo "  数据卷:  $(${COMPOSE} config --volumes 2>/dev/null | head -n1)（持久化 runs/审计/工具/用量）"
echo "  常用命令: ./scripts/deploy.sh --logs | --down | --rebuild"