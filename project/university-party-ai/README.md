# 高校智慧党建 AI 系统 Windows 运行

使用 Windows x64 原生运行 WeKnora Lite v0.9.1。Wiki、知识库管理和快速问答沿用 WeKnora 界面。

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
