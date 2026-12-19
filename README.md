# OCS AI Search

简体中文 · [English](README.en.md)

一个供 OCS `AnswererWrapper` 调用的本地 Python 答题服务。服务只把答案返回给 OCS，不控制课程网页，也不提交答案。

## Windows 安装版

启动时及每 10 分钟检查 GitHub 正式版。在「通用设置」可手动检查更新和查看更新日志。弹窗可选「立即更新」「稍后再说」「不再提示此版本」。检查超时后通过 gh-proxy.com 重试。安装包依次尝试 v4.gh-proxy.org、gh-proxy.org、v6.gh-proxy.org 和 GitHub 直连。下载时可查看线路、速度和更新日志。通过 GitHub 的 SHA-256 校验后自动覆盖安装并重启。v1.0.3 及更早版本需先手动安装一次。

从 v1.1.0 起，应用回到前台后才显示更新提示。首次升级需使用完整安装包。后续更新优先使用匹配当前版本的增量包，校验失败会回退到完整安装。Actions 从最近三个正式版的 Windows ZIP 生成差异包，并在发布前逐一试装和校验。

1. 在 Windows 10 x64 或 Windows 11 x64 上运行 `OCS-AI-Search-1.1.0-windows-x64-Setup.exe`。安装向导会为当前用户安装桌面程序、独立 Python 运行时、PyQt6 和两份使用说明。升级时先退出旧版，再选择原安装目录。
2. 从开始菜单打开 **OCS AI Search**。在「AI 答题」填写接口地址、API Key 和模型名。设置自动保存。图片题需要支持视觉输入的模型。
3. 等待「服务运行中」，点击「复制OCS题库配置」，将完整数组导入 OCS。在用户脚本管理器中允许本机地址。题库缓存和网页搜索可按需开启。
4. 使用 PowerShell 检查本机服务。若界面显示其他端口，请替换命令中的 `8000`。

```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/health'
```

安装版使用 `%LOCALAPPDATA%\OCS-AI-Search` 保存 `.env` 和 `questions.sqlite3`。覆盖安装与卸载均保留该目录，包括以明文存储的密钥。需要彻底清除本机数据时，退出应用并确认备份后再删除该目录。源码版的配置和题库独立存放在项目根目录。

### 使用随附的 Python 和 PyQt6

默认路径为 `%LOCALAPPDATA%\Programs\OCS-AI-Search\python\python.exe`。自定义安装目录时，请相应调整第一行。以下 PowerShell 命令会显示版本并打开一个可关闭的测试窗口。

```powershell
$ocsPython = Join-Path $env:LOCALAPPDATA 'Programs\OCS-AI-Search\python\python.exe'
& $ocsPython --version
& $ocsPython -c "from PyQt6.QtCore import PYQT_VERSION_STR, qVersion; print('PyQt6', PYQT_VERSION_STR, 'Qt', qVersion())"
& $ocsPython -c "from PyQt6.QtWidgets import QApplication, QLabel; app = QApplication([]); w = QLabel('OCS AI Search'); w.resize(260, 80); w.show(); app.exec()"
```

使用 `& $ocsPython .\demo.py` 运行脚本。`pythonw.exe` 适合启动无控制台窗口的图形脚本。随附的 CPython 3.11.9 嵌入版通过 `python311._pth` 加载本地标准库和 `Lib\site-packages` 中的 PyQt6 6.12.0、Qt 6.12.0 及 SIP。安装程序保留系统 PATH。开发、运行 pip 和构建应用请使用下方的 Python 虚拟环境。

## 源码运行要求

- Python 3.11+
- 可调用的 OpenAI-compatible Chat Completions API；图片题需使用支持视觉输入的模型

