"""Conversation eval: multi-turn scenarios against a running server's /chat endpoint (real model).

Usage: python run_eval.py <base_url> [scenario_id ...]
Prints per-check results and a pass rate. Exit code 0 always (it's a quality metric, not a gate).
Pacing keeps requests under the production per-client limit.
"""
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

import httpx

SCENARIOS = json.loads((Path(__file__).parent / "conversations.json").read_text(encoding="utf-8"))
_MISSING = object()


def get(obj, path):
    for part in path.split("."):
        if isinstance(obj, dict) and part in obj:
            obj = obj[part]
        else:
            return _MISSING
    return obj


def check(resp, path, op, value=None):
    v = get(resp, path)
    if op == "absent":
        return v is _MISSING or v in (None, "")
    if op == "present":
        return v is not _MISSING and v not in (None, "", {}, [])
    if v is _MISSING:
        return op == "not_contains"
    if op == "eq":
        return v == value
    if op == "in":
        return v in value
    if op == "contains":
        return str(value).lower() in str(v).lower()
    if op == "not_contains":
        return str(value).lower() not in str(v).lower()
    if op == "matches":
        return re.search(value, str(v)) is not None
    if op == "gt":
        return float(v) > value
    if op == "min_len":
        return len(str(v)) >= value
    if op == "weekday":
        return dt.date.fromisoformat(v).weekday() == value
    raise ValueError(op)


def main(base, only):
    total = passed = 0
    failures = []
    with httpx.Client(timeout=90) as http:
        for sc in SCENARIOS:
            if only and sc["id"] not in only:
                continue
            poster = dict(sc.get("setup") or {})
            last = sc.get("last_assistant", "")
            for i, t in enumerate(sc["turns"]):
                for attempt in range(3):
                    r = http.post(f"{base}/chat", json={"message": t["say"], "poster": poster, "last_assistant": last,
                                                             "selected": t.get("selected"), "pending_import": t.get("pending_import", False)})
                    if r.status_code == 429:
                        time.sleep(20)
                        continue
                    break
                time.sleep(4.5)
                if r.status_code != 200:
                    total += len(t["expect"])
                    failures.append((sc["id"], i, f"HTTP {r.status_code}", r.text[:200]))
                    print(f"[FAIL] {sc['id']}#{i} HTTP {r.status_code}")
                    break
                resp = r.json()
                for exp in t["expect"]:
                    path, op, *val = exp
                    ok = check(resp, path, op, *val)
                    total += 1
                    passed += ok
                    if not ok:
                        got = get(resp, path)
                        failures.append((sc["id"], i, f"{path} {op} {val[0] if val else ''}", None if got is _MISSING else got))
                print(f"[{'PASS' if all(check(resp, e[0], e[1], *e[2:]) for e in t['expect']) else 'FAIL'}] {sc['id']}#{i}: "
                      f"{resp.get('reply', '')[:110]!r}")
                poster, last = resp["poster"], resp["reply"]
    print(f"\n{passed}/{total} checks passed ({100 * passed / max(total, 1):.0f}%)")
    for f in failures:
        print("  -", f)


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/"), set(sys.argv[2:]))
