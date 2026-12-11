# 高校党建知识库与问答系统（自研单机版）

## 系统架构与核心功能

本系统已完全移除 WeKnora 及其配套服务，采用单进程 **Python 3.12 (FastAPI) + Vue 3 (TypeScript) + SQLite** 架构，集中运行在 `http://127.0.0.1:8090/`，保留两大核心模块：

1. **新对话（知识问答）**：
   - 支持单选/多选知识库与检索参数调节（Top-K、向量/关键词阈值、Rerank、MMR、回答模板）。
   - 执行 **问题改写与意图分类 → 混合召回（向量 + FTS5 BM25）→ RRF 融合 → Rerank 精排 → SSE 流式输出** 链路，支持 `<think>` 思考过程折叠与点击引用溯源原文。
   - 支持提问时临时上传图片/文档附件。
   - 当知识库未检索到依据时，自动调用本机 `open-websearch`（`127.0.0.1:8317`）进行联网搜索兜底并标注网页来源。
2. **知识库（上传 / 解析 / 分块 / FAQ / 检索测试）**：
   - **文档型知识库**：支持拖拽批量上传 `PDF`（自动识别扫描页并触发 OCR）、`DOCX`、`XLSX`、`CSV`、`PPTX`、`TXT`、`Markdown`、`HTML`、`PNG/JPG/WEBP`；支持网页 URL 抓取与手工录入；支持标签分类、启用开关、分段查看/人工校对修订（保留历史版本并即时同步索引）以及可选的 LLM 问题生成增强。
   - **问答型知识库（FAQ）**：支持标准问、多条相似问、标准答管理，以及 CSV/XLSX/JSON 批量导入导出。
   - **双模 OCR**：内置离线 `RapidOCR`（免密钥开箱即用），也可切换为自定义视觉大模型（VLM API）。
   - **检索测试台**：不消耗对话模型额度，独立验证混合/向量/关键词检索效果及各项分数拆解。

## 快速使用

### 首次初始化
```powershell
.\scripts\Setup-Env.ps1
```

### 启动与停止
```powershell
# 一键启动（含自动检测拉起 open-websearch，并打开 http://127.0.0.1:8090/）
.\Start-App.cmd

# 或无浏览器静默启动
.\scripts\Start-App.ps1 -NoBrowser

# 安全停止服务
.\scripts\Stop-App.ps1
```

### 数据目录与备份
- 所有知识库元数据、分段、向量、模型配置及会话记录统一保存在 `%LOCALAPPDATA%\UniversityPartyAI\party-ai.sqlite`（可通过环境变量 `PARTY_AI_DATA_DIR` / `PARTY_AI_DB_PATH` 覆盖）。
- 上传原件保存在 `%LOCALAPPDATA%\UniversityPartyAI\uploads\`。
- 一致性快照备份：
```powershell
.\scripts\Backup-Data.ps1 -BackupDir 'E:\backup\party-ai-snapshot'
```

## 测试

```powershell
.\runtime\venv\Scripts\pytest.exe ..\..\test\university-party-ai\backend\test_self_hosted_kb.py -v
```
