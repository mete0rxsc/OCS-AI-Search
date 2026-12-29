<p align="center">
  <img src="docs/icon.png" width="96" height="96" alt="OCS AI Search">
</p>
<h1 align="center">OCS AI Search</h1>
<p align="center">Connect OCS to your AI model, with optional web search and a local question cache.</p>
<p align="center">
  <a href="README.md">简体中文</a> · <strong>English</strong> · <a href="https://github.com/mete0rxsc/OCS-AI-Search/releases/latest">Download for Windows</a> · <a href="https://github.com/mete0rxsc/OCS-AI-Search/releases">Release notes</a> · <a href="https://github.com/mete0rxsc/OCS-AI-Search/blob/main/LICENSE">GPL-3.0</a>
</p>

**You need [OCS](https://github.com/ocsjs/ocsjs) and access to one of the model APIs listed below.** OCS reads questions from the course page and matches the answers. OCS AI Search runs locally, receives each question, calls your model and returns the answer in the format OCS expects. Image questions require a model that supports vision.

> [!IMPORTANT]
> **v1.1.0 is the first release with the built-in incremental updater.** Upgrade from v1.0.x with the full installer once. Future releases will offer a smaller patch when one matches your installed version.

## Connect OCS on Windows

1. **Install the desktop app.** On Windows 10 version 1809 or later or Windows 11 (x64), download the file ending in `windows-x64-Setup.exe` from [Releases](https://github.com/mete0rxsc/OCS-AI-Search/releases/latest). Alternatively, extract the entire `windows-x64.zip` archive and run `OCS-AI-Search.exe`. Both packages include Python and PyQt6.
2. **Complete first-run setup.** Enter the base or full API URL, model ID and required key. Check the detected protocol and request URL. Choose whether to enable web search and local caching. Click **保存配置** to save to `.env`, then **完成** on the fireworks page to start the service. Existing configurations open directly in the main window. You can edit the model settings under **AI 答题**.
3. **Add the local question bank.** When the header shows **服务运行中**, click **复制OCS题库配置**. Paste the entire array into OCS and allow `127.0.0.1` in your userscript manager.
4. **Check one question.** Use OCS to query a practice question. In **请求日志**, expand the local and model requests in the same group. A response with `code: 0` and `data.answer` means the service returned an answer.

The default address is `127.0.0.1:8000`. If the port is busy, the desktop app picks an available port and saves it. Click **复制新OCS配置到剪贴板** in the prompt and **import the new configuration into OCS**. Minimize the app to keep the gateway running. Closing the window or exiting from the system tray stops it. On a second launch, confirm to restart the previous instance or cancel to return to it.

## Model APIs

`AI_PROTOCOL=auto` checks the full path first, then the provider hostname and port. A generic relay ending in `/v1` defaults to Chat Completions. Override the protocol if needed and preview the final URL. Detection runs locally.

| Protocol | AI_PROTOCOL | Example request path |
| --- | --- | --- |
| DeepSeek official | `deepseek` | `https://api.deepseek.com/chat/completions` |
| OpenAI Chat Completions | `chat` | `/v1/chat/completions` |
| OpenAI Responses | `responses` | `/v1/responses` |
| Anthropic Messages | `anthropic` | `/v1/messages` |
| Google Gemini | `gemini` | `/v1beta/models/{model}:generateContent` |
| Ollama Chat | `ollama` | `/api/chat` |

The app removes repeated route suffixes. A model in a full Gemini URL takes precedence over `AI_MODEL`. For local Ollama, enter `http://localhost:11434` and leave the key blank. Gemini and Ollama require Base64 images for image questions.

## How an answer travels through the app

```mermaid
flowchart TD
    O[OCS] -->|Question, type, options and images| L[Local service /query]
    L --> C{Cache enabled and match found?}
    C -->|Yes| M[Map the saved text to the current options]
    C -->|No| S{Web search enabled?}
    S -->|Yes| W[Search by question title and collect snippets]
    S -->|No| A[Model answers using the question and available context]
    W --> A
    A --> N[Normalize the answer and cache it if enabled]
    N --> R[Return the answer to OCS]
    M --> R
```

Suppose the largest planet in the solar system is listed as **B. Jupiter**. The cache stores the option text. If Jupiter moves to **D** when the same text question reappears, a successful match returns **D** immediately and skips both web search and the model call.

| Desktop page | What you can do |
| --- | --- |
| 题库缓存 · Cache | Enable SQLite caching (`CACHE_ENABLED`), set `CACHE_LIMIT` (default 3,000) and browse 10 records per page. Click a record to inspect the options and edit the answer. Caching starts off. Disabling it preserves existing records. |
| 请求日志 · Requests | Search or filter the latest 300 entries. Expand a row to compare its request and response and trace cache, search and model activity. |
| 通用设置 · General | Change the listening port, select a built-in or custom background, reduce motion, check for updates and read release notes. |

## Question banks, sharing and review

In **题库缓存**, use **新建分类** to create a category. With caching enabled, choose **新题存入** at the top right of the **请求日志** home page to automatically save new questions in that category. Both pages share the selection, and the app remembers it across restarts. Existing and uncategorized questions go to **默认题库**. Lookups search all categories. In **预览题库**, click a question to change its category or answer. To move several questions, check rows on the current page, pick a destination and click **移动所选**.

- **Share a bank.** Click **导出全部题库 JSON** for all pages, or select a category in the preview and click **导出当前分类**. The UTF-8 JSON includes questions, options, answers, selected text, categories and access times.
- **Import a bank.** Choose **导入题库 JSON**. This merges categories and keeps local answers and categories for duplicates. If the combined bank exceeds capacity, raise **最多保存条数** and retry the import. You can manage banks while caching is disabled. Enable caching to use them for answers.

### External AI review

Open **二次校验** and choose all questions or a category. Click **导出校验题目 JSON** and **复制提示词**. Send the file and prompt to an external AI. The file includes the same prompt and the questions. Original answers stay local. This works without a review API. Save the response as UTF-8 JSON and click **导入校验结果**. Use the exported ID for each question and omit any uncertain answers.

~~~json
{"format":"ocs-external-results-v1","items":[{"id":"replace with actual question id","answer":"A#C"}]}
~~~

Review disagreements and click **确认应用** to apply your choices. Duplicate, stale or out-of-scope IDs invalidate the batch. Review skips known image questions, incomplete records and pending disagreements.

### Independent API review and resolving differences

1. Set the review protocol, URL, API key and model (`REVIEW_PROTOCOL`, `REVIEW_BASE_URL`, `REVIEW_API_KEY` and `REVIEW_MODEL`). All five model protocols are available. Choose a different model or endpoint. Open **二次校验**, check the question count and select **开始 API 校验**.
2. Each eligible question uses one request with the question, options and available supplemental text. The original answer stays local. The app skips known image questions and records missing the question or required options. Older records use available text until another cache hit supplies more details.
3. Choose **保留原答案** (keep original) or **采用校验答案** (use review) for each disagreement. For a third opinion, select **导出差异 JSON** and ask another AI to follow the file's `instructions`. Save its response as JSON and click **导入 AI 选择**.
4. Check the selections and click **确认应用**. Pending disagreements survive restarts. Copy each ID from the exported file and use `original` or `review` for the choice.

```json
{"choices":[{"id":"replace with actual exported id","choice":"review"}]}
```

## Web search

Search starts off (`SEARCH_ENABLED=false`). Choose a provider in **网页搜索** and enable it. `SEARCH_COUNT` defaults to **6 results per search**, adjustable from 1 to 50. A batch of 100 uncached questions triggers at most 100 question searches. The number of usable snippets varies. If search times out, is rate limited or returns nothing, the model can still answer the original question.

The search provider receives the question title. The model gets the question type, title, options, available hints and images, and reference snippets for that question. Expand the **AI 答题** request to see the context. The model is instructed to return just the answer. The local service normalizes the result and builds the OCS response.

| Provider | Credentials and limits |
|---|---|
| `exa` | Optional `EXA_API_KEY`. The open-source MCP defaults are 2 anonymous requests per second and 50 per day per IP. Hosted limits can vary. A red network notice appears after connection errors. [Exa MCP](https://mcp.exa.ai/mcp) |
| `deepseek` | Set `DEEPSEEK_API_KEY`. The app uses the official paid API endpoints. [Search](https://api-docs.deepseek.com/api/search/) · [Balance](https://api-docs.deepseek.com/api/get-user-balance/) |
| `ddg_instant` | Keyless instant answers, summaries and related topics. Local `DDG_INSTANT_PER_MINUTE` defaults to 20. Daily quota unknown. |
| `duckduckgo` | Set `SERPAPI_API_KEY`. Local `DUCKDUCKGO_PER_HOUR` defaults to 50, or 72 seconds between calls. The reference free plan includes 250 searches per month. [SerpApi](https://serpapi.com/pricing) |
| `tavily` | `TAVILY_API_KEY`. Basic search uses one credit per request. Reference free tier of 1,000 credits per month and 100 requests per minute. [Tavily](https://docs.tavily.com/documentation/api-credits) |
| `serper` | `SERPER_API_KEY`. Trial allowance of 2,500 searches. [Serper](https://serper.dev/) |
| `wikipedia` | Keyless Chinese Wikipedia search. Identified clients can make up to 200 requests per minute. [Wikimedia](https://www.mediawiki.org/wiki/Wikimedia_APIs/Rate_limits) |
| `crossref` | Keyless scholarly metadata. One public query per second with one in flight. [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/) |
| `custom` | Set `CUSTOM_SEARCH_URL` to an HTTPS endpoint or loopback HTTP URL. The provider sets the quotas. |

**Frequent DuckDuckGo searches may result in an IP ban.** Local pacing controls request frequency. Provider quotas vary by account and may change. Keyless search still requires a separately configured answer model.

### DeepSeek balance alerts

DeepSeek search uses fixed official endpoints. The app checks the balance immediately and every 60 seconds while enabled. Click **查询余额** to refresh it. If the balance drops below `DEEPSEEK_BALANCE_THRESHOLD` (default 0.10 in the account currency), the account becomes unavailable or the provider returns HTTP 402, the desktop app turns search off and prompts you to top up. A failed balance check temporarily suspends paid searches. Concurrent searches can incur charges between checks.

After [adding funds](https://platform.deepseek.com/top_up), check the balance and enable search again. Restart the service in command-line mode. [Balance API](https://api-docs.deepseek.com/api/get-user-balance/)

<details>
<summary>Custom search endpoints</summary>

Set `CUSTOM_SEARCH_FORMAT` to `json` for POST with `query` and `count`, `searxng` for GET with `q` and `format=json`, or `serper` for POST with `q` and `num`. The optional `CUSTOM_SEARCH_API_KEY` goes in `X-API-KEY` for Serper and a Bearer header otherwise. Return an array or wrap it in `results`, `organic` or `organic_results`.

</details>

## Updates and local data

The desktop app checks for stable GitHub releases at startup and every 10 minutes. Background prompts wait until the main window is active. Choose **稍后再说** to be reminded at startup or at the next check, or **不再提示此版本** to skip that version. You can always check manually and read release notes under **通用设置**.

Choose the patch or full installer in the update dialog. Open **下载节点** to measure time to first byte. Automatic downloads try `v4.gh-proxy.org`, `gh-proxy.org`, `v6.gh-proxy.org` and direct GitHub in order. Selecting a node restricts the download to that route. Release checks retry through `gh-proxy.com` on network errors.

The app verifies SHA-256 before installation. If patch download or pre-install validation fails, it downloads the full installer. After installation, the app restarts and displays release notes. In-app upgrades preserve desktop shortcut placement.

| Distribution | Settings and question cache |
| --- | --- |
| Windows installer and extracted Windows ZIP | `%LOCALAPPDATA%/OCS-AI-Search` |
| Desktop and CLI from source | Project root |

Settings live in `.env` and the cache in `questions.sqlite3`. Upgrades and uninstallation preserve the user data directory. Exit the app before copying these files to another installation.

## OCS configuration

The desktop copy button uses the active port. For manual setup, copy the entire [ocs-config.json](ocs-config.json) array, including the outer brackets.

<details>
<summary>Show the full configuration for port 8000</summary>

```json
[
  {
    "name": "本地 AI 答题",
    "homepage": "http://127.0.0.1:8000/health",
    "url": "http://127.0.0.1:8000/query",
    "method": "post",
    "type": "GM_xmlhttpRequest",
    "contentType": "json",
    "headers": {
      "Content-Type": "application/json"
    },
    "data": {
      "title": "${title}",
      "options": "${options}",
      "type": "${type}",
      "images": {
        "handler": "return (env) => env.images"
      },
      "suggestion_title": "${suggestion_title}",
      "suggestion_options": "${suggestion_options}"
    },
    "handler": "return (res) => res.code === 0 ? [undefined, res.data.answer] : [res.message, undefined]"
  }
]
```

</details>

Single-choice answers use a letter, multiple-choice answers use `#` between labels (for example `A#C`), and true/false answers use the option text. On success OCS reads `data.answer`. On failure it reads `message`. Check the response code in the body even for HTTP 200.

## Concurrency and timeouts

`AI_MAX_CONCURRENT_REQUESTS` defaults to 20 and `AI_MAX_CONNECTIONS` to 100. The 60-second question timeout (`AI_TIMEOUT_SECONDS`) includes queuing, search and model calls. Search gets the smaller of 12 seconds and 40% of that timeout. Search providers returning HTTP 429 are paused according to `Retry-After`, defaulting to 60 seconds. Restart the service after changing the host, port or connection pool limit.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| OCS cannot connect | Run `Invoke-RestMethod 'http://127.0.0.1:8000/health'` in PowerShell with the displayed port. Check userscript permissions and reimport the configuration. |
| HTTP 404 or 405 | Use `POST /query` locally. For upstream errors, check the protocol, final POST URL and model ID against the provider’s docs. |
| Health check passes but the model fails | `ai_configured` indicates that the required local settings are present. Check endpoint and permissions for 401/403, and quotas and concurrency for 429. |
| No search results | Inspect the search log for a skip reason, network error, balance issue or rate limit. DuckDuckGo instant answers cover selected topics. |
| The answer does not match | Compare `data.answer` with the options. Look for extra model commentary or edit a cached answer in **预览题库**. |

## Run from source

Use Python 3.11 or later. Run these PowerShell commands from the project root.

```powershell
py -3.11 -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements.txt
./.venv/Scripts/python.exe -m app.gui
```

For subsequent launches, double-click `启动桌面端.cmd`. To run only the service, set `AI_BASE_URL`, `AI_PROTOCOL`, `AI_API_KEY` and `AI_MODEL` in `.env` using [.env.example](.env.example), then run `./.venv/Scripts/python.exe -m app`.

<details>
<summary>Test, build and release</summary>

Use Windows x64 and Python 3.11. The test commands use the development environment above. Packaging uses a separate virtual environment.

```powershell
./.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
./.venv/Scripts/python.exe -m pytest -q

py -3.11 -m venv build/pack-env
./build/pack-env/Scripts/python.exe -m pip install -r tools/windows/requirements.txt
./build/pack-env/Scripts/python.exe -m tools.windows.build
```

The installer and SHA-256 file are written to `dist/`. The version comes from `app/__init__.py`. Pushing a matching tag such as `v1.2.1` triggers GitHub Actions to build and publish the installer, Windows ZIP, source ZIP and checksums. The workflow builds and replays patches for up to three eligible previous stable releases. Runtime changes require a full installation.

The bundled interpreter at `%LOCALAPPDATA%/Programs/OCS-AI-Search/python/python.exe` includes PyQt6. This project uses GNU GPL v3. The Windows distribution includes third-party licenses in `licenses/`.

</details>
