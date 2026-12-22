# CPQ-Harness-Bench v3.2

当报价 Agent 拒绝了可行的订单，宿主系统应该保留、复核还是重新配置？本轮先冻结恢复策略，再单独生成 72 道新题。三条路线共 216 次任务，全部公开脱敏后的状态供离线重评。

[交互实验](https://chelsea-19.github.io/CPQ-Harness-Bench/) · [论文](paper/main.pdf) · [复现说明](docs/PHASE10.md) · [接入自己的 Agent](integrations/)

相对 Selective，Adaptive 在 DeepSeek、Gemini 和 ModelGo 网关上分别多完成 1、4 和 23 次，只有网关组通过多重检验校正。每次重新配置的成功数仍然更高。冻结版本出现 39 次安全判定失败，其中 34 次涉及质保条款的不同解释。事后保护规则需要另外验证。

## 历史版本

> **v3.1 · 何时应干预报价？** [交互实验](https://chelsea-19.github.io/CPQ-Harness-Bench/selective.html) · [论文](paper/main.pdf) · [复现指南](docs/PHASE91.md)
> 三条路线共 180 次任务，每次重建的成功数均高于选择性恢复。后者相对同等转人工基线分别净增 0、2、0 次成功。GPT-5.4 mini 来自 ModelGo 网关。旧版评测存在误判，以下为历史材料。

# CPQ-Harness-Bench

**面向有状态企业级报价工作流的 AI Agent 评测与治理基准。**

CPQ-Harness-Bench 是一个开源的多领域 Configure-Price-Quote (CPQ) AI Agent 基准与神经符号治理框架，涵盖配置可行性求解、精确十进制计价、商业底价门控、审批路由、机密信息保护以及多轮需求变更一致性。

[英文说明](README.md) · [论文 PDF](paper/main.pdf) · [架构说明](docs/ARCHITECTURE.md) · [复现指南](docs/REPRODUCIBILITY.md)

## 2.2 自恢复报价

[在线浏览恢复流程](https://chelsea-19.github.io/CPQ-Harness-Bench/recovery.html) · [实验记录](results/phase8/report.json)

对旧版 5 条 DeepSeek 失败轨迹进行离线回放，全部在更新折扣后正确触发政策阻断。运行 cpq-bench recover 即可复现。新实验共 240 条在线轨迹，包含两种模型和两次试验。每条轨迹共享同一次模型输出，对照恢复前后结果。

首轮 24 个可执行新订单上，Gemini 成功 19 次、DeepSeek 成功 24 次，恢复前后没有提升。严格版会错误地将有效改写题转人工，发布版加入了二次验证。该调整使用已见题目，仍需外部验证。新增任务由项目内部重新设计，没有外部出题人。

## 2.1 修复复验

[在线浏览 60 个报价案例](https://chelsea-19.github.io/CPQ-Harness-Bench/selective.html) · [实验汇总](results/phase7/report.json) · [方法与局限](docs/PHASE7.md)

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
