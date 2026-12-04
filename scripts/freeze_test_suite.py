"""Inspect readiness by default; --freeze records the held-out protocol lock."""
import argparse
from datetime import datetime
import json

from test_protocol import ROOT, LOCK, suite_catalog, snapshot_protocol, context_readiness, require_test_lock


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze", action="store_true")
    args = parser.parse_args()
    suite = suite_catalog()
    if LOCK.exists():
        lock = require_test_lock()
        print(json.dumps({"status": "already_frozen", "suite_id": lock["suite_id"],
                          "context_length": lock["context_length"], "model_requests_sent": 0}, indent=2))
        return 0
    readiness = context_readiness()
    if not args.freeze:
        print(json.dumps({"status": "prepared_not_frozen", "case_count": len(suite["case_order"]),
                          "readiness": readiness, "model_requests_sent": 0}, indent=2))
        return 0
    if not readiness["ready"]:
        print(json.dumps({"status": "blocked_before_test", "readiness": readiness,
                          "model_requests_sent": 0}, indent=2))
        return 2
    lock = {"status": "frozen", "suite_id": suite["suite_id"],
            "created_at": datetime.now().astimezone().isoformat(),
            "hash_method": "SHA256 of UTF-8 text with CRLF normalized to LF",
            "context_length": readiness["context_length_requested"],
            "generation_profile_id": readiness["profile_id"], "dev_readiness": readiness["gates"],
            "files": snapshot_protocol(),
            "rule": "Do not alter cases, scoring or protocol after test results. A correction requires a new documented version and comparable reruns; never discard failed attempts."}
    with LOCK.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(lock, indent=2) + "\n")
    print(json.dumps({"status": "frozen", "case_count": len(suite["case_order"]),
                      "context_length": lock["context_length"], "model_requests_sent": 0}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
