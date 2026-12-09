# 高校党建知识问答 Agent

这是一个面向 Windows 单机使用的知识问答项目。前端使用 Vue 3 和 TypeScript，Agent 后端使用 Python 和 SQLite，WeKnora Lite 负责资料管理、解析和检索。

**克隆仓库后还不能直接启动。** 仓库不包含 WeKnora Windows 运行包、文档解析服务的 Python 环境、前端构建产物、知识库数据或模型密钥。首次使用需准备工具链、构建 WeKnora 和前端，并安装解析服务；然后自行配置对话和 Embedding 模型、创建知识库并上传资料。具体操作见[项目运行说明](project/university-party-ai/README.md)。

真实凭据应只在本机界面填写，不要提交到 Git。会话历史位于项目内 `project/university-party-ai/data/`，知识库和本机配置位于 `%LOCALAPPDATA%\UniversityPartyAI`；两者不会随仓库克隆。
