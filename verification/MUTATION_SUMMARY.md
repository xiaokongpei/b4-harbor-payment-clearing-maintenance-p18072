# 变异测试报告（Order #18072 支付清结算四轮持续维护演进·专家级）

- **变异体总数**：18
- **成功检出拦截数**：18
- **检出率（Detection Rate）**：100.0%（验收门槛 >= 90.0%）
- **总耗时**：4.53s

| 编号 | 里程碑 | 注入文件 | 故障描述 | 验证用例 | 状态 |
|---|---|---|---|---|---|
| `MUT-01` | `M1` | `app/split_engine.py` | Refund uses drifted current FX rate instead of locked_rate_micros causing FX arbitrage loss | `test_14` | 检出拦截 (DETECTED) |
| `MUT-02` | `M1` | `app/fx_engine.py` | FX registry permits non-unit rate_micros for base settlement currency CNY | `test_17` | 检出拦截 (DETECTED) |
| `MUT-03` | `M1` | `app/split_engine.py` | Multi-step partial FX refund uses naive per-step floor truncation losing rounding dust cents | `test_15` | 检出拦截 (DETECTED) |
| `MUT-04` | `M1` | `app/split_engine.py` | Over-refund validation bypassed allowing refund above remaining original amount | `test_16` | 检出拦截 (DETECTED) |
| `MUT-05` | `M1` | `app/split_engine.py` | Explicit fx_quote_id ignored in favor of latest spot quote | `test_18` | 检出拦截 (DETECTED) |
| `MUT-06` | `M2` | `app/split_engine.py` | Split rule validation permits platform fee + split bps > 10000 | `test_20` | 检出拦截 (DETECTED) |
| `MUT-07` | `M2` | `app/split_engine.py` | Primary merchant remainder calculation drops 1 cent breaking split cent conservation | `test_19` | 检出拦截 (DETECTED) |
| `MUT-08` | `M2` | `app/split_engine.py` | Partial refund skips proportional clawback on non-primary split recipients | `test_21 or test_22` | 检出拦截 (DETECTED) |
| `MUT-09` | `M2` | `app/split_engine.py` | Split rule validator allows primary merchant to list itself as sub-recipient | `test_23` | 检出拦截 (DETECTED) |
| `MUT-10` | `M3` | `app/dispute_engine.py` | Dispute open skips unrefunded settlement cap check allowing over-dispute freeze | `test_28` | 检出拦截 (DETECTED) |
| `MUT-11` | `M3` | `app/dispute_engine.py` | Duplicate active dispute check bypassed permitting double freeze on same order | `test_28` | 检出拦截 (DETECTED) |
| `MUT-12` | `M3` | `app/dispute_engine.py` | LOST dispute omits dispute_fee_cents debit losing platform fee recovery | `test_27` | 检出拦截 (DETECTED) |
| `MUT-13` | `M3` | `app/split_engine.py` | Refund allows refunding an order that already lost a chargeback dispute | `test_27` | 检出拦截 (DETECTED) |
| `MUT-14` | `M3` | `app/dispute_engine.py` | Finalized dispute permits illegal re-resolution from WON to LOST | `test_29` | 检出拦截 (DETECTED) |
| `MUT-15` | `M3` | `app/split_engine.py` | Refund ignores active dispute reserve headroom | `test_30` | 检出拦截 (DETECTED) |
| `MUT-16` | `M4` | `app/payout_reconciler.py` | Payout batch fails to subtract frozen dispute cents disbursing held reserves | `test_31` | 检出拦截 (DETECTED) |
| `MUT-17` | `M4` | `app/payout_reconciler.py` | Payout batch ignores idempotent payout_batch_key paying parties twice | `test_33` | 检出拦截 (DETECTED) |
| `MUT-18` | `M4` | `app/payout_reconciler.py` | 3-way conservation audit ignores order split drift masking tampered allocations | `test_34` | 检出拦截 (DETECTED) |
