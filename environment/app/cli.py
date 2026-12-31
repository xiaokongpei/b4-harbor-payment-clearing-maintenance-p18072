from __future__ import annotations

import argparse
import json
import pathlib

from app.db import VirtualClock, init_db
from app.payout_reconciler import CutoffPayoutReconciler


def main() -> int:
    ap = argparse.ArgumentParser(description="Payment Clearing Continuous Maintenance CLI")
    ap.add_argument("--db", required=True)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_pay = sub.add_parser("payout")
    p_pay.add_argument("--batch-key", required=True)
    sub.add_parser("audit")

    args = ap.parse_args()
    db_path = pathlib.Path(args.db)
    init_db(db_path)
    clk = VirtualClock()
    rec = CutoffPayoutReconciler(db_path, clk)

    if args.cmd == "payout":
        res = rec.run_payout_batch(args.batch_key)
    elif args.cmd == "audit":
        res = rec.audit_three_way_conservation()
    else:
        raise ValueError(args.cmd)

    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
