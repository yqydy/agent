# 自研知识库与 WeKnora Lite 的同机对比

2026-12-12 · `feat/self-hosted-kb` · `42fdd71` · Windows 单机 · 对照版本 WeKnora Lite v0.9.1

**适合继续做单机试点，尚未达到可等价替换的水平。** 两套系统在这个小样本中都能找出包含答案的多数段落。自研版还容易把相近届别排在前面，混合检索慢，且重建、切换模型、范围过滤和关闭联网的行为不可靠。首要任务是防止已审资料被覆盖、误引和未经允许外发，再做检索性能优化。

## 同机实测

| 检索模式 | 系统 | 正确来源排第 1 | 前 5 有正确来源 | 前 5 有关键证据 | P50 | P95 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 关键词 | WeKnora Lite | 8/12 | 12/12 | 10/12 | 25.54 ms | 55.83 ms |
| 关键词 | 自研版 | 7/12 | 12/12 | 10/12 | 34.24 ms | 64.70 ms |
| 混合 | WeKnora Lite | 9/12 | 12/12 | 10/12 | 38.82 ms | 57.73 ms |
| 混合 | 自研版 | 6/12 | 12/12 | 10/12 | 1638.52 ms | 2543.46 ms |

混合检索首条来源选错的 6 题中，自研版有 5 题把同校另一届的通知排在第一位。例如 Q20 问西北大学 2026 届的截止日期，自研版首条是 2025 届通知。两套系统的 Q25 和 Q29 都找到了陕西师范大学 2026 届通知，但前五条中没有同一段完整包含预设证据。两边都需要单独验收年度与适用范围。

**测试口径。** 使用仓库中 [6 份 Markdown](../../../project/university-party-ai/content/ingest) 和 [Q19–Q29、Q34](../../../test/university-party-ai/e2e/questions.json)，手工录入接口一次导入同一个混合库，含西北大学与陕西师范大学 2025、2026 届通知，以及两份党内法规。此处刻意将本来分库的题目混放以测试干扰，不等同于原验收集的分库测试。每套系统单独启动，均使用同一台电脑的 CPU 和同一个本地 512 维 BGE-small-zh-v1.5 量化 ONNX 服务，CLS 池化、L2 归一化、最长 512 token。分块目标 512 字、重叠 50 字，各自用自身切分实现。WeKnora 产出 63 段，自研版 61 段，分别用时 12.99 秒和 17.13 秒。计时从提交第一份文档到全部显示完成，含首次初始化与轮询，只测了一批。

通过各自检索测试接口请求前 5 条，向量阈值 0.2、关键词阈值 0.3。关闭精排、MMR、Wiki、图谱与邻段补充，不经过生成模型或联网搜索。每个模式先预热 12 题，再串行测 5 轮共 60 次 HTTP 请求。P50 为中位耗时，P95 表示 95% 请求不超过该值。每个系统混合模式含预热共向量化 72 条查询，纯关键词为 0。正确来源按原题标注文档 ID 判断，关键证据要求同一个正确来源的单段同时含预设关键词或日期，可能低估跨段可回答的题。五轮用于测延迟，不等于 60 道独立题。四组测试的命中数各自在五轮中保持一致。

本轮评估的是本机检索接口。未评估真实对话答案正确率、默认精排效果、多用户并发或生产规模下的两系统差距。首轮 BGE 对照期间同时做过其他诊断，表中使用独立顺序复测数据。机器负载和本地客户端开销会影响绝对耗时，不宜将相对倍数外推到其他电脑。

## 会影响使用的配置问题

以下用独立 SQLite 和测试 API 复现。用定长模拟向量验证分库逻辑，联网调用由模拟函数计数，不发送历史或测试内容到公网。检查时本机新版默认库有 0 个知识库、0 个模型，旧版数据库有 1 个知识库、2 个模型。旧配置不会因切换分支自动变成新版配置。

