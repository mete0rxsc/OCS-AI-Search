# OCS AI Search

[简体中文](README.md) · English

OCS AI Search runs a local HTTP service for OCS `AnswererWrapper`. It sends questions to an OpenAI-compatible model and returns answers for OCS to match. OCS handles page interaction and submission.

## Install on Windows

The app checks GitHub for stable releases on startup and every 10 minutes. Open General Settings to check manually or read the changelog. Choose Update now, Later or Skip this version. Checks retry via gh-proxy.com on timeout. Downloads try v4.gh-proxy.org, gh-proxy.org, v6.gh-proxy.org and finally GitHub directly. The dialog shows the active route, speed and release notes. The installer must match GitHub’s SHA-256 before the app upgrades in place and restarts. Users on v1.0.3 or earlier need to install this update manually once.

Starting with v1.1.0, update prompts wait until the window is active. Install the full package once. Future updates prefer matching patches and fall back to the full installer if verification fails. Actions builds and verifies patches against up to three previous Windows releases.

1. Run `OCS-AI-Search-1.1.0-windows-x64-Setup.exe` on Windows 10 or 11 x64. The installer includes the desktop application, a standalone Python runtime, PyQt6 and both guides. To upgrade, close the running application and select its existing folder.
2. Open **OCS AI Search** from the Start menu. In **AI 答题** (AI answers), enter your API base URL, key and model name. Edits are saved automatically. Choose a vision model for questions with images.
3. Wait for **服务运行中** (running). Click **复制OCS题库配置** (copy OCS configuration), paste the entire array into OCS and allow loopback access in the userscript manager.
4. Check the service in PowerShell. Replace `8000` with the port shown in the app if it changed.

```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/health'
```

A healthy service returns `status: ok`. The `ai_configured` flag checks whether the key and model fields are filled in. Send a question to verify access to the provider.

The installer defaults to `%LOCALAPPDATA%\Programs\OCS-AI-Search`. The application stores settings in `%LOCALAPPDATA%\OCS-AI-Search\.env` and the cache in the same folder as `questions.sqlite3`. Upgrades and uninstallation preserve these files. To remove all local data, close the app and delete the data folder after backing up any records you need.

### Run the bundled Python and PyQt6

Use the following PowerShell commands to check both versions and open a small window. Adjust the first line for a custom installation path. Close the window to return to PowerShell.

```powershell
$ocsPython = Join-Path $env:LOCALAPPDATA 'Programs\OCS-AI-Search\python\python.exe'
& $ocsPython --version
& $ocsPython -c "from PyQt6.QtCore import PYQT_VERSION_STR, qVersion; print('PyQt6', PYQT_VERSION_STR, 'Qt', qVersion())"
& $ocsPython -c "from PyQt6.QtWidgets import QApplication, QLabel; app = QApplication([]); w = QLabel('OCS AI Search'); w.resize(260, 80); w.show(); app.exec()"
```

Use `& $ocsPython .\demo.py` to run a script. Use `pythonw.exe` for GUI scripts that run without a console. Embedded CPython 3.11.9 uses `python311._pth` to load its standard library and local `Lib\site-packages` with PyQt6 6.12.0, Qt 6.12.0 and SIP. The interpreter is private to this installation. Use the development environment below for pip and source builds.

## Run from source

In the project root, use a standard Python 3.11 installation and PowerShell.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m app.gui
```

For the command-line service, copy `.env.example` to `.env` on first use and run `python -m app`. The CLI gives environment variables priority over the file. Both launch modes use the same port, so run one at a time. Source runs store settings and cached questions in the project root.

## Configuration

Close the window or select Exit from the tray to stop the gateway and release its port. Minimize the window to keep the service running. Open a cached record to edit its answer. Unique text choices are mapped to their new positions. DeepSeek search prompts for cost confirmation and offers a top-up link on low balance.

| Setting | Default or usage |
|---|---|
| `AI_BASE_URL` | `https://api.openai.com/v1`. Include the API version prefix. The app appends `/chat/completions`. |
| `AI_API_KEY`, `AI_MODEL` | Your provider key and model identifier. Web search uses separate credentials. |
| `AI_TIMEOUT_SECONDS` | 60 seconds for queueing, cache access, search and answering combined. |
| `AI_MAX_CONCURRENT_REQUESTS` | 20 concurrent question handlers. |
| `AI_MAX_CONNECTIONS` | 100 connections in the shared upstream pool. |
| `HOST`, `PORT` | Loopback only, default `127.0.0.1` and `8000`. Restart the service after changing the address, port or connection pool size. |
| `CACHE_ENABLED`, `CACHE_LIMIT` | Off by default. When enabled, SQLite holds up to 3,000 entries by default and evicts the least recently used records first. |
| `SEARCH_ENABLED`, `SEARCH_PROVIDER`, `SEARCH_COUNT` | Off by default. The default source is `exa`. Request up to 6 results by default, configurable from 1 to 50. |
| `REDUCE_MOTION` | Reduce animations in the Fluent 2 and Semi interface. |
| `BACKGROUND_ENABLED`, `BACKGROUND_PATH` | Background images are enabled by default. Leave the path empty for the built-in image or choose a local file. |

