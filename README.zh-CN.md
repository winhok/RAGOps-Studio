<div align="center">
  <h1>RAGOps Studio</h1>
  <p><strong>可审计检索、可核验引用的治理型 Agentic RAG。</strong></p>
  <p><a href="README.md">English</a> · 简体中文</p>
  <p>
    <a href="https://github.com/winhok/RAGOps-Studio/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/winhok/RAGOps-Studio/actions/workflows/ci.yml/badge.svg"></a>
    <a href="LICENSE"><img alt="MIT 许可证" src="https://img.shields.io/badge/license-MIT-blue"></a>
    <a href="https://winhok.xyz/projects/ragops"><img alt="在线演示" src="https://img.shields.io/badge/demo-Live-147d64"></a>
  </p>
</div>

RAGOps Studio 是由 FastAPI 和 React 构建的知识检索应用。它根据问题选择直接回复、澄清或检索，在有限预算内补齐证据；答案引用绑定到当前可访问的文档版本，证据不足时明确拒答。

![知识工作台](assets/screenshots/01-workspace.png)

- **检索**：Dense + BM25、RRF 融合、可选模型重排、一次受控查询改写。
- **治理**：管理员发布、租户及部门隔离、Word 标题与表格保留、不可变文档修订。
- **可观测性**：检索轮次、授权范围、候选分数、阶段耗时、引用回链及合成数据回归指标。
- **适配器**：本地规则与向量、LangGraph、OpenAI 兼容接口、智谱、DeepSeek、Qdrant 和 Milvus。选择的集成不可用时明确报错，不静默回退。

## 本地运行

使用 Python 3.11+ 和 Node 20.19+（CI 使用 Python 3.13 和 Node 22）：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements-dev.txt
npm install --prefix frontend
npm run build --prefix frontend
python scripts/bootstrap.py --with-sample-data
python scripts/serve.py --with-sample-data
```

打开 `http://127.0.0.1:8000`，仅在本地用 `.secrets/access-credentials.txt` 中生成的凭证登录。不要提交、分享或录制凭证。前端开发使用 `npm run dev --prefix frontend`，由 Vite 转发 API。演示使用合成语料，不代表生产业务准确率；见[演示步骤](docs/walkthrough.md)。

## 领域配置

未设置 `RAGOPS_DOMAIN_PROFILE` 时启用纯英文 `general` profile。首次使用空状态目录时不导入样例；可以用 `python scripts/bootstrap.py` 生成本地身份，然后通过管理界面发布文档。

| 领域 | 路径 | 用途 |
| --- | --- | --- |
| `general` | 不设环境变量 | 通用知识库 |
| `bluewhale_demo` | `data/domain_profile.json` | 双语合成语料，8 个证据类型及规则 |
| `saas_sla` | `examples/saas-sla-profile.json` | 英文 SLA、合规、事故响应与计费 |

设置 `RAGOPS_DOMAIN_PROFILE` 指向 JSON（相对路径以仓库根目录解析），用 `RAGOPS_SAMPLE_DATA=true` 单独启用演示问题和评估。`--with-sample-data` 启动参数选用演示 profile，但不会在启动时自动发布文档。使用 SaaS 配置时，发布一份 `sla_policy` 文档并询问可用性承诺，即可验证路由、检索及引用。配置允许新增证据类型、关键词、条件、查询提示及金额规则；未知字段、重复 ID、坏正则和错误引用在启动时被拒绝，未声明的模型或文档类型也会被拒绝。

## OpenAI 与 Qdrant

安装 `backend/requirements-integrations.txt`，启动 Qdrant，并配置服务可访问的地址。完整变量示例见[英文配置](README.md#openai--qdrant-profile)。`RAGOPS_MODEL_PROVIDER=openai` 和 `RAGOPS_EMBEDDING_PROVIDER=openai` 可独立选择；填写账号可用的模型与 `OPENAI_API_KEY`。替代端点必须支持 `/chat/completions` 的 JSON-object 模式和 `/embeddings` 的 `dimensions`。使用 `RAGOPS_VECTOR_BACKEND=qdrant`，并设置 `QDRANT_URL`、所需的 `QDRANT_API_KEY`、新的 `RAGOPS_STATE_DIR` 与 `VECTOR_COLLECTION`。同一 collection 不得混用不同维度或向量空间。切换与恢复见[运维指南](docs/OPERATIONS.md#switching-profiles-embeddings-or-vector-databases)。国内集成见 [LangGraph / Milvus / 智谱与 DeepSeek](README.md#langgraph--milvus--zhipu-profile)。

## 验证

```bash
npm run typecheck --prefix frontend
npm run build --prefix frontend
python -m pytest -q
python -m compileall -q backend/app
```

本地使用真实应用和确定性数据；OpenAI HTTP 契约使用假响应，Qdrant 本地 SDK 验证不等于托管实例验收。各层边界见[验证记录](docs/VALIDATION.md)与[代码地图](docs/IMPLEMENTATION-MAP.md)。许可证为 [MIT](LICENSE)。