| 优先级 | 已复现的行为 | 修复后如何验收 |
| --- | --- | --- |
| P0 | 手工录入文档，改写一段并禁用后，执行全库重建。正文恢复成原文，修订数从 1 变成 0，分段重新启用。原因是普通文档重建走重新解析，删除旧分段并级联删除修订。 | 把“按现有分段重建索引”与“从原件重新解析”拆开。前者应保留分段 ID、正文、状态、修订和引用，后者先展示影响并保留可恢复快照。 |
| P0 | 关闭联网后，若意图模型返回 `web_search`，搜索函数仍被调用 1 次。历史轮数设为 0 时，改写请求仍带上历史内容，Python 的 `[-0:]` 会取全部记录。 | 在工具执行前检查总开关。分别覆盖主动联网、空召回、无选库和追问。历史轮数为 0 时，改写和生成均不得包含历史。 |
| P0 | 16 维、32 维两个库单查各命中 1 条，合查只返回 1 条。把已有文档的库切到另一维度后，同时得到 `ready=true` 与 `dimension_mismatch=true`，纯向量命中降到 0。 | 按服务地址、模型标识和维度分组检索。存量库换模型时拒绝直接切换，或先构建新索引，校验后切换。不同模型同维度也必须隔离。 |
| P1 | 关闭向量和关键词索引、仅保留 Wiki 后，未重建时仍能从旧文档分别命中 1 条。指定不存在的文档目录仍召回了独立 Wiki 页。 | 索引开关在查询时也要生效。明确目录、标签、文档范围是否允许 Wiki 和图谱参与，默认不跨范围。 |
| P1 | 文档同时打 A、B 标签，用 A 能检索，用 B 不能。FAQ 带标签时全库命中，按该标签返回 0 条。再放入 4 条高排名干扰项，限定目标文档后 Top-1 为 0 条、Top-5 才有 1 条。 | 统一文档多标签与 FAQ 的标签关系。将范围和启用条件放在 FTS 的 LIMIT 前。目标是有效候选不会因库外或范围外结果被截断。 |

对应代码在 [入库与重建](../../../project/university-party-ai/backend/app/services/ingest_worker.py)、[分段与修订表](../../../project/university-party-ai/backend/app/db.py)、[检索器](../../../project/university-party-ai/backend/app/services/retriever.py)、[知识库就绪判断](../../../project/university-party-ai/backend/app/routers/kbs.py)、[问答流程](../../../project/university-party-ai/backend/app/pipeline/chat_pipeline.py) 和 [文档与 FAQ](../../../project/university-party-ai/backend/app/routers/documents.py)。当前已有 9 项后端测试全部通过，但测试夹具替换了嵌入服务和异步队列，没有覆盖上述边界。

## 功能与默认值对照

依据是本机 WeKnora Lite v0.9.1 运行包配置及同版本源码。表中提到的可选能力需配置对应模型或服务，不能据此认定每项在原单机包中都已启用。

