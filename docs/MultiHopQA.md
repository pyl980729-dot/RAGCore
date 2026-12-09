# 多跳问答增强（Multi-hop QA）

> 二次开发模块：在 RAGCore 原版检索链路上增加"历史感知改写 → 子查询分解 → 多路检索融合 → 单次生成 → 引用校验"，默认关闭，原版 WebUI 无需改动。

## 1. 为什么做这个

原版 RAGCore（v1.5.9）的查询链路已经具备关键词抽取、KG/向量混合检索、rerank、token 预算和文件级引用，但有两个明确缺口：

1. **没有查询改写/分解**。整条链路只有 `keywords_extraction` 一次 LLM 预处理，复合问题（"住宿、交通、餐补一共能报多少"）只能靠一组关键词一次性检索。
2. **`conversation_history` 不参与检索**。历史只传给最终回答 LLM（`operate.py` 的 `history_messages`），检索仍用当前这句"那成都呢？"，因此多轮追问的召回质量差。

## 2. 处理流程

```
用户问题 + 历史
      │
      ▼
[规划器] 一次 LLM 调用
  ├─ standalone_query：消解代词/省略，改写为自包含问题
  ├─ needs_decomposition：是否需要分解
  └─ sub_queries[]：1–3 条子查询，各自带 hl/ll 关键词
      │
      ▼
[Stage 1] 对每条子查询执行原版 `_perform_kg_search`
          （实体 / 关系 / 向量 chunk 三路检索）
      │
      ▼
[合并] 实体按名称、关系按无向端点对、chunk 按 chunk_id 去重
        chunk_tracking 频次累加；改写后问题重新 embed 供向量选 chunk
      │
      ▼
[Stage 2–4] 原版 `_apply_token_truncation` → `_merge_all_chunks`
            → `_build_context_str`（共享 token 预算、引用编号、rerank）
      │
      ▼
[生成] 原版回答 LLM，一次调用，附对话历史
      │
      ▼
[引用校验] `verify_citations` 检查 [n] 标记 ↔ 参考文献列表
```

关键设计：**第 2–4 段完全复用原实现**，多跳只改变第 1 段的"检索多少条子查询、如何合并"，因此 token 预算、rerank、引用编号、缓存键的既有语义都不被改写。

## 3. 开关与配置

| 配置 | 默认 | 说明 |
|---|---|---|
| `MULTIHOP_ENABLED` | `false` | 服务端默认开关；关闭时行为与上游完全一致 |
| `MULTIHOP_MAX_SUBQUERIES` | `3` | 每条问题的子查询上限（1–5） |
| `MULTIHOP_CITATION_CHECK` | `true` | 是否校验回答脚标 |
| `MULTIHOP_CITATION_STRIP_DANGLING` | `true` | 是否删除指向不存在参考文献的脚标 |
| 请求字段 `enable_multihop` | `null` | 单次请求覆盖服务端默认值，用于 A/B |

触发策略：显式 `enable_multihop=true` 必定规划；否则仅在有对话历史、命中复合问句标记（"并且/分别/一共/比较/还影响…"）或问题较长时才调用规划 LLM，避免简单查询多付一次调用。

## 4. 代码位置

| 文件 | 作用 |
|---|---|
| `ragcore/multihop/planner.py` | 规划器：门控、提示词填充、宽容 JSON 解析、校验与降级、计划缓存 |
| `ragcore/multihop/citations.py` | 引用校验：`[n]` / `[^n]` 标记映射、悬空标记、未引用文献 |
| `ragcore/prompt.py` | 新增 `PROMPTS["multihop_plan"]` |
| `ragcore/operate.py` | `_finalize_query_context`（抽出的 2–4 段）、`_build_multihop_context`、`kg_query` 接入、缓存键、引用校验 |
| `ragcore/base.py` | `QueryParam.enable_multihop`（末尾追加，保持位置参数兼容） |
| `ragcore/api/routers/query_routes.py` | `QueryRequest.enable_multihop`、`QueryResponse.citation_check` |
| `ragcore/ragcore.py` | `aquery_data` 透传；`multihop_plan` 纳入查询缓存清理类型 |
| `tests/multihop/` | 规划器、引用校验、融合与管线复用单元测试 |
| `scripts/eval_multihop_coverage.py` | 图谱证据覆盖率 A/B |
| `scripts/eval_multihop_ragas_dataset.json` | 8 条多跳问题的 RAGAS 数据集（含标准答案） |

## 5. 验证与评测

### 5.1 单元测试

```bash
pytest tests/multihop tests/operate -q
```

覆盖：门控与触发、代码块/JSON 修复、非法子查询回退、LLM 异常降级、子查询上限、实体/关系/chunk 去重、`chunk_tracking` 频次合并、改写问题驱动向量选 chunk、`_build_query_context` 委托给共享 finalizer。

### 5.2 端到端 A/B

```bash
# 同一进程内对比：请求体 enable_multihop=false / true
python scripts/eval_multihop_coverage.py --top-k 8 --chunk-top-k 6

# 答案质量对比（需 evaluation 依赖与评测 LLM key）
python ragcore/evaluation/eval_rag_quality.py \
  -d scripts/multihop_ragas_dataset.json --compare-multihop
```

### 5.3 当前语料的实测结论（2026-12-09）

- 语料：《星海科技差旅与报销管理制度（2026 修订版）》，1 个 chunk / 42 实体 / 55 关系。
- 8 条复合问题：两种模式下**图谱证据覆盖率均为 1.000**——单文档 + `top_k=8` 时 42 个实体几乎全被召回，该指标在此语料上已饱和，不能区分两种模式。
- 可观察到的差异在"证据广度"而非"是否覆盖"：多跳模式在 q1/q2/q5/q7 返回的实体数高于基线（如 q1 17 vs 14，q5 15 vs 11），因为每条子查询独立检索不同条款。
- 回答质量差异需要 RAGAS（faithfulness / answer relevance / context recall）才能量化；本机未安装 evaluation 依赖，脚本已就绪。
- 引用校验实测：回答中的 `[1]` 正确映射到 `星海科技差旅报销制度-2026.md`，无悬空标记；`/query` 返回 `citation_check`。

> 结论要诚实：在单文档小图谱上，多跳的收益主要体现在**复杂问题的证据组织与回答结构**，覆盖率指标已饱和。要做出有区分度的对比，需要扩充 2–3 份跨领域制度文档（报销、采购、信息安全），让"跨文档多跳"成为真实场景。

## 6. 已知限制

- 规划器使用 `keyword` LLM 角色；小模型 JSON 不稳定时依赖修复与回退，最坏情况退化为原版单查询。
- 流式回答不做引用校验（缓冲会破坏流式），`citation_check` 仅出现在 `/query` 与 SDK 返回值。
- 每条子查询保留完整 `top_k`，开启后检索次数最多 ×3；默认关闭，按需开启。
- `reference_id` 仍是按文件、按响应生成的，不能作为跨请求稳定 ID；稳定追踪请用 `chunk_id` / `source_id`。
