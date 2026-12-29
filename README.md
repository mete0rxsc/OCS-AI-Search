<p align="center">
  <img src="docs/icon.png" width="96" height="96" alt="OCS AI Search">
</p>
<h1 align="center">OCS AI Search</h1>
<p align="center">给 OCS 网课助手接入你的 AI 模型，按需启用网页搜索和本地题库。</p>
<p align="center">
  <strong>简体中文</strong> · <a href="README.en.md">English</a> · <a href="https://github.com/mete0rxsc/OCS-AI-Search/releases/latest">下载 Windows 版</a> · <a href="https://github.com/mete0rxsc/OCS-AI-Search/releases">更新日志</a> · <a href="https://github.com/mete0rxsc/OCS-AI-Search/blob/main/LICENSE">GPL-3.0</a>
</p>

**使用前请准备好 [OCS 网课助手](https://github.com/ocsjs/ocsjs) 和下表中任一种模型接口。** OCS 负责读取课程页面上的题目和匹配答案。OCS AI Search 在你的电脑上运行，接收题目、调用模型，再按 OCS 题库格式返回结果。图片题需要支持视觉输入的模型。

> [!IMPORTANT]
> **v1.1.0 首次内置增量更新器。** 从 v1.0.x 升级，请先完整安装一次。之后如果发布页有匹配的增量包，应用会优先提供增量更新，并显示可节省的下载量。

## 从安装到接通 OCS

1. **安装桌面端。** 在 Windows 10（1809 及以上）或 Windows 11 x64 上，从 [Releases](https://github.com/mete0rxsc/OCS-AI-Search/releases/latest) 下载以 `windows-x64-Setup.exe` 结尾的安装包。也可以完整解压 `windows-x64.zip` 后运行 `OCS-AI-Search.exe`。两种发行包都自带 Python 和 PyQt6。
2. **完成首次设置。** 填写接口地址、模型 ID 和服务商要求的 API Key，核对自动识别的协议和请求地址。依次选择是否开启联网搜索和本地题库缓存，点击「保存配置」写入 `.env`，看到烟花后点击「完成」启动服务。已有配置的用户会直接进入主界面，可在「AI 答题」等页面修改设置。
3. **导入题库。** 等待顶部显示「服务运行中」，点击左上角「复制OCS题库配置」。在 OCS 中添加题库，粘贴剪贴板里的完整数组，并在用户脚本管理器中允许连接 `127.0.0.1`。
4. **验证一次请求。** 让 OCS 查询一道练习题，打开「请求日志」，展开同一组的「本地接口」和「AI 答题」。看到 `code: 0` 和 `data.answer` 即表示本地服务已返回答案。

默认监听 `127.0.0.1:8000`。若端口被占用，桌面端会改用可用端口并保存。点击弹窗里的「复制新OCS配置到剪贴板」后，**在 OCS 中重新导入**。最小化可以保持服务运行，关闭主窗口或从托盘退出会停止网关。重复启动时，选择「确定」会先关闭旧实例并等待端口释放，选择「取消」会回到已有窗口。

## 模型接口

`AI_PROTOCOL=auto` 优先识别完整路径，再根据官方域名和端口判断。中转站只给出 `/v1` 时默认使用 Chat Completions。若服务商要求其他协议，请手动选择，并在预览中核对最终地址。识别过程在本地完成。

| 协议 | AI_PROTOCOL | 请求路径示例 |
| --- | --- | --- |
| DeepSeek 官方 | `deepseek` | `https://api.deepseek.com/chat/completions` |
| OpenAI Chat Completions | `chat` | `/v1/chat/completions` |
| OpenAI Responses | `responses` | `/v1/responses` |
| Anthropic Messages | `anthropic` | `/v1/messages` |
| Google Gemini | `gemini` | `/v1beta/models/{model}:generateContent` |
| Ollama Chat | `ollama` | `/api/chat` |

可以直接粘贴完整地址，程序会清理重复的路径后缀。Gemini 完整地址中的模型名优先于 `AI_MODEL`。本地 Ollama 可填 `http://localhost:11434`，密钥留空。Gemini 和 Ollama 图片题需要 Base64 图片。

在首次设置、「AI 答题」或「题库二次校验」中选择「DeepSeek 官方」，填写对应的 API Key，程序自动填入并锁定官方地址。默认使用 Flash（`deepseek-flash`），纯文本题也可选择 Pro（`deepseek-v4-pro`）。[DeepSeek 官方模型说明](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)

## 一道题如何得到答案

```mermaid
flowchart TD
    O[OCS 网课助手] -->|题干、题型、选项和图片| L[本地服务 /query]
    L --> C{启用缓存且命中？}
    C -->|是| M[按当前选项顺序匹配答案]
    C -->|否| S{开启网页搜索？}
    S -->|是| W[用题干检索，提取可用摘要]
    S -->|否| A[AI 根据原题和可用资料作答]
    W --> A
    A --> N[整理答案格式，按设置写入缓存]
    N --> R[返回给 OCS]
    M --> R
```

例如「太阳系中，哪颗行星最大？」第一次的答案是 **B · 木星**。开启题库缓存后，程序会保存选项内容。再次遇到相同的文字选择题，如果「木星」移到 D，匹配成功时就直接返回 **D**，跳过搜索和模型调用。

| 功能 | 使用方法 |
| --- | --- |
| 题库缓存 | `CACHE_ENABLED` 默认关闭。开启后用 SQLite 保存最近使用的 3,000 条记录，可修改 `CACHE_LIMIT` 上限。「预览题库」每页显示 10 条，点击记录可查看选项并修改答案。关闭缓存会保留记录。 |
| 请求日志 | 查看最近 300 条记录，按状态筛选或搜索正文。展开一行可对照请求和响应，排查模型、检索和缓存各环节。 |
| 通用设置 | 修改监听端口、切换内置或自定义背景、减少动画、检查更新及查看更新日志。 |

## 题库分类、分享与校验

在「题库缓存」中点击「新建分类」，例如「英语卷1」。开启缓存后，在首页「请求日志」右上角的「新题存入」选择分类，之后保存的新题会自动归入该分类。首页与「题库缓存」页同步选择，重启后沿用上次设置。旧记录和未分类的题目归入「默认题库」。答题时会查询所有分类。在「预览题库」中，可以点击题目修改分类和答案，也可以勾选本页多道题，选好目标分类后点击「移动所选」。

- **分享题库**。点击「导出全部题库 JSON」可导出所有分页。要分享单个分类，在预览中选中该分类并点击「导出当前分类」，例如生成「英语卷1题库.json」。文件包含题干、选项、答案、选中的选项文本、分类和访问时间，使用 UTF-8 编码。
- **接收题库**。点击「导入题库 JSON」选择收到的文件。程序按文件中的分类合并题目，重复题保留本地答案和分类。合并后超过容量会取消整次导入，调高「最多保存条数」后可重试。关闭缓存时也可管理题库，开启后即可用于答题。

### 外部 AI 校验

打开「二次校验」，选择全部题库或某个分类。点击「导出校验题目 JSON」和「复制提示词」，将文件与提示词一起交给外部 AI。此流程无需配置校验 API。文件内含相同的固定提示词和题目，原答案保留在本地。把 AI 回复保存为 UTF-8 JSON 后点击「导入校验结果」。每题沿用导出文件中的 id，允许省略无法确定的题目。

~~~json
{"format":"ocs-external-results-v1","items":[{"id":"替换成校验题目中的实际 id","answer":"A#C"}]}
~~~

程序会列出差异，选好答案后点击「确认应用」才会写入。重复、过期或超出当前范围的 id 会使整批结果失效。已标记的图片题、缺少题干或必要选项的记录以及已有待确认差异的题目会跳过。

### 独立 API 校验与差异处理

1. 填写独立的校验协议、接口地址、API Key 和模型（对应 `REVIEW_PROTOCOL`、`REVIEW_BASE_URL`、`REVIEW_API_KEY`、`REVIEW_MODEL`）。支持「AI 答题」中的五种协议。选择另一模型或接口，点击「二次校验」核对题数，再点击「开始 API 校验」。
2. 程序逐题发送题干、选项和可用补充信息，每题调用一次校验模型。原答案留在本地。已标记的图片题、缺少题干或必要选项的记录会跳过。旧记录按现有文字校验，原题再次命中后可补齐题型等信息。
3. 遇到差异时逐题选择「保留原答案」或「采用校验答案」。也可以点击「导出差异 JSON」，把文件交给第三方 AI，要求它遵循文件中的 `instructions`。将返回内容保存为 JSON，点击「导入 AI 选择」。
4. 检查选择后点击「确认应用」。未处理的差异保存在本地，重启后仍可导入。每条选择的 `id` 取自差异文件，`original` 保留原答案，`review` 采用校验答案。示例输出如下。

```json
{"choices":[{"id":"替换成差异文件中的实际 id","choice":"review"}]}
```

## 网页搜索

搜索默认关闭（`SEARCH_ENABLED=false`）。在「网页搜索」中选择来源并开启，`SEARCH_COUNT` 默认每次请求 **6 条结果**，可设为 1–50 条。100 道未命中缓存的新题最多触发 100 次题干检索。实际摘要条数取决于来源。搜索超时、限流或无可用摘要时，程序继续用原题请求模型。

检索只发送题干。模型收到题型、题干、选项、可用的补充信息和图片，以及本题的参考摘要。展开「AI 答题」请求即可查看附加的资料。模型按提示只输出答案，本地服务负责整理格式以及封装 OCS 响应。

| 来源 | 密钥和限制 |
| --- | --- |
| [Exa](https://github.com/exa-labs/exa-mcp-server/blob/bbe98d3bafe9f6ed08e76d549e6947c34775296b/api/mcp.ts#L155-L165) · `exa` | 默认来源。`EXA_API_KEY` 选填。开源 MCP 匿名默认值为每 IP 每秒 2 次、每天 50 次，托管服务额度可能变化。连接异常时界面会显示网络提示。 |
| [DeepSeek](https://api-docs.deepseek.com/zh-cn/api/search/) · `deepseek` | 填写 `DEEPSEEK_API_KEY`，使用固定官方接口，按量计费。 |
| DuckDuckGo 即时摘要 · `ddg_instant` | 免 Key，提供即时答案、摘要和相关主题。日额度未知。本地 `DDG_INSTANT_PER_MINUTE` 默认每分钟 20 次。 |
| [DuckDuckGo 网页搜索](https://serpapi.com/pricing) · `duckduckgo` | 需要 `SERPAPI_API_KEY`。免费方案参考值为每月 250 次，本地 `DUCKDUCKGO_PER_HOUR` 默认每小时 50 次。 |
| [Tavily](https://docs.tavily.com/documentation/api-credits) · `tavily` | 需要 `TAVILY_API_KEY`。基础搜索每次 1 积分，免费方案参考值为每月 1,000 积分。 |
| [Serper](https://serper.dev/) · `serper` | 需要 `SERPER_API_KEY`。试用额度参考值为 2,500 次。 |
| [中文维基百科](https://www.mediawiki.org/wiki/Wikimedia_APIs/Rate_limits) · `wikipedia` | 免 Key，仅检索中文百科，日额度未知。 |
| [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/) · `crossref` | 免 Key，检索学术文献。公共查询每秒 1 次、并发 1 路。 |
| 自定义 · `custom` | 填写 `CUSTOM_SEARCH_URL`，支持 HTTPS 或本机 HTTP，密钥 `CUSTOM_SEARCH_API_KEY` 选填。 |

**DuckDuckGo 高频搜题可能会被封禁IP。** 本地限速用于控制发出请求的频率，实际可用额度以服务商和账户为准。免搜索密钥的来源仍需单独配置答题模型。

### DeepSeek 余额提醒

开启 DeepSeek 搜索后，服务立即查询余额，此后每 60 秒刷新一次。可点击「查询余额」手动刷新。余额低于 `DEEPSEEK_BALANCE_THRESHOLD`（默认 0.10，按账户币种计算）、账户不可用或收到 HTTP 402 时，桌面端会提示充值并关闭搜索。余额核验失败时暂时跳过付费搜索。高并发期间，两次检查之间仍可能产生费用。

[充值](https://platform.deepseek.com/top_up) 后查询余额并重新开启搜索。命令行模式请重启服务。[余额接口文档](https://api-docs.deepseek.com/zh-cn/api/get-user-balance/)

<details>
<summary>自定义搜索接口格式</summary>

用 `CUSTOM_SEARCH_FORMAT` 选择格式。`json` 以 POST 发送 `query` 和 `count`，`searxng` 以 GET 发送 `q` 和 `format=json`，`serper` 以 POST 发送 `q` 和 `num`。配置密钥后，Serper 格式使用 `X-API-KEY`，其他格式使用 Bearer。响应可以是数组，也可以把结果数组放在 `results`、`organic` 或 `organic_results` 中。

</details>

## 更新与数据位置

桌面端启动时及每 10 分钟检查一次 GitHub 正式版。后台发现更新时，提示会等到主窗口回到前台。「稍后再说」会在下次启动或定时检查时再次提醒，「不再提示此版本」只跳过该版本。「通用设置」可以手动检查更新和查看更新日志。

更新窗口可选增量包或完整安装包。展开「下载节点」可查看首字节延迟。自动模式依次尝试 `v4.gh-proxy.org`、`gh-proxy.org`、`v6.gh-proxy.org` 和 GitHub 直连。手动选择后只使用所选节点。版本查询遇到网络错误时通过 `gh-proxy.com` 重试。

下载后会核对 SHA-256。增量包下载或安装前校验失败时，应用会自动下载完整安装包。安装完成后自动重启并显示更新日志。应用内升级保留现有桌面快捷方式的位置。

| 运行方式 | 配置与题库所在目录 |
| --- | --- |
| Windows 安装版、解压版 | `%LOCALAPPDATA%/OCS-AI-Search` |
| 源码桌面端、命令行服务 | 项目根目录 |

设置保存在 `.env`，题库保存在 `questions.sqlite3`。覆盖安装和卸载会保留用户数据。迁移前请退出应用，再复制这两个文件。

## OCS 题库配置

优先使用桌面端复制的配置，它包含实际监听端口。手动导入时请复制 [ocs-config.json](ocs-config.json) 的完整数组，包括最外层的方括号。

<details>
<summary>展开默认端口 8000 的完整配置</summary>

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

单选返回选项标号，多选以 `#` 分隔（例如 `A#C`），判断题使用选项原文。成功时 OCS 读取 `data.answer`，失败时读取 `message`。HTTP 200 也可能带有非零业务码。

## 并发说明

`AI_MAX_CONCURRENT_REQUESTS` 默认允许同时处理 20 个请求，`AI_MAX_CONNECTIONS` 默认限制连接池为 100 个连接。`AI_TIMEOUT_SECONDS` 默认给每道题 60 秒，包含排队、检索和模型调用。搜索等待上限为 12 秒和总超时的 40% 中较小的值。搜索服务返回 HTTP 429 时按 `Retry-After` 冷却，缺省 60 秒。修改监听地址、端口或连接池上限后，请重启服务。

## 常见问题

| 现象 | 检查方法 |
| --- | --- |
| OCS 无法连接 | 用 PowerShell 执行 `Invoke-RestMethod 'http://127.0.0.1:8000/health'`，按界面替换端口。核对脚本管理器权限并重新导入配置。 |
| HTTP 404 或 405 | 本地题库应使用 `POST /query`。若是上游报错，请在「AI 答题」对照服务商文档核对协议、最终 POST 地址和模型 ID。 |
| 健康检查成功，答题仍失败 | `ai_configured` 只表示本地配置齐全。展开日志，401/403 检查接口和权限，429 检查配额与并发。 |
| 搜索结果为空 | 查看「网页搜索」日志中的跳过原因。检查网络、余额与限速，DuckDuckGo 即时摘要仅覆盖部分主题。 |
| 返回答案与选项不符 | 对照 `data.answer` 和原题选项，检查模型是否附加了解释。若命中旧答案，在「预览题库」中修改记录。 |

## 从源码运行

使用 Python 3.11 或更高版本，在项目根目录执行以下 PowerShell 命令。

```powershell
py -3.11 -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements.txt
./.venv/Scripts/python.exe -m app.gui
```

之后可双击 `启动桌面端.cmd`。只运行本地服务时，按 [.env.example](.env.example) 配置 `AI_BASE_URL`、`AI_PROTOCOL`、`AI_API_KEY` 和 `AI_MODEL`，再运行 `./.venv/Scripts/python.exe -m app`。

<details>
<summary>测试、打包和发布</summary>

在 Windows x64 上使用 Python 3.11。前两条命令使用上一步创建的开发环境，打包使用独立虚拟环境。

```powershell
./.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
./.venv/Scripts/python.exe -m pytest -q

py -3.11 -m venv build/pack-env
./build/pack-env/Scripts/python.exe -m pip install -r tools/windows/requirements.txt
./build/pack-env/Scripts/python.exe -m tools.windows.build
```

本地安装包及其 SHA-256 校验文件位于 `dist/`。版本号取自 `app/__init__.py`。推送匹配的版本标签（如 `v1.2.1`）会触发 GitHub Actions 构建并发布安装包、Windows ZIP、源码 ZIP 和校验文件。工作流会尝试为最近三个符合条件的正式版生成增量包，并回放验证。Python 运行时变化时使用完整安装包。

安装版随附的 Python 默认位于 `%LOCALAPPDATA%/Programs/OCS-AI-Search/python/python.exe`，可以直接导入 PyQt6。项目采用 GNU GPL v3，第三方许可证随程序放在 `licenses/` 目录。

</details>
