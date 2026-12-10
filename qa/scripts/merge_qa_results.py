"""Merge per-section QA JSON reports into unified qa/reports/qa_results.json."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

REPORTS_DIR = Path(__file__).resolve().parents[1] / "reports"
SECTION_FILES = [
    "section1_ui_browser.json",
    "section2_inputs_validation.json",
    "section3_4_live_profiling.json",
    "section5_6_diff_and_watchdog.json",
    "section7_8_perf_sec_clean.json",
    "section9_final_demo.json",
]


def main() -> None:
    all_records = []
    by_section: dict[str, dict[str, int]] = {}
    for fname in SECTION_FILES:
        data = json.loads((REPORTS_DIR / fname).read_text(encoding="utf-8"))
        for rec in data["records"]:
            all_records.append(rec)
            sec = rec["section"]
            bucket = by_section.setdefault(sec, {"total": 0, "passed": 0, "failed": 0, "blocked": 0})
            bucket["total"] += 1
            if rec["status"] == "PASS":
                bucket["passed"] += 1
            elif rec["status"] == "FAIL":
                bucket["failed"] += 1
            elif rec["status"] == "BLOCKED":
                bucket["blocked"] += 1

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_executed": len(all_records),
        "passed": sum(1 for r in all_records if r["status"] == "PASS"),
        "failed": sum(1 for r in all_records if r["status"] == "FAIL"),
        "blocked": sum(1 for r in all_records if r["status"] == "BLOCKED"),
        "by_section": by_section,
        "records": all_records,
    }
    out = REPORTS_DIR / "qa_results.json"
    out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "records"}, indent=2))


if __name__ == "__main__":
    main()
