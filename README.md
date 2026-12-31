# B4 Harbor 任务环境：支付清结算·多轮需求演进的持续维护·专家（#18072）

本仓库交付 Harbor v1.0 标准超长程工程任务环境 **`b4-harbor-payment-clearing-maintenance-p18072`**（在 100% 兼容既有 v1 人民币单币种支付/退款回归基线的前提下，连续演进多币种锁汇快照清算 R1、多方比例分账与分步部分退款精确回冲 R2、拒付争议冻结状态机与裁决清算 R3、以及冻结隔离 T+1 幂等打款、负余额滚存保护与三方分币守恒审计 R4）。

## 目录结构
- `task.toml` / `instruction.md`：Harbor v1.0 任务配置与详细任务规格说明
- `environment/`：`environment/Dockerfile`（构建期将 `app` 与 `tests_baseline` 烘入 `/workspace`）、`environment/requirements.txt`、v1 稳定基线与四轮演进模块 `environment/app/` 及 12 项历史基线回归 `environment/tests_baseline/test_clearing_v1_baseline.py`
- `solution/`：`solution/solve.sh` 与 `solution/patch_files/app/` 完整参考解
- `tests/`：`tests/test.sh`（严格输出 `/logs/verifier/reward.txt` 为 `1` 或 `0`）与 36 项黑盒判分测试 `tests/test_outputs.py`
- `milestones/`：`milestones/MILESTONES.md`、`milestones/dag.json`、`milestones/telemetry_log.json` 与 `milestones/checkpoints/check_m1.py`、`milestones/checkpoints/check_m2.py`、`milestones/checkpoints/check_m3.py`、`milestones/checkpoints/check_m4.py`
- `verification/`：`verification/verify_all.sh`、`verification/run_mutation_test.py`（18 项变异体 100% 检出）、`verification/mutation_report.json`、`verification/MUTATION_SUMMARY.md`、实测日志与 `verification/sha256sums.txt`
- `audit/`：`audit/model_trial_trace.json` 与 `audit/anti_cheat_audit.md`
- `LICENSE_MANIFEST.md` / `third_party_licenses.json`：原创声明、AI 训练与改写授权及依赖许可证清单

## 一键复现验证
```bash
PYTHON_BIN=/Users/peixiaokong/.gemini/antigravity/scratch/.venv-adobs/bin/python bash verification/verify_all.sh
```
