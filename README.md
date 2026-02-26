# 视频脚本智能成书系统 v1

工业级多 Agent 成书平台（Next.js + FastAPI + LangGraph + PostgreSQL + Redis + Docker Compose）。

## 完整文档

完整中文文档见 `docs/`：

1. [需求说明书](docs/01-需求说明书.md)
2. [系统架构设计](docs/02-系统架构设计.md)
3. [原型设计说明](docs/03-原型设计说明.md)
4. [开发指南](docs/04-开发指南.md)
5. [测试与验收](docs/05-测试与验收.md)
6. [部署与运维手册](docs/06-部署与运维手册.md)
7. [用户手册](docs/07-用户手册.md)
（文档索引）

## 目录结构

- `apps/web`: Next.js 15 App Router 前端控制台（浅色编辑台风格）
- `apps/orchestrator`: FastAPI 编排中枢（扫描、缓存、DAG、API、SSE）
- `apps/worker`: RQ Worker + Scheduler
- `packages/shared-schema`: 前后端共享类型
- `infra/docker`: Docker Compose 与运维配置

## 快速启动

1. 准备课程目录并挂载：
   - 默认挂载变量：`UDEMY_COURSES_PATH`
   - 默认路径：`/Users/holematte/Downloads/repair/nextjs/ml-book/udemy-courses`（compose 中等价为 `../../udemy-courses`）
   - 容器内路径固定：`/udemy-courses`（只读）
2. 复制环境变量：
   - `cp .env.example .env`
   - 按需配置 `LLM_PROVIDER`、`LLM_API_BASE`、`LLM_API_KEY`
   - 可配置 Worker 并发：`WORKER_CONCURRENCY`（默认 `4`，建议按机器核数与模型限流逐步提高）
   - 按需配置 Prometheus 保留策略：`PROM_RETENTION_TIME`（默认 `7d`）、`PROM_RETENTION_SIZE`（默认 `2GB`）
   - 固定 5 个 Agent 角色，必须显式配置模型与温度
   - 严格模式：`LLM_API_BASE/LLM_API_KEY` 未配置（或 `replace_me`）将直接启动失败
3. 启动：
   - `docker compose -f infra/docker/docker-compose.yml up -d --build`
   - 若网络拉取 `pgbouncer` 超时，默认已可直连 `postgres` 启动（无需 pooler）
   - 需要启用 pgbouncer 时：`docker compose -f infra/docker/docker-compose.yml --profile pooler up -d --build`
4. 初始化扫描：
   - `curl -X POST http://localhost:8080/api/scan`
   - 或在前端“课程库”点击“立即扫描目录”（该按钮会通过 Next.js API 代理调用 Orchestrator）

> 若点击扫描提示 `ERR_CONNECTION_REFUSED`，说明 `orchestrator-api` 未启动。请先执行 `docker compose -f infra/docker/docker-compose.yml up -d --build`。

## LLM 配置规范（统一入口）

角色模型（必须显式配置）：
- `LLM_MODEL_WRITER`
- `LLM_MODEL_REVIEWER`
- `LLM_MODEL_STRUCT`
- `LLM_MODEL_PARSER`
- `LLM_MODEL_FORMATTER`

统一入口（必须配置）：
- `LLM_API_BASE`
- `LLM_API_KEY`

一致性规则（必须满足）：
- `LLM_PROVIDER=deepseek` 时，5 个角色模型必须使用 `deepseek*`
- `LLM_PROVIDER=gemini` 时，5 个角色模型必须使用 `gemini*`

## 环境配置案例

### 案例 A：本地开发（DeepSeek）

```env
LLM_PROVIDER=deepseek
LLM_API_BASE=https://api.deepseek.com/v1
LLM_API_KEY=your_deepseek_key

LLM_MODEL_WRITER=deepseek-chat
LLM_WRITER_TEMP=0.7
LLM_MODEL_REVIEWER=deepseek-reasoner
LLM_REVIEWER_TEMP=0.2
LLM_MODEL_STRUCT=deepseek-reasoner
LLM_STRUCT_TEMP=0.2
LLM_MODEL_PARSER=deepseek-chat
LLM_PARSER_TEMP=0.3
LLM_MODEL_FORMATTER=deepseek-chat
LLM_FORMATTER_TEMP=0
```

### 案例 B：本地开发（Gemini OpenAI-compatible）

```env
LLM_PROVIDER=gemini
LLM_API_BASE=https://generativelanguage.googleapis.com/v1beta/openai
LLM_API_KEY=your_gemini_key

LLM_MODEL_WRITER=gemini-3-pro-preview
LLM_WRITER_TEMP=0.7
LLM_MODEL_REVIEWER=gemini-3.1-pro-preview
LLM_REVIEWER_TEMP=0.2
LLM_MODEL_STRUCT=gemini-3.1-pro-preview
LLM_STRUCT_TEMP=0.2
LLM_MODEL_PARSER=gemini-3-pro-preview
LLM_PARSER_TEMP=0.3
LLM_MODEL_FORMATTER=gemini-3-flash-preview
LLM_FORMATTER_TEMP=0
```

### 案例 C：Docker/生产环境（环境变量注入）

