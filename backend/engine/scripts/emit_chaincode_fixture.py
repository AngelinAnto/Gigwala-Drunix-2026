"""Emit the cross-language golden payload.

The Go test reads tests/fixtures/chaincode_input.json and validates it against
the contract's own input rules, so a change to either side breaks the build.

Run: python scripts/emit_chaincode_fixture.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gigwala_engine.engine import assess  # noqa: E402
from gigwala_engine.ingest import load_csv  # noqa: E402

record = next(load_csv(ROOT / "tests" / "fixtures" / "workers_sample.csv"))
payload = assess(record, salt="golden-fixture-salt").to_chaincode_input()
out = ROOT / "tests" / "fixtures" / "chaincode_input.json"
out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(f"wrote {out.relative_to(ROOT)} ({len(payload)} fields)")
