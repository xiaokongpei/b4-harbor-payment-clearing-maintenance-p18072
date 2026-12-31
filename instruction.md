# Harbor 任务说明：支付清结算平台四轮连续需求演进与持续维护（#18072 专家级）

## 1. 任务背景与演进挑战
既有支付清结算核心系统（`v1`）已稳定承载人民币（`CNY`）单币种支付、全额退款、基础手续费与商户余额查询，100% 通过 12 项历史基线回归测试（`tests_baseline/test_clearing_v1_baseline.py`）。

随着跨境收单与平台分账业务上线，系统需要在**零破坏既有 12 项 `v1` 接口回归**的前提下，完成 **4 轮强耦合需求演进（M1/R1 → M2/R2 → M3/R3 → M4/R4）**，每轮演进均依赖前轮引入的状态机与账务不变量：

## 2. 账务整数分铁律与四轮演进里程碑（M1 → M4）

### M1（R1：多币种清算与锁汇快照引擎，`app/fx_engine.py`）
- 支持登记多币种牌价报价（`fx_quotes`，整数微汇率 `rate_micros`，`1_000_000 = 1.000000`，默认 `CNY` 恒为 `1_000_000`）。
- 跨境支付入账（`USD`/`EUR`/`HKD` 等）按 `(orig_amount_minor * rate_micros + 500_000) // 1_000_000` 精确折算为结算币种整数分 `settlement_cny_cents`，并在订单 `clearing_orders` 上**永久锁定原单汇率快照 `locked_rate_micros`**。
- 后续发生全额或多次部分退款时，必须严格使用原单锁定汇率 `locked_rate_micros` 折算退款结算分（严禁采用当日漂移的新牌价，防止汇兑套利亏损），且累计退款原币金额不得超过原单金额（超退返回 HTTP `409`）。

### M2（R2：多方比例分账与分步部分退款精确回冲，`app/split_engine.py`）
- 支持按商户配置多方分账规则（`split_rules`：平台佣金 `platform_fee_bps` + 子商户/渠道分润方列表 `bps`，总和不得超过 `10000 bps`，残差归主商户，保证每笔订单所有分账方整数分之和严格等于 `settlement_cny_cents`）。
- **与 R1 强耦合**：分账基数直接取自 R1 锁汇后的 `settlement_cny_cents`，并同步写入复式分录 `ledger_entries`（`DEBIT CHANNEL_RECEIVABLE == SUM(CREDIT split_recipients + PLATFORM_FEE_REVENUE)`）。
- **多次部分退款按比例回冲**：发生部分退款时按原分账占比精确回冲各方分账金额，最后一笔补齐全部剩余退款时须将各方已分账余额清零，严格保证任意分账方累计回冲金额绝不超过其原入账分账金额（零多扣、零 1 分钱尾差）。

### M3（R3：拒付争议冻结状态机与裁决清算，`app/dispute_engine.py`）
- 实现拒付争议全生命周期状态机：`OPENED -> EVIDENCE_SUBMITTED -> WON | LOST`（非法状态跃迁返回 HTTP `409`）。
- **与 R1 + R2 强耦合**：
  - 发起拒付（`OPENED`）：校验争议金额不超过该订单「尚未退款的剩余结算额」（同一订单同时只允许 1 个未结案争议，超额或重复开案返回 HTTP `409`），并立即在主商户账面冻结对应 `frozen_cents`。
  - 商户胜诉（`WON`）：全额解冻 `frozen_cents`，恢复可打款余额。
  - 商户败诉（`LOST`）：解除冻结、永久扣减商户应付余额并加收争议手续费 `dispute_fee_cents`（默认 `1500` 分），写入借贷平衡的复式冲正分录，同时锁定该订单禁止继续退款（返回 HTTP `409`）。

### M4（R4：T+1 日切打款、负余额滚存保护与三方分币守恒审计，`app/payout_reconciler.py`）
- **与 R1 + R2 + R3 强耦合**：`POST /v1/payouts/run` 汇总指定商户或全量分账方的可结算净额：`available_payout_cents = total_credited_splits - total_refund_clawbacks - frozen_dispute_cents - lost_dispute_total_debits - already_paid_cents`。
- **冻结隔离与负余额保护**：处于 `OPENED` / `EVIDENCE_SUBMITTED` 状态的拒付冻结资金绝不可被打款出金；若因拒付败诉或大额退款导致某商户 `available_payout_cents <= 0`，严禁生成负额打款单，保留赤字滚存至后续正向收单抵扣。
- **幂等打款与三方守恒审计**：同一 `payout_batch_key` 重放幂等零重复打款；`GET /v1/reconcile/audit` 同步核验全局复式分录 `SUM(DEBIT) == SUM(CREDIT)`、所有订单分账之和等于锁汇结算额、及全量参与方账面净额平衡（`drift_cents == 0`）。

## 3. 验收判分命令
- 空提交校验：`bash tests/test.sh`（预期退出码非 0，`/logs/verifier/reward.txt` 为 `0`）
- 参考解校验：`bash solution/solve.sh && bash tests/test.sh`（预期退出码 0，`/logs/verifier/reward.txt` 为 `1`，36 项测试全通过）
