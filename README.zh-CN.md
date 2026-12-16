<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/banner-light.svg" />
    <img src="assets/banner-light.svg" alt="HarnessBell — 面向 AI 编程代理的零依赖进程监控与完成通知工具" width="100%" />
  </picture>
</p>

<p align="center">
  <a href="https://github.com/harnessbell/harnessbell/actions/workflows/ci.yml"><img src="https://github.com/harnessbell/harnessbell/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://pypi.org/project/harnessbell/"><img src="https://img.shields.io/pypi/v/harnessbell?color=10b981" alt="PyPI" /></a>
  <a href="https://pypi.org/project/harnessbell/"><img src="https://img.shields.io/pypi/pyversions/harnessbell?color=3b82f6" alt="Python" /></a>
  <img src="https://img.shields.io/badge/dependencies-0%20(stdlib%20only)-f59e0b" alt="Dependencies: 0 (stdlib only)" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-64748b" alt="License: MIT" /></a>
</p>

<p align="center">
  <a href="README.md">English</a> · <a href="README.zh-TW.md">繁體中文</a> · <b>简体中文</b>
</p>

<p align="center">
  <strong>面向 AI 编程代理 CLI 的零依赖进程监控器、单飞任务锁、统一生命周期 Hook 与并行完成通知 Webhook</strong><br />
  <sub>Claude Code · OpenAI Codex CLI · Gemini CLI · Cursor CLI · Antigravity (<code>agy</code>) · 任意 POSIX CLI</sub>
</p>

<br />

## 为什么选择 HarnessBell？

通过 cron、机器人、CI 或多个终端标签页运行编程代理时，往往会以可预期的方式出现故障。HarnessBell 用一层轻量的 POSIX 原生监控包装器包裹任意代理 CLI，既不触碰你的代码仓库，也不修改官方 CLI 二进制文件。

| 问题 | 没有 HarnessBell | 使用 HarnessBell |
| :--- | :--- | :--- |
| **重复运行** | 两个机器人或 cron 任务同时编辑同一个任务 | `--task-id` 会获取单飞（single-flight）`flock` 锁并检查注册表；重复的活跃任务立即以退出码 `2` 退出 |
| **工作目录被污染** | 临时 PID 文件、日志和回执弄脏 `git status` | **`--cwd` 内写入零字节**；所有状态均存放在 `~/.local/state/harnessbell`（强制解析 `realpath`） |
| **碎片化的 Hook** | 5 个 CLI 使用 5 套不同的 Hook / JSON / TOML / argv 模式 | 一条增量式命令 `harnessbell hooks install` 统一规范化事件，并在交互式会话中立即退出 |
| **静默崩溃（`SIGKILL`）** | 死亡的包装进程留下陈旧锁文件并挂起下游流水线 | `harnessbell recover` 会清扫已消失的包装进程并补写终止 `.exit` 回执 |
| **干等通知** | 轮询日志或为每个 CLI 单独维护通知脚本 | 内置并行多目标 `auto \| json \| slack \| discord \| ntfy` Webhook，共享 5 秒硬性上限 |

<br />

## 架构设计

HarnessBell 将所有锁文件、状态追踪和规范化生命周期事件隔离在工作目录之外，并在严格的 5 秒真实耗时预算内，将完成通知并发扇出到所有已配置的 Webhook 目标。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/architecture.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/architecture-light.svg" />
    <img src="assets/architecture-light.svg" alt="HarnessBell 架构设计与并行 Webhook 扇出" width="100%" />
  </picture>
</p>

<br />

## 面向 AI 代理

将这条指令复制发送给你的 AI 编程助手或机器人（**OpenClaw**、**OpenMausBot**、**Claude Code**、**Codex** 或 **Cursor**），即可自动完成 HarnessBell 配置：

```text
Read https://raw.githubusercontent.com/harnessbell/harnessbell/main/SKILL.md and set up harnessbell for dispatching coding agents.
```

安装后，代理也可以通过 `harnessbell skill` 离线输出同一份内置手册。

<br />

## 快速开始

使用 `uv`、`pipx` 或 `brew` 安装（或从 Releases 下载独立运行的 `harnessbell.pyz`）：

```sh
uv tool install harnessbell
harnessbell hooks install
harnessbell run --cwd /path/to/repo --task-id FEAT-42 --webhook-url https://ntfy.sh/my-agent -- claude -p "Add OAuth callback tests"
```

