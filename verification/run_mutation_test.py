#!/usr/bin/env python3
"""Run 18 targeted domain mutants against tests/test_outputs.py for Order #18072."""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]

MUTANTS: list[dict[str, str]] = [
    {
        "id": "MUT-01",
        "milestone": "M1",
        "file": "app/split_engine.py",
        "description": "Refund uses drifted current FX rate instead of locked_rate_micros causing FX arbitrage loss",
        "target": 'locked_rate = int(order["locked_rate_micros"])',
        "replacement": 'locked_rate = int(conn.execute("SELECT rate_micros FROM fx_quotes WHERE currency = ? ORDER BY effective_ts DESC, rowid DESC LIMIT 1", (order["orig_currency"],)).fetchone()[0])',
        "tests": "test_14",
    },
    {
        "id": "MUT-02",
        "milestone": "M1",
        "file": "app/fx_engine.py",
        "description": "FX registry permits non-unit rate_micros for base settlement currency CNY",
        "target": 'if cur == "CNY" and int(rate_micros) != 1_000_000:',
        "replacement": "if False:",
        "tests": "test_17",
    },
    {
        "id": "MUT-03",
        "milestone": "M1",
        "file": "app/split_engine.py",
        "description": "Multi-step partial FX refund uses naive per-step floor truncation losing rounding dust cents",
        "target": "refund_cny = new_cum_cny - prev_ref_cny",
        "replacement": "refund_cny = (req_orig * locked_rate) // 1_000_000",
        "tests": "test_15",
    },
    {
        "id": "MUT-04",
        "milestone": "M1",
        "file": "app/split_engine.py",
        "description": "Over-refund validation bypassed allowing refund above remaining original amount",
        "target": "if req_orig <= 0 or req_orig > rem_orig:",
        "replacement": "if req_orig <= 0:",
        "tests": "test_16",
    },
    {
        "id": "MUT-05",
        "milestone": "M1",
        "file": "app/split_engine.py",
        "description": "Explicit fx_quote_id ignored in favor of latest spot quote",
        "target": "if fx_quote_id:",
        "replacement": "if False and fx_quote_id:",
        "tests": "test_18",
    },
    {
        "id": "MUT-06",
        "milestone": "M2",
        "file": "app/split_engine.py",
        "description": "Split rule validation permits platform fee + split bps > 10000",
        "target": "if fee_bps + total_sub_bps > 10000:",
        "replacement": "if False:",
        "tests": "test_20",
    },
    {
        "id": "MUT-07",
        "milestone": "M2",
        "file": "app/split_engine.py",
        "description": "Primary merchant remainder calculation drops 1 cent breaking split cent conservation",
        "target": "primary_amt = distributable - sub_sum",
        "replacement": "primary_amt = distributable - sub_sum - 1",
        "tests": "test_19",
    },
    {
        "id": "MUT-08",
        "milestone": "M2",
        "file": "app/split_engine.py",
        "description": "Partial refund skips proportional clawback on non-primary split recipients",
        "target": "for s in non_primary:",
        "replacement": "for s in []:",
        "tests": "test_21 or test_22",
    },
    {
        "id": "MUT-09",
        "milestone": "M2",
        "file": "app/split_engine.py",
        "description": "Split rule validator allows primary merchant to list itself as sub-recipient",
        "target": "if not rid or rid == merchant_id:",
        "replacement": "if not rid:",
        "tests": "test_23",
    },
    {
        "id": "MUT-10",
        "milestone": "M3",
        "file": "app/dispute_engine.py",
        "description": "Dispute open skips unrefunded settlement cap check allowing over-dispute freeze",
        "target": "if int(dispute_cny_cents) > unrefunded_cny:",
        "replacement": "if False:",
        "tests": "test_28",
    },
    {
        "id": "MUT-11",
        "milestone": "M3",
        "file": "app/dispute_engine.py",
        "description": "Duplicate active dispute check bypassed permitting double freeze on same order",
        "target": "if existing_active is not None:",
        "replacement": "if False and existing_active is not None:",
        "tests": "test_28",
    },
    {
        "id": "MUT-12",
        "milestone": "M3",
        "file": "app/dispute_engine.py",
        "description": "LOST dispute omits dispute_fee_cents debit losing platform fee recovery",
        "target": "if dfee > 0:",
        "replacement": "if False and dfee > 0:",
        "tests": "test_27",
    },
    {
        "id": "MUT-13",
        "milestone": "M3",
        "file": "app/split_engine.py",
        "description": "Refund allows refunding an order that already lost a chargeback dispute",
        "target": "if lost_disp is not None:",
        "replacement": "if False and lost_disp is not None:",
        "tests": "test_27",
    },
    {
        "id": "MUT-14",
        "milestone": "M3",
        "file": "app/dispute_engine.py",
        "description": "Finalized dispute permits illegal re-resolution from WON to LOST",
        "target": 'if str(row["status"]) not in ("OPENED", "EVIDENCE_SUBMITTED"):',
        "replacement": "if False:",
        "tests": "test_29",
    },
    {
        "id": "MUT-15",
        "milestone": "M3",
        "file": "app/split_engine.py",
        "description": "Refund ignores active dispute reserve headroom",
        "target": "if settlement_total - new_cum_cny < active_disp:",
        "replacement": "if False:",
        "tests": "test_30",
    },
    {
        "id": "MUT-16",
        "milestone": "M4",
        "file": "app/payout_reconciler.py",
        "description": "Payout batch fails to subtract frozen dispute cents disbursing held reserves",
        "target": "avail = (cr - db) - frozen - already_paid",
        "replacement": "avail = (cr - db) - already_paid",
        "tests": "test_31",
    },
    {
        "id": "MUT-17",
        "milestone": "M4",
        "file": "app/payout_reconciler.py",
        "description": "Payout batch ignores idempotent payout_batch_key paying parties twice",
        "target": "if dup is not None:",
        "replacement": "if False and dup is not None:",
        "tests": "test_33",
    },
    {
        "id": "MUT-18",
        "milestone": "M4",
        "file": "app/payout_reconciler.py",
        "description": "3-way conservation audit ignores order split drift masking tampered allocations",
        "target": 'order_split_drift += abs(expected_alloc - int(s_row["alloc"]))',
        "replacement": "order_split_drift += 0; party_parity_diff = 0",
        "tests": "test_34",
    },
]

