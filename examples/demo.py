"""Write a ledger of simulated agent actions, then tamper with it and watch verify catch it.

No agent or model is involved: the actions are made up so the output is the same every run.
"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actionledger import Ledger, verify_file  # noqa: E402


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "ledger.jsonl"
        ledger = Ledger(path)
        ledger.append("billing-agent", "lookup_invoice", {"invoice": "INV-1042"})
        ledger.append("billing-agent", "issue_refund", {"invoice": "INV-1042", "amount_usd": 20})
        ledger.append("support-agent", "send_email", {"to": "customer", "template": "refund_done"})
        ledger.append("billing-agent", "close_ticket", {"ticket": 77})
        count, head = ledger.head()
        print(f"Wrote {count} entries. Head saved: {head[:16]}...\n")

        original = path.read_text()

        print("1) Verify the untouched ledger")
        show(verify_file(path))

        print("\n2) Someone changes the refund from $20 to $2000 in the file")
        lines = original.split("\n")
        lines[1] = lines[1].replace('"amount_usd":20', '"amount_usd":2000')
        path.write_text("\n".join(lines))
        result = verify_file(path)
        show(result)
        assert not result.ok and result.problem.line == 2 and result.problem.kind == "bad_hash"

        print("\n3) Someone deletes the last two entries instead (against the saved head)")
        path.write_text("\n".join(original.split("\n")[:2]) + "\n")
        result = verify_file(path, expect_count=count, expect_head=head)
        show(result)
        assert not result.ok
    return 0


def show(result) -> None:
    if result.ok:
        print(f"   OK: {result.entries} entries")
    else:
        p = result.problem
        where = f"line {p.line}" if p.line else "the ledger"
        print(f"   BROKEN at {where}: {p.message} [{p.kind}]")


if __name__ == "__main__":
    sys.exit(main())
