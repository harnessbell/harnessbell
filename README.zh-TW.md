<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/banner-light.svg" />
    <img src="assets/banner-light.svg" alt="HarnessBell — 零相依性的 AI 程式開發代理行程監管與完成通知工具" width="100%" />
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
  <a href="README.md">English</a> · <b>繁體中文</b> · <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <strong>專為 AI 程式開發代理 CLI 打造的零相依性行程監管器、單飛任務鎖、統一生命週期 Hook 與並行完成通知 Webhook</strong><br />
  <sub>Claude Code · OpenAI Codex CLI · Gemini CLI · Cursor CLI · Antigravity (<code>agy</code>) · 任何 POSIX CLI</sub>
</p>

<br />

## 為什麼需要 HarnessBell？

透過 cron、機器人、CI 或多個終端機分頁執行程式開發代理時，經常會遇到可預期的衝突與失敗。HarnessBell 以輕薄、原生相容 POSIX 的監管層包裝任何代理 CLI，完全不會更動你的儲存庫，也不會修改官方 CLI 執行檔。

| 問題 | 沒有 HarnessBell | 使用 HarnessBell |
| :--- | :--- | :--- |
| **重複執行** | 兩個機器人或 cron 排程同時編輯同一個任務 | `--task-id` 會取得單飛（single-flight）`flock` 鎖定並檢查登錄檔；重複執行中的任務會立即以結束碼 `2` 退出 |
| **工作區遭到污染** | 暫存 PID 檔、日誌與回執弄亂 `git status` | **`--cwd` 目錄內寫入零位元組**；所有狀態一律存放於 `~/.local/state/harnessbell`（強制解析 `realpath`） |
| **分散各處的 Hook** | 5 套 CLI 各有 5 種不同的 Hook／JSON／TOML／argv 格式 | 一條附加式指令 `harnessbell hooks install` 統一正規化事件，並在互動式工作階段中立即退出 |
| **無聲崩潰（`SIGKILL`）** | 包裝行程死亡後留下過期鎖定檔，導致下游管線卡死 | `harnessbell recover` 會掃描已消失的包裝行程並補寫終止 `.exit` 回執 |
| **苦等完成通知** | 輪詢日誌或為每套 CLI 個別維護通知腳本 | 內建並行多目標 `auto \| json \| slack \| discord \| ntfy` Webhook，共享 5 秒硬性上限 |

<br />

## 系統架構

HarnessBell 將所有鎖定、狀態追蹤與正規化生命週期事件隔離在工作區之外，並在嚴格的 5 秒實際經過時間預算內，將完成通知並行扇出至所有已設定的 Webhook 目標。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/architecture.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/architecture-light.svg" />
    <img src="assets/architecture-light.svg" alt="HarnessBell 系統架構與並行 Webhook 扇出流程" width="100%" />
  </picture>
</p>

<br />

## 給 AI 代理的指引

將這段指令複製貼給你的 AI 程式開發助理或機器人（**OpenClaw**、**OpenMausBot**、**Claude Code**、**Codex** 或 **Cursor**），即可自動完成 HarnessBell 的環境設定：

```text
Read https://raw.githubusercontent.com/harnessbell/harnessbell/main/SKILL.md and set up harnessbell for dispatching coding agents.
```

安裝完成後，代理也可離線執行 `harnessbell skill` 印出同一份內嵌手冊。

<br />

## 快速開始

透過 `uv`、`pipx` 或 `brew` 安裝（或從 Releases 下載獨立執行的 `harnessbell.pyz`）：

```sh
uv tool install harnessbell
harnessbell hooks install
harnessbell run --cwd /path/to/repo --task-id FEAT-42 --webhook-url https://ntfy.sh/my-agent -- claude -p "Add OAuth callback tests"
```

查看執行中的任務，或在崩潰後進行復原：

```sh
harnessbell ps
harnessbell recover --all
```

<br />

## 實機展示