## 源码安装与运行（Windows PowerShell）

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m app.gui
```

安装依赖后也可双击 [启动桌面端.cmd](启动桌面端.cmd)。桌面端会启动本机服务，在「AI 答题」填写接口地址、密钥和模型名。编辑完成后，程序校验设置并自动写入项目根目录的 `.env`。监听地址、端口及连接池上限在停止并重新启动服务后生效。修改监听地址或端口后，请同步更新 OCS 配置。

命令行模式使用 `python -m app`。首次运行可将 `.env.example` 复制为 `.env`，已有配置的项目可直接使用。命令行优先读取系统环境变量。两个入口共用监听端口，每次选择一个即可。

### AI 答题配置

- `AI_BASE_URL`：兼容接口的 API 根地址，包含 `/v1` 等版本前缀，不要附加 `/chat/completions`
- `AI_API_KEY`：服务商 Key
- `AI_MODEL`：模型名；需支持视觉的模型才能回答图片题
- `AI_TIMEOUT_SECONDS` 限制排队、缓存、网页检索和答题的总耗时
- `AI_MAX_CONCURRENT_REQUESTS`：同时请求 AI 的上限，默认 20
- `AI_MAX_CONNECTIONS`：上游连接池最大连接数，默认 100

运行测试：`python -m pip install -r requirements-dev.txt` 后执行 `python -m pytest -q`。

服务默认仅监听 `127.0.0.1:8000`。健康检查：`GET http://127.0.0.1:8000/health`。`ai_configured` 只表示 Key 和模型字段已填写，不代表上游 Key 或模型实际可用。

## 桌面端

关闭主窗口或在托盘选择「退出」会停止网关并释放端口。需要后台运行时请最小化窗口。点击缓存记录可查看选项和修改答案。文字选择题按选中内容重算标号，旧记录在原顺序命中后补齐选项。开启 DeepSeek 搜索时会提示并发费用，低余额时可点击「去充值」。

- **请求日志** 可按状态筛选、搜索正文、暂停刷新、清空和复制。点击一行可并排查看请求与响应。相同请求组串联本地接口、缓存、搜索和 AI 调用。HTTP 200 且 OCS 返回非零 `code` 时显示「业务失败」。
- **题库缓存** 默认关闭。启用 `CACHE_ENABLED` 后，SQLite 在 `questions.sqlite3` 中保存题目指纹、题干、成功答案和访问时间。命中时直接返回，跳过搜索和模型调用。`CACHE_LIMIT` 默认 3000 条，超出后先删除最久未用的记录。关闭缓存会保留已有数据。点击「预览题库」按最近访问时间倒序查看，每页 10 条。点击记录查看完整题干和答案。旧记录先显示短指纹，再次命中后补齐题干。
- **网页搜索** 默认关闭。启用 `SEARCH_ENABLED` 后，服务把题干发给选中的提供商，将摘要交给 AI 参考。`SEARCH_COUNT` 默认 6 条，可设为 1 至 50，实际条数取决于提供商。检索失败或超时后继续 AI 答题。
- **通用设置** 采用 Fluent 2 与 Semi 风格，默认启用背景图，`REDUCE_MOTION` 可减少动画。打开 `BACKGROUND_ENABLED` 后可选择本地图片，`BACKGROUND_PATH` 为空时使用内置的抽象背景。图片失效时回退到纯白。

### 搜索来源和余额

**DuckDuckGo 两种模式均需留意请求频率。高频搜题可能会被封禁IP。** 下表列出本地限速和提供商公布的参考额度，实际限制以服务商和账户页面为准。

每道缓存未命中的题最多发起一次搜索。100 道新题默认最多请求 100 次搜索，取 600 条参考资料。模型会收到本题题干、选项、图片和对应的参考摘要。日志列出附加资料条数或跳过原因。单题检索含排队最多等待 12 秒，且至多占总超时的 40%。达到限速且无法在时限内发出请求时直接由 AI 答题。HTTP 429 优先遵循 Retry-After，缺省冷却 60 秒。