查看运行中的任务，或在崩溃后执行恢复：

```sh
harnessbell ps
harnessbell recover --all
```

<br />

## 效果演示

使用 [VHS](https://github.com/charmbracelet/vhs) 录制或预览 15 秒终端工作流：

```sh
vhs scripts/demo.tape
```

[`scripts/demo.tape`](scripts/demo.tape) 中展示的核心流程：

1. `harnessbell hooks status` — 查看检测到的 CLI 与 Hook 状态。
2. `harnessbell run --task-id FEAT-42 --task-title 'Add OAuth callback tests' -- ...` — 使用单飞锁和完成通知监控任务运行。
3. `harnessbell ps` 与 `harnessbell recover --dry-run` — 查看活跃运行实例并验证崩溃恢复。

<br />

## 兼容性矩阵

### AI 编程 CLI（Hook 与事件规范化）

| 代理 CLI | `--source` | 配置文件路径 | Hook 传输方式 | 事件规范化 |
| :--- | :--- | :--- | :--- | :--- |
| **Claude Code** | `claude` | `~/.claude/settings.json` | stdin JSON + 对话记录尾部读取 | `Stop`、`Notification`（`blocked`）、`SessionEnd` |
| **OpenAI Codex CLI** | `codex` | `~/.codex/config.toml` | argv JSON | `agent-turn-complete`（绝不覆盖自定义 `notify`） |
| **Gemini CLI** | `gemini` | `~/.gemini/settings.json` | stdin JSON（`{}` 快速响应） | `AfterAgent`、`SessionEnd` |
| **Cursor CLI** | `cursor` | `~/.cursor/hooks.json` | stdin JSON | `stop` |
| **Antigravity (`agy`)** | `agy` | `~/.gemini/config/hooks.json` | stdin JSON + 对话记录尾部读取（`{}` 快速响应） | `Stop`（自动过滤子代理） |
| **任意命令** | `generic` | — | 进程退出码 / 信号 / 尾部输出 | `done` / `blocked` / `error` |

### 外部编排器与调度器

开箱即用的模板位于 [`integrations/`](integrations/)：

- [`integrations/openclaw/SKILL.md`](integrations/openclaw/SKILL.md) — OpenClaw 代理技能
- [`integrations/openmausbot/README.md`](integrations/openmausbot/README.md) — OpenMausBot worker 监控配置
- [`integrations/agents-md/SNIPPET.md`](integrations/agents-md/SNIPPET.md) — 即插即用的 `AGENTS.md` 片段
- [`integrations/n8n/README.md`](integrations/n8n/README.md) — n8n Webhook 节点载荷路由
- [`integrations/cron-systemd/README.md`](integrations/cron-systemd/README.md) — Cron 与 `systemd` 用户级定时器

<br />

## 服务条款与凭据安全

HarnessBell 在设计上严格遵守各 CLI 的服务条款并保护用户凭据：

- **不修改二进制文件**：绝不篡改官方 CLI 可执行文件，也不使用 `LD_PRELOAD` 或垫片（shim）进行包装。
- **不接触任何凭据**：HarnessBell 绝不读取、存储、拦截或代理 OAuth 令牌或 API 密钥。
- **对交互式会话零干扰**：已安装的 Hook 会优先检查 `HARNESSBELL_ACTIVE == "1"`，当你手动交互运行 CLI 时立即退出（`os._exit(0)`）。
- **增量且可逆**：`harnessbell hooks install` 会创建带时间戳的备份（`*.harnessbell-bak-<timestamp>`），在写入前校验往返序列化等价性，绝不覆盖自定义的 Codex `notify` 配置，并可通过 `harnessbell hooks uninstall` 干净移除仅属于自身的条目。

<br />

## CLI 命令参考

### `harnessbell run`

```text
harnessbell run [--cwd <dir>] [--run-id <id>] [--task-id <id>] [--task-title <text>]
               [--source auto|claude|codex|gemini|cursor|agy|generic]
               [--state-file <path>]
               [--webhook-url <url>]... [--webhook-format auto|json|slack|discord|ntfy]
               [--no-blocked-scan]
               -- <cmd> [args...]
```

退出码与被包装的子进程一致（`rc`、信号终止时为 `128 + signum`、启动失败为 `127`、CLI 参数无效或存在重复的活跃 `--task-id` 时为 `2`）。

### `harnessbell ps`

```text
harnessbell ps [--cwd <dir>] [--all] [--json]
```

在探测 PID 存活状态后，从 `<STATE_HOME>/active-runs.json` 列出当前活跃的受控运行实例。

### `harnessbell recover`

```text
harnessbell recover [--cwd <dir> | --all] [--dry-run]
```

为包装进程已死亡（`SIGKILL` / 重启）的运行实例完成收尾，同时保持子进程 PID 仍存活的实例不受影响。输出格式为 NDJSON。

### `harnessbell hooks`

```text
harnessbell hooks status [--json]
harnessbell hooks install [--target <csv>] [--dry-run]
harnessbell hooks uninstall [--target <csv>] [--dry-run]
```

省略 `--target` 时会自动检测已安装的 CLI。

### `harnessbell skill`

```text
harnessbell skill
```

将内置的 [`SKILL.md`](SKILL.md) 代理技能手册输出到标准输出（在 wheel、`uvx`、`pipx`、Homebrew 与 `harnessbell.pyz` 安装下均可离线使用）。

<br />

## 环境变量与 Webhook

| 变量名 | 用途 |
| :--- | :--- |
| `HARNESSBELL_HOME` | 覆盖 `<STATE_HOME>`（默认：`$XDG_STATE_HOME/harnessbell` 或 `~/.local/state/harnessbell`） |
| `HARNESSBELL_TASK_ID` | 未提供 `--task-id` 时的默认值 |
| `HARNESSBELL_WEBHOOK_URL` | 完成通知 Webhook URL（`http://` 或 `https://`；支持逗号/换行分隔多个地址） |
| `HARNESSBELL_WEBHOOK_URLS` | 额外的完成通知 Webhook URL（逗号/换行分隔） |
| `HARNESSBELL_WEBHOOK_FORMAT` | `auto`（默认）、`json`、`slack`、`discord`、`ntfy` |
| `HARNESSBELL_WEBHOOK_TIMEOUT` | 共享的真实耗时上限（秒，`0 < t <= 5.0`，默认 `5.0`） |
| `HARNESSBELL_HOOK_CMD` | 事件触发时派生执行的后台分离 shell 命令（注入 `HARNESSBELL_EVENT_FILE`、`HARNESSBELL_EVENT_STATUS`、`HARNESSBELL_EVENT_NAME`） |
| `HARNESSBELL_BLOCKED_PATTERNS` | 额外以逗号分隔的阻塞匹配短语，或设为 `off` 以关闭启发式扫描 |

HarnessBell 支持 **原生多目标 Webhook 扇出**：

- 在 `harnessbell run` 中重复传入 `--webhook-url` 可添加单次调用回调，同时保留 `HARNESSBELL_WEBHOOK_URL` 和 `HARNESSBELL_WEBHOOK_URLS`（逗号或换行分隔）中的全局默认配置。
- 所有来源会合并、按输入顺序去重，并在单一共享截止时间（`HARNESSBELL_WEBHOOK_TIMEOUT`，上限 5 秒）内通过并发线程同时投递。
- 每个 URL 都会独立执行 `auto` 格式检测（`hooks.slack.com` → Slack、`discord.com/api/webhooks/` → Discord、`ntfy.sh` → ntfy，其余使用结构化 JSON `schema: 1`）以及本地回环地址代理绕过（`localhost`、`127.0.0.1`、`::1` 自动绕过 `HTTP_PROXY` / `HTTPS_PROXY`）。
- 单个目标失败或超时绝不会阻塞其他目标，也不会改变被包装命令的退出码。终态记录为 `"ok"`、`"partial"`、`"failed"` 或 `"skipped"`，且 Webhook URL 与令牌绝不会写入状态 JSON 或日志。

```sh
# 在一次运行中同时扇出到本地机器人 JSON 回调和 ntfy 主题
harnessbell run --cwd /path/to/repo --task-id FEAT-42 \
  --webhook-url http://127.0.0.1:8787/hooks/harnessbell \
  --webhook-url https://ntfy.sh/my-agent \
  -- claude -p "Implement feature"
```

<br />

## 开源协议

[MIT](LICENSE) — Copyright (c) 2026 HarnessBell Contributors.