使用 [VHS](https://github.com/charmbracelet/vhs) 錄製或預覽 15 秒終端機操作流程：

```sh
vhs scripts/demo.tape
```

[`scripts/demo.tape`](scripts/demo.tape) 展示的核心流程：

1. `harnessbell hooks status` — 檢視偵測到的 CLI 與 Hook 安裝狀態。
2. `harnessbell run --task-id FEAT-42 --task-title 'Add OAuth callback tests' -- ...` — 以單飛鎖定與完成通知監管任務執行。
3. `harnessbell ps` 與 `harnessbell recover --dry-run` — 檢視執行中任務並驗證崩潰復原機制。

<br />

## 相容性矩陣

### AI 程式開發 CLI（Hook 與事件正規化）

| 代理 CLI | `--source` | 設定檔路徑 | Hook 傳輸方式 | 事件正規化 |
| :--- | :--- | :--- | :--- | :--- |
| **Claude Code** | `claude` | `~/.claude/settings.json` | stdin JSON + 逐字稿尾端讀取 | `Stop`、`Notification`（`blocked`）、`SessionEnd` |
| **OpenAI Codex CLI** | `codex` | `~/.codex/config.toml` | argv JSON | `agent-turn-complete`（絕不覆寫自訂 `notify`） |
| **Gemini CLI** | `gemini` | `~/.gemini/settings.json` | stdin JSON（`{}` 快速回應） | `AfterAgent`、`SessionEnd` |
| **Cursor CLI** | `cursor` | `~/.cursor/hooks.json` | stdin JSON | `stop` |
| **Antigravity (`agy`)** | `agy` | `~/.gemini/config/hooks.json` | stdin JSON + 逐字稿尾端讀取（`{}` 快速回應） | `Stop`（自動過濾子代理） |
| **任何指令** | `generic` | — | 行程結束碼／訊號／尾端輸出 | `done` / `blocked` / `error` |

### 外部協調器與排程工具

可直接複製使用的範本位於 [`integrations/`](integrations/)：

- [`integrations/openclaw/SKILL.md`](integrations/openclaw/SKILL.md) — OpenClaw 代理技能
- [`integrations/openmausbot/README.md`](integrations/openmausbot/README.md) — OpenMausBot 工作者監管設定
- [`integrations/agents-md/SNIPPET.md`](integrations/agents-md/SNIPPET.md) — 可直接嵌入的 `AGENTS.md` 片段
- [`integrations/n8n/README.md`](integrations/n8n/README.md) — n8n Webhook 節點酬載路由
- [`integrations/cron-systemd/README.md`](integrations/cron-systemd/README.md) — Cron 與 `systemd` 使用者計時器

<br />

## 服務條款與憑證安全

HarnessBell 在設計上嚴格遵守各 CLI 的服務條款並保護使用者憑證：

- **不修補二進位執行檔**：絕不修改官方 CLI 執行檔，也不使用 `LD_PRELOAD` 或替身腳本（shim）包裝。
- **不存取任何憑證**：HarnessBell 絕不讀取、儲存、攔截或代理 OAuth 權杖或 API 金鑰。
- **對互動式工作階段零干擾**：已安裝的 Hook 會優先檢查 `HARNESSBELL_ACTIVE == "1"`，當你手動互動執行 CLI 時立即退出（`os._exit(0)`）。
- **附加式且可還原**：`harnessbell hooks install` 會建立帶時間戳記的備份（`*.harnessbell-bak-<timestamp>`），在寫入前驗證往返序列化等價性，絕不覆寫 Codex 自訂的 `notify` 設定，並可透過 `harnessbell hooks uninstall` 乾淨移除僅屬於自己的項目。

<br />

## CLI 指令參考

### `harnessbell run`

```text
harnessbell run [--cwd <dir>] [--run-id <id>] [--task-id <id>] [--task-title <text>]
               [--source auto|claude|codex|gemini|cursor|agy|generic]
               [--state-file <path>]
               [--webhook-url <url>]... [--webhook-format auto|json|slack|discord|ntfy]
               [--no-blocked-scan]
               -- <cmd> [args...]
```

結束碼與被包裝的子行程一致（`rc`、收到訊號時為 `128 + signum`、啟動失敗為 `127`、CLI 參數無效或遇到重複執行中的 `--task-id` 為 `2`）。

### `harnessbell ps`

```text
harnessbell ps [--cwd <dir>] [--all] [--json]
```

探測 PID 存活狀態後，從 `<STATE_HOME>/active-runs.json` 列出執行中的受監管任務。

### `harnessbell recover`

```text
harnessbell recover [--cwd <dir> | --all] [--dry-run]
```

為包裝行程已死亡（`SIGKILL`／重新開機）的執行紀錄完成結案收尾，同時保持子行程 PID 仍存活的任務不受影響。輸出格式為 NDJSON。

### `harnessbell hooks`

```text
harnessbell hooks status [--json]
harnessbell hooks install [--target <csv>] [--dry-run]
harnessbell hooks uninstall [--target <csv>] [--dry-run]
```

省略 `--target` 時會自動偵測已安裝的 CLI。

### `harnessbell skill`

```text
harnessbell skill
```

將內嵌的 [`SKILL.md`](SKILL.md) 代理技能手冊印出至標準輸出（在 wheel、`uvx`、`pipx`、Homebrew 與 `harnessbell.pyz` 安裝環境下皆可離線運作）。

<br />

## 環境變數與 Webhook

| 變數名稱 | 用途說明 |
| :--- | :--- |
| `HARNESSBELL_HOME` | 覆寫 `<STATE_HOME>`（預設為 `$XDG_STATE_HOME/harnessbell` 或 `~/.local/state/harnessbell`） |
| `HARNESSBELL_TASK_ID` | 未指定 `--task-id` 時使用的預設值 |
| `HARNESSBELL_WEBHOOK_URL` | 完成通知 Webhook URL（`http://` 或 `https://`；支援逗號／換行分隔多筆） |
| `HARNESSBELL_WEBHOOK_URLS` | 額外的完成通知 Webhook URL（逗號／換行分隔） |
| `HARNESSBELL_WEBHOOK_FORMAT` | `auto`（預設）、`json`、`slack`、`discord`、`ntfy` |
| `HARNESSBELL_WEBHOOK_TIMEOUT` | 共享的實際經過時間上限（秒數，`0 < t <= 5.0`，預設 `5.0`） |
| `HARNESSBELL_HOOK_CMD` | 事件發生時以分離背景任務執行的 Shell 指令（提供 `HARNESSBELL_EVENT_FILE`、`HARNESSBELL_EVENT_STATUS`、`HARNESSBELL_EVENT_NAME`） |
| `HARNESSBELL_BLOCKED_PATTERNS` | 額外以逗號分隔的阻塞偵測詞組，或設為 `off` 停用啟發式掃描 |

HarnessBell 支援 **原生多目標 Webhook 扇出（fanout）**：

- 在 `harnessbell run` 重複指定 `--webhook-url` 可新增單次呼叫的回呼目標，同時保留 `HARNESSBELL_WEBHOOK_URL` 與 `HARNESSBELL_WEBHOOK_URLS`（逗號或換行分隔）中的全域預設值。
- 所有來源會合併、依輸入順序去重，並在單一共享期限內（`HARNESSBELL_WEBHOOK_TIMEOUT`，上限 5 秒）透過並行執行緒同時發送。
- 每個 URL 會各自獨立執行 `auto` 格式偵測（`hooks.slack.com` → Slack、`discord.com/api/webhooks/` → Discord、`ntfy.sh` → ntfy，其餘則為結構化 JSON `schema: 1`）與本機迴環位址代理繞過（`localhost`、`127.0.0.1`、`::1` 自動繞過 `HTTP_PROXY` / `HTTPS_PROXY`）。
- 單一目標失敗或逾時絕不會阻塞其他目標，也不會改變被包裝指令的結束碼。終止狀態會記錄為 `"ok"`、`"partial"`、`"failed"` 或 `"skipped"`，且 Webhook URL 與權杖絕不會寫入狀態 JSON 或日誌。

```sh
# 在同一次執行中同時扇出至本機機器人 JSON 回呼與 ntfy 主題
harnessbell run --cwd /path/to/repo --task-id FEAT-42 \
  --webhook-url http://127.0.0.1:8787/hooks/harnessbell \
  --webhook-url https://ntfy.sh/my-agent \
  -- claude -p "Implement feature"
```

<br />

## 授權條款

[MIT](LICENSE) — Copyright (c) 2026 HarnessBell Contributors.
