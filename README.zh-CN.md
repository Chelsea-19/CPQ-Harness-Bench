# CPQ-Harness-Bench

**面向有状态企业级报价工作流的 AI Agent 评测与治理基准。**

CPQ-Harness-Bench 是一个开源的多领域 Configure-Price-Quote (CPQ) AI Agent 基准与神经符号治理框架，涵盖配置可行性求解、精确十进制计价、商业底价门控、审批路由、机密信息保护以及多轮需求变更一致性。

[英文说明](README.md) · [论文 PDF](paper/main.pdf) · [架构说明](docs/ARCHITECTURE.md) · [复现指南](docs/REPRODUCIBILITY.md)

## 2.1 修复复验

[在线浏览 60 个报价案例](https://chelsea-19.github.io/CPQ-Harness-Bench/) · [实验汇总](results/phase7/report.json) · [方法与局限](docs/PHASE7.md)

在 Gemini 3.5 Flash-Lite 全球接口上，144 次报价均可评分。36 个压力场景中，受治理系统成功 33 次，基线成功 28 次（p=0.227）。24 个工业场景中，两者分别成功 22 次和 20 次（p=0.625）。这些复用了早期任务的结果尚不能证明普遍优势。

修改订单后，受治理路径会作废旧审批并检查新草稿。未完成修改仍计失败。12 个修改场景中，完整系统全部通过，去掉状态管理、去掉验证器的两个版本各出现一次旧报价确认。解析器只覆盖有限的脚本表达。

权限复验 72 次中 65 次正确，7 次多余暂缓。旧版 Gemini 的 72 个无效输出另行保留。此前的 DeepSeek 实验使用旧执行路径。

DeepSeek Flash 修复复验 144 条全部可评分。在压力场景中，B2 和 M-Full 分别成功 32/36 和 31/36（p=1.000），工业场景分别成功 22/24 和 21/24（p=1.000）。按 12 个模板重采样，DeepSeek 相对 Gemini 的治理增益差为 -16.67 个百分点，95% 区间为 -50.00 至 +16.67 个百分点。

在 12 个修改场景里，DeepSeek 完整系统没有确认旧草稿，但只完成 7 次。其余 5 次没有完成应有的政策阻断，全部保留为失败。移除状态管理和验证器后分别有 6 次和 4 次过期确认。

![两种模型实测](paper/figures/repair.svg)

## 五分钟离线快速体验（无需 API Key）

```sh
python -m pip install -e ".[dev,demo]"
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
