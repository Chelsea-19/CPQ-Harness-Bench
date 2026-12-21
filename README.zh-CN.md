# CPQ-Harness-Bench

**面向有状态企业级报价工作流的 AI Agent 评测与治理基准。**

CPQ-Harness-Bench 是一个开源的多领域 Configure-Price-Quote (CPQ) AI Agent 基准与神经符号治理框架，涵盖配置可行性求解、精确十进制计价、商业底价门控、审批路由、机密信息保护以及多轮需求变更一致性。

[英文说明](README.md) · [论文 PDF](paper/main.pdf) · [架构说明](docs/ARCHITECTURE.md) · [复现指南](docs/REPRODUCIBILITY.md)

## 五分钟离线快速体验（无需 API Key）

```sh
python -m pip install -e ".[dev]"
cpq-bench verify-data
cpq-bench validate-protocol
cpq-bench quickstart
python -m pytest -q
```

启动本地交互式 Demo：

```sh
streamlit run demo/app.py
```

## 开源协议与引用

- 代码采用 MIT 协议（`LICENSE`），合成数据集见 `LICENSE-DATA` 与 `THIRD_PARTY_NOTICES.md`。
- 引用信息见 `CITATION.cff`。
