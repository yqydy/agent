# 高校智慧党建 AI 系统 Windows 运行

## 新电脑首次安装

本仓库不含已构建的运行包或模型凭据。目标系统为 Windows x64，需要 Python 3.12、Node.js 22、Go 1.26 和支持 UCRT/POSIX 线程的 MinGW-w64 GCC/G++，并将相应工具加入 PATH。取得上游 WeKnora v0.9.1 源码后，在本项目目录依次执行（将源码与 Python 路径替换为本机路径）：

```powershell
.\scripts\Build-WeKnora.ps1 -SourceDir 'E:\build\WeKnora-0.9.1'
.\scripts\Setup-DocReader.ps1 -SourceDir 'E:\build\WeKnora-0.9.1' -Python 'C:\Python312\python.exe'
Push-Location .\frontend
npm ci
npm run build
Pop-Location
.\Start-Agent.cmd
```

依赖下载和构建需要联网。安装后在界面中分别配置 Agent 对话模型和 WeKnora Embedding 模型，再创建知识库和导入资料。每台电脑默认拥有独立的数据；仓库中的示例内容不会自动导入知识库。

## 知识问答 Agent

完成下方 WeKnora 运行包构建并安装 Node.js 后，双击 `Start-Agent.cmd`，打开 `http://127.0.0.1:8090/`。启动器会同时确保 WeKnora 在 `http://127.0.0.1:8080/` 运行。首次使用会自动创建本机账户，无需登录。点击「管理知识库」自动进入同一账户，配置 Embedding 模型、创建知识库并上传资料；等待索引完成后，回到 Agent 刷新知识库列表。点击「模型设置」单独配置 Agent 使用的 OpenAI 兼容对话模型（Base URL 包含服务商要求的 `/v1` 路径）。选择知识库后即可提问。

前端使用 Vue 3 和 TypeScript，Agent 后端使用 Python，负责会话、工具调用和模型生成；WeKnora 提供文档管理和知识检索。会话保存在项目内 `data/agent-history.sqlite`，按知识库区分；模型每次读取最近四轮成功问答作为上下文，重启后历史仍可查看。当前回答在模型完成后显示。自动账户凭据及 Agent 模型密钥分别保存在用户数据目录的 `agent-account.json`、`agent-model.json`，应与数据库一起备份，并限制数据目录的访问权限。Agent 和 WeKnora 都仅在本机监听；能使用当前 Windows 账户的人员可直接访问该知识库。实际问答依赖模型配置与已完成索引的资料；资料的适用范围、审核状态和引用仍需人工核对。关闭浏览器不会停止本机服务。

知识库检索返回空结果时，Agent 会将问题发送至本机 open-websearch 插件，使用联网搜索摘要生成回答，并显示可打开的网页来源。搜索会向外部搜索引擎发送问题，请勿输入不宜外发的内容。搜索失败或无可用摘要时会明确提示；知识库返回了不相关结果时，当前不会自动判断其相关性或触发联网搜索。联网摘要可能不完整，应核对原文及适用范围。

联网搜索需要 Node.js，以及将 `open-websearch-plugin-1.0.0.zip` 和配套 `open-websearch-toolkit-1.0.0.zip` 解压到本项目 `runtime/`，使其分别位于 `runtime/open-websearch-plugin-1.0.0/` 和 `runtime/open-websearch-toolkit-1.0.0/`。启动 Agent 前，在 PowerShell 中运行 `runtime/open-websearch-plugin-1.0.0/start.ps1 -ToolkitServer (Resolve-Path runtime/open-websearch-toolkit-1.0.0/server)`，并保持该窗口运行。插件默认使用本机 3210 和 8317 端口；此用途不需要配置插件的模型地址。搜索服务不可用不会阻止知识库问答，但空结果时将提示搜索不可用。`runtime/` 不随 Git 提交，迁移或重新打包时需另行安装并核对依赖许可。已在运行的 Agent 需重启才能加载更新。

首次安装或修改前端后，在 `frontend` 目录运行 `npm ci` 和 `npm run build`，再启动 Agent。Node.js 仅用于前端构建，运行 Agent 时使用 Python 3.12。

会话数据库不在 WeKnora 用户数据目录中，需要单独备份。运行以下命令会生成 SQLite 一致性快照，目标文件必须不存在：

```powershell
.\scripts\Backup-AgentHistory.ps1 -BackupFile 'E:\test backup\agent-history.sqlite'
```

