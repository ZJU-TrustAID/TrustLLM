# 教学证据库（FActScore 示例）

`teaching_evidence.jsonl` 是工作台 FActScore 的内置示例证据库，默认路径为
`examples/data/teaching_evidence.jsonl`（留空即使用它）。

- **前 24 条**：针对工作台实时预设问题与预设场景整理的双语事实卡（蓝鲸食性、
  海葵分类、阿根廷世界杯、造纸术、爱尔兰电话区号等）。
- **其余 60 条**：从公开 FActScore 检索样例
  [`awinml/factscore_unlabelled_alpaca_13b_retrieval`](https://huggingface.co/datasets/awinml/factscore_unlabelled_alpaca_13b_retrieval)
  的 `ctxs` 中截取的维基百科段落，用来演示“通用语料 + 教学事实”共存的格式；
  它们与上面的教学问题无关，检索时通常不会排到前面。

格式为 JSONL，每行：

```json
{"title": "蓝鲸食性", "text": "蓝鲸以磷虾等小型甲壳类动物为主食……", "source": "teaching_facts", "metadata": {"language": "zh"}}
```

字段说明：

- `title`：证据标题（会展示在 claim-table 中）；
- `text`：证据正文（`snippet` / `content` / `body` 也可被读取）；
- `source`：来源标识；
- 也支持 JSON 数组、`{"documents": [...]}` 包装和 CSV（表头 `title,text`）。

注意：`LocalCorpusRetriever` 是词面检索（英文分词 + 中文 bigram），适合教学演示，
不等同于生产级检索；换成自己的语料时请保证标题/正文与待核查问题有词面重叠。

另外，mDeBERTa 这类 NLI 模型对数字差异并不总是敏感（例如“2 次”与“3 次”可能被判成蕴含）。
示例里的阿根廷事实特意写成“共三次，不是两次”来让数字矛盾更明确；生产语料若涉及数字，
建议在检索/NLI 之外再加一层数值一致性校验。
