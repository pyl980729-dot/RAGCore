# RAGCore 知识库

基于知识图谱的检索增强生成（RAG）服务，内置文档解析、实体关系抽取、混合检索、多跳问答规划与引用校验，提供 REST API 与 Web 界面。

本仓库是面向求职作品集的二次开发版本，重点在检索质量与可评测性，而不是通用框架的完整复刻。

## 功能

- **知识图谱构建**：文档切分 → LLM 实体/关系抽取 → 图存储 + 向量索引。
- **多种检索模式**：`local` / `global` / `hybrid` / `mix` / `naive` / `bypass`。
- **多跳问答（本仓库增强）**：对话历史感知改写、子查询分解、多路证据融合、引用一致性校验。
- **文档管理**：上传、扫描、状态跟踪、失败重处理、删除。
- **图谱浏览**：按实体类型着色、力导向布局、搜索与子图查询。
- **可评测**：内置 RAGAS 评测脚本与确定性的图谱证据覆盖率 A/B 脚本。

## 多跳问答

默认关闭，通过 `.env` 的 `MULTIHOP_ENABLED=true` 或请求字段 `enable_multihop` 开启。

```
问题 + 对话历史
   └─ 规划 LLM：standalone_query + 1..3 条 sub_queries（含检索关键词）
        └─ 每条子查询独立检索（实体 / 关系 / 向量 chunk）
             └─ 去重合并 → 统一 token 预算 → rerank → 引用编号
                  └─ 单次答案生成 → [n] 脚标 ↔ 参考文献校验
```

设计细节、配置项与实测结论见 [docs/MultiHopQA.md](docs/MultiHopQA.md)。

## 快速开始

```bash
# 1. 安装依赖
uv sync

# 2. 配置模型（参考 env.example）
cp env.example .env
# 填写 LLM / Embedding 的 binding、host、api key 与模型名

# 3. 启动服务
ragcore-server
```

打开 `http://127.0.0.1:9621/webui/` 使用管理界面，`/docs` 查看 OpenAPI 文档。

### WebUI 构建

```bash
cd webui
bun install
bun run build     # 输出到 ragcore/api/webui
```

## 配置要点

| 变量 | 说明 |
|---|---|
| `LLM_BINDING` / `LLM_MODEL` | 回答、抽取与规划使用的模型 |
| `EMBEDDING_BINDING` / `EMBEDDING_MODEL` / `EMBEDDING_DIM` | 向量化配置 |
| `RAGCORE_KV_STORAGE` / `RAGCORE_VECTOR_STORAGE` / `RAGCORE_GRAPH_STORAGE` | 存储后端选择 |
| `TOP_K` / `CHUNK_TOP_K` / `MAX_TOTAL_TOKENS` | 检索与上下文预算 |
| `RERANK_BINDING` | 可选重排服务 |
| `MULTIHOP_ENABLED` / `MULTIHOP_MAX_SUBQUERIES` | 多跳问答开关与子查询上限 |
| `MULTIHOP_CITATION_CHECK` | 引用校验开关 |

## 目录

```
ragcore/                核心服务（检索、图谱、存储、API）
ragcore/multihop/       多跳规划与引用校验（本仓库新增）
ragcore-cli/            REST 客户端与命令行
webui/                  Web 前端源码
scripts/                评测与运维脚本
docs/                   技术文档
tests/                  测试
```

## 评测

```bash
# 图谱证据覆盖率 A/B（同一服务进程内切换 enable_multihop）
python scripts/eval_multihop_coverage.py --top-k 8 --chunk-top-k 6

# 答案质量对比（需要 evaluation 依赖与评测模型 key）
python ragcore/evaluation/eval_rag_quality.py \
  -d scripts/multihop_ragas_dataset.json --compare-multihop
```

## 测试

```bash
pytest tests/multihop tests/operate -q
```

## 许可

本仓库基于 MIT 许可发布。`LICENSE` 中的原始版权声明按许可要求保留。