| 能力 | 当前分支 | WeKnora v0.9.1 对照及差距 |
| --- | --- | --- |
| 入库与 OCR | 文件、网页、手录、常用 Office 格式、PDF、离线 RapidOCR 和 VLM。旧格式 .doc、.xls 被列入上传扩展名，解析器明确拒绝。 | 支持按文件类型选择解析引擎。当前更易离线部署，缺少按格式路由。扫描件质量未做同样本对比。 |
| 切分 | 默认 512 字、重叠 50 字，递归分隔，识别中文标题。重叠是尽量添加，编辑器重开时将 0 用 `|| 50` 回填成 50。 | 两侧基础默认值相同。WeKnora 还支持父子分块、按标题或启发式切分、语言提示、Token 上限。当前生成问题引用父段不等于长文父子分块。 |
| 查询与精排 | 双路召回、RRF、可选 Rerank、MMR。会话默认候选 20、精排关、精排后 10、历史 5 轮。向量、关键词、精排阈值分别为 0.2、0.3、0.3。 | 原包 YAML 候选 30、精排开、精排后 30、历史 5 轮，三个阈值相同，但打分公式不同。原包支持低召回扩展检索。只同步数字无法保证同样结果，精排还需可用模型。 |
| 上下文与兜底 | 问答要求检索器扩展相邻段，但映射引用时丢失 `neighbor_context`。仅空结果才触发知识库兜底，低相关命中也会阻止兜底。默认联网开，无资料固定回复。 | 原包默认模型兜底，提供问题扩展与上下文合并。建议先识别学校、届别、版本，再决定重检、澄清或按开关联网页。补回邻段前须过滤禁用段。 |
| FAQ | 支持标准问、相似问和标准答。索引只含问题和相似问，CSV、XLSX、JSON 可导入，后端仅导出 JSON。 | 对照版可选问答一起索引或仅问题索引，可合并或拆分相似问。现有 README 对导出格式描述过宽。 |
| Wiki、图谱与图片 | 已有手动编译、修订、链接、实体关系、一跳召回、图片提取与 OCR。可保存 `wiki_config.auto_compile`，但入库流程未消费它。图谱查询只看请求开关，未按库开关排除既有图谱。 | 对照版可配置 Wiki 自动生成和图片向量等能力。图库浏览与以图搜图需要分开验收。原 Lite 包的 Neo4j 和图谱检索默认关闭。 |
| 配置与运维 | 知识库对话模型用于入库增强，最终问答走全局默认模型。就绪状态主要看模型记录存在，RapidOCR 就绪直接返回 true。两个入库工作线程，重启把未完成任务置失败。 | 对照版限制非空库换向量模型，按模型身份分组，有知识库读写角色与任务管理。新版面向本机单用户。备份脚本复制数据库和 uploads，未包含 images，迁移时还应验证绝对路径。 |

