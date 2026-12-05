# DataMark 数据集格式

页面「待保护数据」支持选择预置数据集或导入自己的数据。「凤尾鱼观测集」和「近海凤尾鱼资源调查集」均为合成观测文本。程序接口另支持按种子生成数据，只使用本地模板，不下载数据、不调用模型。

## 一个 UTF-8 JSONL 文件

一行一个 JSON 对象。不要使用 JSON 数组、CSV 表头或 Markdown 代码围栏。

```json
{"doc_id":"protected-0001","text":"这是一篇需要保护的完整领域文本。"}
{"doc_id":"protected-0002","text":"这是另一篇需要保护的领域文本。"}
```

| 字段 | 约束 |
| --- | --- |
| `doc_id` | 非空字符串，最多 200 字；在文件中必须唯一 |
| `text` | 非空字符串，最多 50,000 字；换行请写成 JSON 中的 `\n` |

额外字段会被忽略，仅 `doc_id` 和 `text` 进入实验。允许 UTF-8 BOM 和空白行。非法 JSON、重复 ID、类型错误都会报告文件类别和行号。

- **受保护文件**：要嵌入水印的领域文本，至少 2 条，建议不少于 32 条。
- 每文件上限为 10 MiB、10,000 条。少量样本适合验证流程，不能据此解释统计显著性或模型效果。

页面提供受保护文本的 JSONL 模板下载，替换示例内容后再导入。`GET api/datasets/schema` 返回机器可读字段约束和完整限制。

## 合成数据与复现

生成接口默认生成 96 条凤尾鱼观测文本，可指定名称、条数和种子。受保护文本支持 2–1,000 条，种子支持 0–2,147,483,647。同一种子和条数会生成相同文件内容，所有观测值均为合成。

每次导入或通过接口生成都会创建独立数据集。页面自动选中新导入的数据集，可下载原始文件。真实实验会在任务目录中保存 `dataset/protected.jsonl` 和 `dataset/dataset.json`，后者记录来源、条数及 SHA-256，用于复现。

## HTTP 接口

接口地址相对于章节入口，因此独立服务与 Hub 代理均可使用。

| 请求 | 用途 |
| --- | --- |
| `GET api/datasets` | 数据集列表，默认 ID 为 `builtin` |
| `GET api/datasets/schema` | 格式规约 |
| `GET api/datasets/template?kind=protected` | 受保护文件模板 |
| `POST api/datasets/import` | JSON 对象包含 `name`、`protected_jsonl` |
| `POST api/datasets/generate` | JSON 对象包含 `name`、`seed`、`protected_count` |
| `GET api/datasets/<id>/download?kind=protected` | 下载选中语料 |
| `POST api/run` | 原参数基础上增加 `dataset_id`，省略时使用内置语料 |
