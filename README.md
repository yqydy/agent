# 高校党建知识库与问答系统

这是一个面向 Windows 单机使用的全自研高校党建知识库与问答项目（已彻底移除 WeKnora 依赖，1:1 复刻核心知识库与 RAG 问答链路）。前端采用 Vue 3 + TypeScript，后端采用 Python 3.12 + FastAPI，存储采用 SQLite（WAL + FTS5 中文全文检索 + NumPy 向量检索），内置双模 OCR（离线 RapidOCR + 可选 VLM）并保留 `open-websearch` 联网搜索兜底。

## 首次初始化与运行

需本机安装 Python 3.12 和 Node.js 22+：

1. 运行 `project/university-party-ai/scripts/Setup-Env.ps1` 初始化后端虚拟环境并构建前端；
2. 双击 `project/university-party-ai/Start-App.cmd` 启动，在浏览器打开 `http://127.0.0.1:8090/`；
3. 在界面左下角「模型设置」中配置对话模型（LLM）、向量模型（Embedding）及可选的 Rerank / VLM 模型。

详细说明见 [项目运行说明](project/university-party-ai/README.md)。