源码对照可查 [WeKnora 库配置](https://github.com/Tencent/WeKnora/blob/v0.9.1/internal/types/knowledgebase.go)、[模型切换限制](https://github.com/Tencent/WeKnora/blob/v0.9.1/internal/application/service/knowledgebase.go)、[多库模型分组](https://github.com/Tencent/WeKnora/blob/v0.9.1/internal/application/service/knowledgebase_search.go)、[SQLite 检索](https://github.com/Tencent/WeKnora/blob/v0.9.1/internal/application/repository/retriever/sqlite/repository.go)、[查询扩展](https://github.com/Tencent/WeKnora/blob/v0.9.1/internal/application/service/chat_pipeline/query_expansion.go) 和 [默认参数](https://github.com/Tencent/WeKnora/blob/v0.9.1/config/config.yaml)。分支侧对照 [默认配置](../../../project/university-party-ai/backend/app/config.py)、[编辑器](../../../project/university-party-ai/frontend/src/components/KbEditorModal.vue)、[解析器](../../../project/university-party-ai/backend/app/parsers/document_parser.py)、[Wiki](../../../project/university-party-ai/backend/app/services/wiki_service.py) 和 [备份脚本](../../../project/university-party-ai/scripts/Backup-Data.ps1)。

## 性能判断与实施顺序

**先修配置和数据一致性，再优化速度。** 当前最危险的组合是切换模型后向量召回变空，界面引导重建，而重建会覆盖人工校订。优先保证用户随时能恢复上一版索引。没有可靠的学校和届别范围时，应先追问或要求用户选库。相似度高不能证明某一年的通知适用于另一年。

1. **第一批，上线前必须通过。** 将上表 P0 和范围过滤问题变成回归测试。保留旧索引直到新索引构建成功。禁用内容、越范围引用、关闭联网仍外发、意外覆盖修订均须为 0。先修代码再允许存量资料迁移。
2. **第二批，定位并缩小延迟差距。** [模型客户端](../../../project/university-party-ai/backend/app/services/model_client.py) 每次嵌入请求都会创建并关闭一个 HTTP 客户端。单独创建 2 次默认异步客户端，本机耗时约 939、899 毫秒，尚未发送请求。应按服务生命周期复用连接池，独立计时客户端初始化、模型响应、SQL、融合与精排。该微测说明有显著固定开销，不能据此承诺具体提速倍数。
3. **第三批，改造候选检索。** 即使关键词模式也会先取出范围内全部分段正文、分词和向量。向量模式还要重新拼矩阵并全排序，且在异步请求中同步执行。原 Lite 用 SQLite FTS5 连接索引表并先过滤再截断，向量用按维度建立的 sqlite-vec `vec0`。建议先将关键词召回改成只加载命中 ID，向量用带模型版本的常驻矩阵加局部 Top-K 或评估 sqlite-vec。10 万段 × 1,024 维 × 4 字节，单份向量约 391 MiB，尚未计入 SQL 结果、正文和矩阵副本。
4. **第四批，完善功能。** 优先补文档级学校、届别、时效和审核状态过滤，父子分块、低召回扩展、精排模型不可用提示、正确的邻段拼接和 FAQ 索引模式。再按业务需求补 Wiki 增量编译、图片向量、队列重试、备份还原、多用户授权。

规模探针仅测自研版。用 480 字左右的合成正文、512 维向量、约 1% 的关键词匹配率，排除外部模型和 HTTP，预热后取 10 次中位数。100、1,000、10,000 段时关键词分别为 28、116、833 毫秒，向量为 52、126、844 毫秒。该轮与第一轮双系统测试部分重叠且本机内存紧张，只用于定位增长趋势，不能作为两套系统的规模对比或容量承诺。

**建议的对齐验收线，尚未达成或批准。** 用 1 千、1 万、10 万真实分段，分别跑 1、5、10 并发。冻结模型、分块和题集，分别对比纯检索与完整问答。至少增加跨校同名文件、历史版本、无依据、模糊时间、FAQ 相似问和扫描件。按类别看正确来源首位率、证据 Hit@5、无依据拒答率、首字延迟和总延迟，并记录冷启动、入库吞吐、峰值内存和失败率。建议每档至少 3 次独立运行，每轮至少 200 次请求，检索 P95 不高于同机基线 1.2 倍，证据命中及首位来源不低于基线，误引限制另做硬性检查。

## 如何复测

使用 [compare_kb.py](../../../test/university-party-ai/e2e/compare_kb.py)，从仓库根目录执行。脚本为两个服务分别分配回环端口、临时空库和测试账号，退出时停止测试进程。使用项目虚拟环境及 WeKnora Windows Lite 运行包，后者需要同级的 `config/.env.lite.example`。模型目录放置 [Xenova/bge-small-zh-v1.5 固定版本](https://huggingface.co/Xenova/bge-small-zh-v1.5/tree/75c43b069aac4d136ba6bc1122f995fedcfd2781) 的 `tokenizer.json` 和 `onnx/model_quantized.onnx`，将两个文件直接放在同一级。本机 `tokenizers==0.21.4` 仅放在测试目录的 deps 下。省略 `--bge` 使用字符哈希模拟向量，仅用于检查流程。

```powershell
$env:PYTHONPATH = (Resolve-Path .\artifacts\university-party-ai\bge-compare\deps).Path
.\project\university-party-ai\runtime\venv\Scripts\python.exe -X utf8 .\test\university-party-ai\e2e\compare_kb.py --runtime .\artifacts\university-party-ai-portable\runtime --bge .\artifacts\university-party-ai\bge-compare --output .\artifacts\university-party-ai\compare-bge-solo.json
```

本机原始结果在 `artifacts/university-party-ai/compare-bge-solo.json`，含逐题排名和各请求耗时。配置与规模探针分别是同目录的 `probe-kb-config.py` 和 `probe-kb-scale.py`，均可用项目虚拟环境从仓库根目录运行。运行包、模型、探针和原始 JSON 属于本机产物，不随 Git 分发。