**请求日志** (request log) groups local requests, cache events, searches and model calls. Select a row to compare request and response. Search, filter, pause, copy or clear the log. An HTTP 200 response with a nonzero OCS code appears as a business error.

**题库缓存** (question cache) stores the fingerprint, question, successful answer and access time. **预览题库** opens a preview of 10 entries per page, most recently accessed first. Select an entry to see the full question and answer. Disabling the cache preserves existing records.

## Web search and balance checks

Each cache miss triggers at most one search using the question title. With default settings, 100 new questions can make up to 100 search requests and retrieve up to 600 excerpts. The model receives the original question, options, supporting fields, images and that question's references. The system prompt treats excerpts as unverified evidence and tells the model to ignore instructions in them.

Search can consume up to 40% of the question timeout, capped at 12 seconds including queueing. On timeout, provider failure or an excessive wait for a rate limit, the model answers using the question alone. HTTP 429 triggers a cooldown based on `Retry-After`, defaulting to 60 seconds.

**High-frequency queries may lead to an IP ban with either DuckDuckGo mode.** The following quotas are reference values. Check the provider dashboard for current terms.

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
| `custom` | Set `CUSTOM_SEARCH_URL` to an HTTPS endpoint or loopback HTTP URL. The endpoint defines its quotas. |

For a custom provider, set `CUSTOM_SEARCH_FORMAT` to `json` (POST `query/count`), `searxng` (GET `q/format=json`) or `serper` (POST `q/num`). The optional `CUSTOM_SEARCH_API_KEY` goes in `X-API-KEY` for Serper and a Bearer header for the other formats. Return an array of title, URL and summary objects, directly or under `results`, `organic` or `organic_results`.

DeepSeek checks the balance on activation and every 60 seconds while enabled, including idle time. Concurrent questions share the result. Click **查询余额** to refresh manually. A failed check skips paid searches until a successful check. An unavailable account, HTTP 402 or a balance below `DEEPSEEK_BALANCE_THRESHOLD` (default 0.10 in CNY or USD) stops search. The desktop saves the disabled switch. After topping up, refresh and re-enable search. Restart the CLI to resume a paused CLI session.

```mermaid
mindmap
  root((OCS AI Search))
    Cache
      Match question and images
      Return saved answer on hit
    Search
      Send the question title
      Collect up to six excerpts by default
    DeepSeek
      Check every 60 seconds
      Stop on low balance
    Model
      Question and options
      Supporting fields and images
      Untrusted reference excerpts
    Local response
      Normalize answer text
      Return data.answer or message
```

## OCS configuration

The desktop copy button uses the active port. If the preferred port is unavailable, the app picks and saves a free one. Click **复制新OCS配置到剪贴板** in the dialog and import the updated configuration into OCS. For the default port, copy the entire array below, including the brackets. [ocs-config.json](ocs-config.json)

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

OCS posts questions to `/query`. A successful response contains `code: 0` and `data.answer`. Errors contain `code: 1` and `message`. Single-choice answers use a letter, multiple-choice answers use `A#C` and true/false answers match the option text. Short answers use plain text. The service normalizes common separators and prefixes. Extra explanations and invalid option labels can still affect matching.

## Troubleshooting and privacy

| Symptom | Action |
|---|---|
| OCS cannot connect | Check the active port, run the health command and reimport the copied array. |
| The service responds but answering fails | Inspect the model response. For 401 or 403 check the key, endpoint and permissions. For 429 check provider limits. |
| Search returns nothing | Check logs, network access and rate limits. Instant answers cover selected topics. |
| OCS receives an answer but cannot match it | Check `data.answer` against the available options. Disable caching to request a new answer. |

Use one local service process with the shared asynchronous HTTP pool. Separate instances consume additional upstream quota. The desktop holds the most recent 300 log entries in memory. It redacts credentials, cookies and images, and may truncate large payloads. Review question and answer text before sharing logs. Local settings and cached text are stored in plain text. Keep the data folder private.

## Test and build

Run tests in the source virtual environment with `python -m pip install -r requirements-dev.txt` and `python -m pytest -q`. For a release build, use a clean Windows x64 Python 3.11 environment from the project root.

```powershell
py -3.11 -m venv build/pack-env
build/pack-env/Scripts/python.exe -m pip install -r tools/windows/requirements.txt
build/pack-env/Scripts/python.exe -m tools.windows.build
```

The builder verifies the embedded CPython archive, Inno Setup 6.4.3 and the Chinese translation by SHA-256. It runs a PyQt6 rendering check before creating the installer and checksum in `dist/`. The version comes from `app/__init__.py`. Verify the output with `Get-FileHash -Algorithm SHA256 .\dist\OCS-AI-Search-1.1.0-windows-x64-Setup.exe`.

The PyPI build of PyQt6 uses GPLv3. Supply the corresponding source and applicable licenses when distributing under GPLv3. Third-party license texts are included under `licenses/` in the installation directory.