```bash
export LLM_PROVIDER=deepseek
export LLM_API_BASE=https://api.deepseek.com/v1
export LLM_API_KEY=your_key
export LLM_MODEL_WRITER=deepseek-chat
export LLM_MODEL_REVIEWER=deepseek-reasoner
export LLM_MODEL_STRUCT=deepseek-reasoner
export LLM_MODEL_PARSER=deepseek-chat
export LLM_MODEL_FORMATTER=deepseek-chat
docker compose -f infra/docker/docker-compose.yml up -d --build
```

也可以使用独立环境文件：

```bash
docker compose --env-file .env.prod -f infra/docker/docker-compose.yml up -d --build
```

## 主要端口

- Web: `http://localhost:3000`
- Orchestrator API: `http://localhost:8080`
- Grafana: `http://localhost:3100`
- Prometheus: `http://localhost:9090`
- MinIO Console: `http://localhost:9001`

## Prometheus Retention（磁盘控制）

- 时间保留：`PROM_RETENTION_TIME`（示例：`3d`、`7d`、`30d`）
- 容量保留：`PROM_RETENTION_SIZE`（示例：`1GB`、`2GB`、`10GB`）
- 两者同时生效，先触达的限制先触发清理。

## 任务并发（生成队列）

- 单容器并发：通过 `WORKER_CONCURRENCY` 控制（每个 worker 进程一次处理一个任务）。
- 水平扩容：可使用 `docker compose -f infra/docker/docker-compose.yml up -d --scale worker=2` 增加 worker 容器实例。
- 综合并发上限约等于：`WORKER_CONCURRENCY × worker 容器实例数`（受 LLM API 限流和机器资源影响）。
- 批量生成已改为“分发子任务入队”，由多 worker 并行消费，不再在一个 batch job 内串行跑完整门课。
- 队列优先级：交互任务走 `generation_high`，批量子任务走 `generation_low`，保证“立即生成/重生成”优先响应。

## LLM 限流对抗机制

- 模型并发闸门：按角色 `writer/reviewer/struct/parser/formatter` 独立并发槽位（Redis semaphore）。
- 自动重试：429/408/5xx/网络超时触发指数退避 + 抖动重试（`LLM_MAX_ATTEMPTS`）。
- 熔断：连续失败达到阈值后短时熔断，避免把上游持续打爆（`LLM_CIRCUIT_BREAKER_*`）。
- AIMD 自适应并发：成功缓慢加并发、失败快速减并发（`LLM_ADAPTIVE_*`）。
- 可配置参数：见 `.env.example` 的 `LLM_TIMEOUT_SECONDS`、`LLM_RETRY_*`、`LLM_CONCURRENCY_*`。

## 认证与角色权限

系统内置 4 个角色：`owner`、`admin`、`editor`、`viewer`。  
判定入口与默认权限定义见：`apps/orchestrator/app/rbac.py`。

### 角色差异（重点）

| 能力 | owner | admin | editor | viewer |
| --- | --- | --- | --- | --- |
| 课程阅读 | ✅ | ✅ | ✅ | ✅ |
| 章节生成（立即生成/重生成/批量） | ✅ | ✅ | ✅ | ❌ |
| 导出（PDF/MD） | ✅ | ✅ | ✅ | ✅ |
| 扫描目录 `/api/scan` | ✅ | ✅ | ❌ | ❌ |
| 成员邀请 | ✅ | ✅ | ❌ | ❌ |
| 成员改角色/移除成员 | ✅ | ❌（默认） | ❌ | ❌ |
| 自定义角色管理（创建/编辑/删除） | ✅ | ❌（默认） | ❌ | ❌ |
| 计费管理（checkout） | ✅ | ✅ | 只读 | 只读 |
| 课程授权范围配置（entitlement scopes） | ✅ | ✅ | ❌ | ❌ |
| 超级角色配额豁免（课程范围/读写配额） | ✅ | ✅ | ❌ | ❌ |

### owner 和 admin 的核心区别

1. `owner` 是租户最高权限，默认拥有 `settings:admin` 与 `users:write/delete`。  
2. `admin` 是运营管理角色，默认没有 `settings:admin` 与 `users:write/delete`。  
3. 在“业务访问”层（读课、生成、导出、课程范围/配额限制）中，`owner/admin` 当前同级，均不受套餐配额限制。  

### 默认账号与默认角色

1. 首次启动可通过 `.env` 中 `INIT_OWNER_EMAIL` / `INIT_OWNER_PASSWORD` 注入初始 `owner`。  
2. 开放注册用户默认进入公共租户，角色为 `viewer`。  
3. 需要更高权限时，由 `owner` 在成员管理中提权。  

## 核心 API

- `POST /api/scan`
- `GET /api/library/tree`
- `GET /api/lectures/{id}`
- `POST /api/lectures/{id}/generate`
- `POST /api/courses/{id}/generate-batch`
- `POST /api/lectures/{id}/regenerate`
- `POST /api/export`
- `GET /api/jobs`
- `GET /api/jobs/{id}/stream` (SSE)

## 当前实现覆盖

- `.md` 优先抽取章节结构，失败回退 `captions/*.txt`
- 多 Agent DAG（阶段并行、质量门禁、跳过策略）
- L1 Redis + L2 PostgreSQL + L3 分段缓存
- Prompt 哈希缓存、章节版本化缓存
- 外部 API 模式下的源文本脱敏上传
- 单节/整课 PDF 导出任务
- 前端课程库、章节树、阅读器、任务监控、策略页

## 测试

在 Python 环境安装依赖后：

- `pytest apps/orchestrator/tests`