使用 Windows x64 原生运行 WeKnora Lite v0.9.1。Wiki、知识库管理和快速问答沿用 WeKnora 界面。

## 文档解析服务

`runtime/docreader/` 存在时，启动 WeKnora 会自动启动本机 DocReader（仅监听 `127.0.0.1:50051`）。内置解析器可解析文本型 PDF、DOCX、XLSX 等文件；扫描件或图片中的文字需要另行配置 OCR 或视觉模型。解析后的索引仍需要知识库配置可用的 Embedding 模型。解析服务日志位于数据目录的 `logs/docreader.*.log`。

重新部署时，在构建好 WeKnora 后，准备 Python 3.12 和上游 v0.9.1 源码，运行：

```powershell
.\scripts\Setup-DocReader.ps1 -SourceDir E:\build\WeKnora-0.9.1 -Python 'D:\python\python.exe'
```

将 Python 路径替换为本机安装路径。安装会创建独立虚拟环境并下载固定版本的依赖；旧式 `.doc` 转换还可能需要 LibreOffice 或 antiword。解析服务不包含完整的 OCR 或网页浏览器组件。

## 启动与模型配置

双击 `Start-WeKnora.cmd`。运行器在本机回环地址启动，确认 `/health` 后打开 `http://127.0.0.1:8080/`。默认产物目录为项目内 `runtime`，默认数据目录为本机用户的 `%LOCALAPPDATA%\UniversityPartyAI`。

在 WeKnora 的模型管理或知识库初始化向导中，分别添加远程对话模型和远程 Embedding 模型。两项分别填写提供商的 Base URL、模型名称及 API Key。Embedding 按提供商配置填写维度，并在 UI 中分别测试，再保存到对应知识库。更换 Embedding 模型后重建索引。

## 构建 Windows 运行包

准备 Go 1.26、Windows x64 GCC MinGW-w64（UCRT、POSIX 线程）及 Node.js 22 或兼容版本。本机构建使用 Go 1.26.9、WinLibs GCC 15.3.0 和 Node.js 24.17.0。DuckDB 的 Windows 静态库需要 GNU C++ ABI。将 Go、MinGW 和 npm 添加到当前进程 PATH，解压上游 v0.9.1 源码后运行下方命令。编译下载依赖需要联网。运行包含原生程序、原生网页、配置和迁移。

```powershell
.\scripts\Build-WeKnora.ps1 -SourceDir E:\build\WeKnora-0.9.1
```

可用 `-Compiler` 和 `-CxxCompiler` 指定 PATH 上的兼容编译器。若已经先运行上游前端的 `npm ci` 和 `npm run build`，可传入 `-ReuseFrontend`。如需进一步再分发 Windows 构建，使用上游 `scripts/copy-licenses.sh` 补齐验证过的对应源码。 [上游 v0.9.1 源码](https://github.com/Tencent/WeKnora/releases/tag/v0.9.1) · [上游构建流程](https://github.com/Tencent/WeKnora/blob/v0.9.1/.github/workflows/release-lite.yml)

## 独立测试与停机备份

```powershell
.\scripts\Start-WeKnora.ps1 -DataDir 'E:\test data\weknora' -Port 18080 -NoBrowser
.\scripts\Stop-WeKnora.ps1 -DataDir 'E:\test data\weknora'
.\scripts\Backup-WeKnora.ps1 -DataDir 'E:\test data\weknora' -BackupDir 'E:\test backup\s1'
.\scripts\Restore-WeKnora.ps1 -BackupDir 'E:\test backup\s1' -DataDir 'E:\test restore\s1'
.\scripts\Start-WeKnora.ps1 -DataDir 'E:\test restore\s1' -Port 18081 -NoBrowser
```

应用在数据目录保存 SQLite、上传文件和本机配置。人工归档原文和台账可放在同目录的 `sources`、`ledger` 子目录。启动器记录实际监听端口并确认只绑定回环。启动失败时可查看数据目录的 `logs`。应在待处理文档完成后停止应用，停止脚本核对进程身份并等待退出。备份包含 SQLite 及存在的 WAL 文件，且校验所复制文件。运行配置含本机密钥，备份应保存到仅维护人员能访问的位置。恢复要求新目录，以保留现有数据。运行验证代码存放于工作区的 `test/university-party-ai/`。