# Ensure MUT-18 also masks party_parity_diff cleanly
MUTANTS[17]["target"] = "drift_cents = double_entry_diff + order_split_drift + party_parity_diff"
MUTANTS[17]["replacement"] = "drift_cents = double_entry_diff"


def main() -> int:
    verif_dir = ROOT / "verification"
    verif_dir.mkdir(parents=True, exist_ok=True)
    results = []
    detected_count = 0
    t0 = time.monotonic()

    with tempfile.TemporaryDirectory(prefix="harbor_maint_mut_") as tmpdir:
        base_ws = pathlib.Path(tmpdir) / "oracle_base"
        shutil.copytree(ROOT / "environment", base_ws)
        env_solve = dict(os.environ, WORKSPACE_DIR=str(base_ws))
        subprocess.check_call(["bash", str(ROOT / "solution/solve.sh")], env=env_solve, stdout=subprocess.DEVNULL)

        for m in MUTANTS:
            m_ws = pathlib.Path(tmpdir) / m["id"]
            shutil.copytree(base_ws, m_ws)
            target_file = m_ws / m["file"]
            src = target_file.read_text(encoding="utf-8")
            if m["target"] not in src:
                raise RuntimeError(f"Mutant {m['id']} target snippet not found in {m['file']}")
            target_file.write_text(src.replace(m["target"], m["replacement"], 1), encoding="utf-8")

            env_run = dict(os.environ, PYTHONPATH=str(m_ws), WORKSPACE_DIR=str(m_ws))
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", str(ROOT / "tests/test_outputs.py"), "-k", m["tests"]],
                env=env_run,
                capture_output=True,
                text=True,
            )
            detected = proc.returncode != 0
            if detected:
                detected_count += 1
            results.append(
                {
                    "id": m["id"],
                    "milestone": m["milestone"],
                    "file": m["file"],
                    "description": m["description"],
                    "targeted_tests": m["tests"],
                    "exit_code": proc.returncode,
                    "detected": detected,
                }
            )
            label = "DETECTED" if detected else "MISSED"
            print(f"[{label}] {m['id']} ({m['milestone']} | {m['file']}): {m['description']}")

    elapsed = round(time.monotonic() - t0, 3)
    total = len(MUTANTS)
    rate = round(detected_count / total, 4)
    report = {
        "task_id": "b4-harbor-payment-clearing-maintenance-p18072",
        "order_id": 18072,
        "total_mutants": total,
        "detected_mutants": detected_count,
        "missed_mutants": total - detected_count,
        "detection_rate": rate,
        "threshold": 0.90,
        "passed": rate >= 0.90,
        "elapsed_seconds": elapsed,
        "mutants": results,
    }
    (verif_dir / "mutation_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    md_lines = [
        "# 变异测试报告（Order #18072 支付清结算四轮持续维护演进·专家级）",
        "",
        f"- **变异体总数**：{total}",
        f"- **成功检出拦截数**：{detected_count}",
        f"- **检出率（Detection Rate）**：{rate * 100:.1f}%（验收门槛 >= 90.0%）",
        f"- **总耗时**：{elapsed:.2f}s",
        "",
        "| 编号 | 里程碑 | 注入文件 | 故障描述 | 验证用例 | 状态 |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        st_txt = "检出拦截 (DETECTED)" if r["detected"] else "未检出 (MISSED)"
        md_lines.append(f"| `{r['id']}` | `{r['milestone']}` | `{r['file']}` | {r['description']} | `{r['targeted_tests']}` | {st_txt} |")
    (verif_dir / "MUTATION_SUMMARY.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    if rate < 0.90:
        print(f"FAIL: detection_rate {rate} < 0.90", file=sys.stderr)
        return 1
    print(f"MUTATION SUITE PASSED: {detected_count}/{total} ({rate*100:.1f}%) detected in {elapsed:.2f}s.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