| 搜索来源 | 配置与额度 |
|---|---|
| [Exa](https://github.com/exa-labs/exa-mcp-server/blob/bbe98d3bafe9f6ed08e76d549e6947c34775296b/api/mcp.ts#L155-L165) | 匿名开源默认每 IP 每秒 2 次、每天 50 次，线上额度可调整。EXA_API_KEY 选填。 |
| [DuckDuckGo 即时摘要](https://api.duckduckgo.com/?q=python&format=json&t=ocs-ai-search) | ddg_instant 免 Key，日额度未知。DDG_INSTANT_PER_MINUTE 本地默认每分钟 20 次。提供摘要、即时答案及相关主题。 |
| [DuckDuckGo 网页搜索](https://serpapi.com/pricing) | duckduckgo 需要 SERPAPI_API_KEY，免费版每月 250 次，每小时保证吞吐量 50 次。DUCKDUCKGO_PER_HOUR 默认 50，每 72 秒一次，首屏最多 11 条。 |
| [Tavily](https://docs.tavily.com/documentation/api-credits) | tavily 需要 TAVILY_API_KEY，基础搜索每次 1 积分，免费版每月 1,000 积分，每分钟 100 次。 |
| [Serper](https://serper.dev/) | serper 需要 SERPER_API_KEY，提供 2,500 次免费试用。 |
| [中文维基百科](https://www.mediawiki.org/wiki/Wikimedia_APIs/Rate_limits) | wikipedia 免 Key，带合规客户端标识每分钟 200 次，日额度未知。 |
| [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/) | crossref 免 Key，学术查询每秒 1 次、并发 1 路，日额度未知。 |

自定义来源选 custom，填写 CUSTOM_SEARCH_URL 完整地址，支持 HTTPS 和本机 HTTP。CUSTOM_SEARCH_FORMAT 可选 json（POST query/count）、searxng（GET q/format=json）或 serper（POST q/num）。选填 CUSTOM_SEARCH_API_KEY，Serper 格式走 X-API-KEY，其余走 Bearer。响应可用 JSON 数组或 results、organic、organic_results 数组。每条读取标题、链接及摘要。

默认的 `SEARCH_PROVIDER=exa` 使用 Exa 托管 MCP 的 `web_search_exa` 工具，免搜索密钥，受公共服务限流和可用性影响。连接异常或超时时，「搜索来源」下方会显示红色网络提示。检索成功后提示自动隐藏。答题模型单独配置。[Exa MCP](https://mcp.exa.ai/mcp)

切换到 `deepseek` 后，只需填写 `DEEPSEEK_API_KEY`。应用固定使用官方搜索与余额接口。服务启用 DeepSeek 搜索时立即查询余额，之后每 60 秒刷新一次，空闲时也会查询。并发题目共享核验结果。查询失败时跳过付费检索，继续 AI 答题，直至下次核验成功。桌面端可点击「查询余额」立即刷新并重新计时。关闭搜索、切换来源或停止服务时结束轮询。[搜索文档](https://api-docs.deepseek.com/zh-cn/api/search/) · [余额文档](https://api-docs.deepseek.com/zh-cn/api/get-user-balance/)

余额低于 `DEEPSEEK_BALANCE_THRESHOLD`（默认 0.10，人民币账户按元，美元账户按美元）、账户不可用或收到 HTTP 402 时提醒充值并停搜。桌面端会将搜索开关同步关闭并保存。充值后可查询余额，再手动打开搜索。命令行模式在当前服务进程内暂停，充值后重启即可。

### 从题目到 OCS 答案

```mermaid
mindmap
  root((OCS AI Search))
    题库缓存
      按题目和图片生成指纹
      命中直接返回答案
    网页搜索
      用题干检索一次
      默认取最多 6 条摘要
      超时或限流时由 AI 独立作答
    DeepSeek 余额
      启用时查询
      每 60 秒刷新
      低余额或 402 停搜
    AI 作答
      题型和题干及选项
      补充信息和图片
      本题摘要仅供核对事实
    本地服务
      清理答案并统一多选分隔符
      成功时返回 data.answer
      失败时返回 message
```

在「请求日志」中展开本题的「AI 答题」请求，可查看发给模型的题目和参考网页摘要。系统提示词要求模型只输出答案并忽略网页中的指令。服务负责整理答案、封装 OCS 响应。模型附带的解释或超出选项范围的标号仍可能影响自动匹配。

## OCS 题库配置

桌面端点击左上角「复制OCS题库配置」，再将剪贴板中的完整数组粘贴到 OCS。服务运行时使用实际监听地址，停止时使用已保存的配置。如果端口被占用或系统拒绝绑定，桌面端会自动分配可用端口，通过本机健康检查后保存到 `.env`。点击弹窗中的「复制新OCS配置到剪贴板」后，记得在 OCS 重新导入。下方示例和独立文件使用默认端口 8000。

服务启动后，在 OCS 添加题库时，直接复制下面**完整数组**（包含最外层 `[` 和 `]`），或打开项目根目录的 [`ocs-config.json`](ocs-config.json) 复制全部内容。注意：OCS 配置顶层需要是数组；不要只复制数组里面的对象，否则会出现 `Spread syntax requires ...iterable[Symbol.iterator] to be a function` 解析错误。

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

在 OCS/用户脚本管理器中允许 `127.0.0.1` 本机连接。多选题提示模型输出 `A#C` 这样的答案；服务会规范化常见分隔符。错误通过非零 `code` 与 `message` 返回，handler 会将其变成无答案提示。

## 并发说明

FastAPI 路由和 AI 客户端均为异步，共享 HTTPX 连接池，并用 semaphore 限制 AI 并发。默认可同时发出 20 个 AI 请求。本项目的并发测试用本地模拟上游验证 10 路同时在途；真实完成速度仍取决于 AI 服务延迟、限流和账户配额。默认单 Uvicorn worker 已可异步处理并发 I/O；不要在同一台机器上为此启动多个实例，否则会重复占用上游配额。

## 常见问题

| 现象 | 操作 |
|---|---|
| OCS 无法连接 | 核对服务状态和实际端口。端口变更后点击弹窗的「复制新OCS配置到剪贴板」，在 OCS 重新导入。 |
| 健康检查正常，答题失败 | 在「请求日志」打开 AI 请求。401 或 403 时核对密钥、接口地址和模型权限，429 时检查上游限速。 |
| 搜索结果为空 | 查看检索日志和限速设置。DuckDuckGo 即时摘要仅覆盖部分主题。Exa 网络异常时检查本地网络。 |
| OCS 收到答案却没有选中 | 查看返回的 `data.answer`。多选应为 `A#C`，判断题应与选项文字一致。关闭缓存可重新请求模型。 |

## 构建 Windows 安装程序

在项目根目录使用 Windows x64 Python 3.11 运行以下命令。首次构建时脚本下载并核对 CPython 嵌入版、Inno Setup 6.4.3 和简体中文翻译的 SHA-256。打包前会使用随附解释器导入 PyQt6 并渲染窗口。版本号取自 `app/__init__.py`。

```powershell
py -3.11 -m venv build/pack-env
build/pack-env/Scripts/python.exe -m pip install -r tools/windows/requirements.txt
build/pack-env/Scripts/python.exe -m tools.windows.build
```

安装程序和 `.exe.sha256` 校验文件位于 `dist/`。可用 `Get-FileHash -Algorithm SHA256 .\dist\OCS-AI-Search-1.1.0-windows-x64-Setup.exe` 核对文件。当前使用 PyPI 版 PyQt6，按 GPLv3 分发时需提供相应源码和许可。安装目录的 `licenses/` 包含第三方许可文本。

## 安全

- `.env` 已加入 `.gitignore`，不要分享或提交真实 Key。
- 服务默认只绑定 loopback；如需局域网访问，需先另行增加身份验证和访问控制。
- 桌面端在内存里保留最近 300 条日志，题干、答案和模型响应可见。程序会隐藏密钥、图片字段和 Cookie，超长报文会截断或省略。分享截图或复制详情前请检查内容。
- 设置文件中的密钥及缓存中的题干、答案以明文保存在本机。Git 忽略 `.env`、SQLite 数据库和日志预览文件。
