# 来源与授权说明（LICENSE MANIFEST — Order #18072）

## 1. 原创代码与合成数据授权声明
- 本仓库 `b4-harbor-payment-clearing-maintenance-p18072` 内的全部业务源码（`environment/app/`）、参考解补丁（`solution/`）、36 项黑盒判分测试（`tests/`）、18 项变异测试与验证脚本（`verification/`）、里程碑检查点（`milestones/`）及合成支付清结算数据均由资深工程师针对本单 **100% 原创构建**。
- **AI 训练与改写授权**：本交付物以 **MIT License** 开源交付，明确授予客户及下游使用方永久、不可撤销、全球范围内的 **AI 模型训练（Pre-training / SFT / RL）、模型评测（Benchmarking & Evaluation）及任意改写衍生加工（Derivative Modification）** 权利。
- **合规与隐私零泄露保证**：全部测试商户、外汇报价、订单、拒付单号与打款记录均为 100% 合成测试数据，**不含任何真实生产交易、个人身份隐私（PII）、有效密钥凭证或未经授权的第三方受版权保护内容**。

## 2. 第三方开源依赖清单（全部兼容商业及 AI 训练使用）
完整机器可读清单见 `third_party_licenses.json`：
- `python:3.12-slim`（PSF License）
- `fastapi==0.115.6`（MIT License）
- `uvicorn==0.34.0`（BSD-3-Clause License）
- `pydantic==2.10.3`（MIT License）
- `httpx==0.28.1`（BSD-3-Clause License）
- `pytest==8.3.4`（MIT License）
- `pytest-asyncio==0.24.0`（Apache-2.0 License）
- `prometheus-client==0.21.1`（Apache-2.0 License）
