# syntax=docker/dockerfile:1
#
# travel-agent 应用镜像

# ---------------------------------------------------------------------------
# 前端构建阶段。产物只有 dist/，Node 不会进最终镜像。
#
# 为什么在镜像里构建、而不是要求先在宿主机 npm run build：web/dist 被
# .gitignore 忽略，干净 clone 里根本没有它，`docker build` 会直接失败。
# 多阶段构建让"clone → compose build"这一条路成立。
# ---------------------------------------------------------------------------
FROM node:22-slim AS web

WORKDIR /web

# 先只拷清单：依赖没变时这一层能命中缓存，改业务代码不必重装 node_modules
COPY web/package.json web/package-lock.json ./
RUN npm ci

COPY web/ ./
RUN npm run build


FROM python:3.12-slim

# PYTHONUNBUFFERED：不加的话 stdout 是块缓冲，docker logs 看不到实时日志
# PIP_NO_CACHE_DIR：pip 缓存在镜像里没有复用价值，只会撑大体积
ENV PYTHONUNBUFFERED=1 \
  PYTHONDONTWRITEBYTECODE=1 \
  PIP_NO_CACHE_DIR=1 \
  PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app


COPY pyproject.toml ./
RUN python -c 'import tomllib, pathlib; deps = tomllib.loads(pathlib.Path("pyproject.toml").read_text())["project"]["dependencies"]; pathlib.Path("requirements.txt").write_text("\n".join(deps) + "\n")' \
  && pip install --upgrade pip \
  && pip install -r requirements.txt


COPY src ./src
RUN pip install --no-deps .

# 迁移脚本与配置：migrate 服务要在**同一个镜像**里执行 `alembic upgrade head`。
# 只装包不带这些，容器里就没有 alembic.ini 和 versions/，迁移无从谈起。
COPY alembic.ini ./
COPY migrations ./migrations

# 前端产物。目录结构与默认查找路径一致(_resolve_web_dir 找 ./web/dist),
# 所以不需要额外设置 TRAVEL_AGENT_WEB_DIR。
COPY --from=web /web/dist ./web/dist


RUN mkdir -p /app/data \
  && useradd --create-home --uid 1000 appuser \
  && chown -R appuser:appuser /app
USER appuser

EXPOSE 8077

# 用镜像自带的 python 探活，不额外装 curl
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request, sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8077/health', timeout=3).status == 200 else 1)"


CMD ["uvicorn", "travel_agent.api:app", "--host", "0.0.0.0", "--port", "8077", "--log-level", "warning"]
