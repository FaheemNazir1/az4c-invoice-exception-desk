"""Command line. Run these from the code/ folder:

    python -m app run --case ../samples/UC1-S01.json --out out/UC1-S01.json
    python -m app eval --cases tests/cases

eval writes tests/score.json when it runs tests/cases, in this format:
    {"cases": 10, "score": 90.0, "per_case": [{"case_id": "...", "score": 1.0}]}
"""
import argparse
import json
import os
import sys
from pathlib import Path

from .data import CODE_DIR
from .mock_erp import save
from .orchestrator import run_invoice
from .scoring import checks, score_case


def load_env_file(path: Path) -> None:
    """Load KEY=value lines from code/.env. Variables already set take priority."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def run_case(case: dict, auto_approve: bool) -> dict:
    """Run one case end to end: decide, then record the decision."""
    invoice_id = case["input"]["invoice_id"]
    result = run_invoice(case["case_id"], invoice_id)
    result["saved"] = save(invoice_id, result, auto_approve)
    return result


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def cmd_run(args) -> None:
    case = json.loads(Path(args.case).read_text(encoding="utf-8"))
    result = run_case(case, args.auto_approve)
    write_json(Path(args.out), result)
    o = result["orchestration"]
    print(f"Plan:          {', '.join(o['plan'])}\n               {o['why']}")
    print(f"Specialists:   {', '.join(o['specialists_run'])}"
          f"  (safety net added: {o['safety_net_added'] or 'nothing'}; extra call: {o['extra_call'] or 'none'})")
    print(f"Decision:      {result['decision']} ({result['reason_code']}), ₹{result['amount']:,.2f}, "
          f"needs approval: {result['needs_human']}")
    print(f"Reason:        {result['reason']}")
    print(f"Saved:         ERP status {result['saved']['erp_status']}; vendor email {result['saved']['vendor_email']}")
    print(f"Result file:   {args.out}")


def cmd_eval(args) -> None:
    cases_dir = Path(args.cases).resolve()
    expected_dir = cases_dir / "expected"
    if not expected_dir.is_dir():
        expected_dir = cases_dir.parent / "expected"
    per_case, runs = [], []
    for case_file in sorted(cases_dir.glob("*.json")):
        case = json.loads(case_file.read_text(encoding="utf-8"))
        expected = json.loads((expected_dir / case_file.name).read_text(encoding="utf-8"))
        note = ""
        try:
            result = run_case(case, auto_approve=True)
            write_json(CODE_DIR / "out" / case_file.name, result)
            score = score_case(result, expected)
            wrong = [field for field, ok in checks(result, expected).items() if not ok]
            note = f"wrong: {', '.join(wrong)}" if wrong else ""
            runs.append(result["orchestration"])
        except Exception as e:
            print(f"{case['case_id']}: {type(e).__name__}: {e}", file=sys.stderr)
            score = 0.0
        per_case.append({"case_id": case["case_id"], "score": score})
        print(f"{case['case_id']}  {score:.2f}  {note}", flush=True)
    total = round(100 * sum(c["score"] for c in per_case) / len(per_case), 1) if per_case else 0.0
    print(f"Score: {total}% over {len(per_case)} cases")
    fired = sum(bool(r["safety_net_added"]) for r in runs)
    print(f"Safety net fired in {fired} of {len(runs)} runs; "
          f"extra specialist call in {sum(bool(r['extra_call']) for r in runs)}; "
          f"specialist answers that fell back to tool results: {sum(len(r['fallbacks']) for r in runs)} "
          f"of {sum(len(r['specialists_run']) for r in runs)}")
    if cases_dir.is_relative_to(CODE_DIR / "tests"):
        write_json(CODE_DIR / "tests" / "score.json", {"cases": len(per_case), "score": total, "per_case": per_case})


def main() -> None:
    load_env_file(CODE_DIR / ".env")
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")   # Windows consoles can't print ₹ by default

    parser = argparse.ArgumentParser(prog="python -m app", description="UC1: Invoice exception desk")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("run", help="run one case end to end and write the result")
    p.add_argument("--case", required=True, help="case JSON file")
    p.add_argument("--out", required=True, help="where to write the result JSON")
    p.add_argument("--auto-approve", action="store_true", help="release large payments without waiting")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("eval", help="run every case in a folder and print the score")
    p.add_argument("--cases", required=True, help="folder of case JSON files")
    p.set_defaults(func=cmd_eval)

    p = sub.add_parser("approve", help="resume a paused run (Parts B and C only)")
    p.add_argument("run_id")
    p.add_argument("--action", required=True, choices=["approve", "reject", "change"])
    p.set_defaults(func=lambda args: sys.exit("Approval resume belongs to Parts B and C; Part A does not pause."))

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
