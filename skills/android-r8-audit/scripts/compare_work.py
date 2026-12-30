#!/usr/bin/env python3
"""Compare selected WorkSpec rows in two closed, consistent SQLite snapshots."""

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path


STATES = ("ENQUEUED", "RUNNING", "SUCCEEDED", "FAILED", "BLOCKED", "CANCELLED")


def read(path):
    path = path.resolve(strict=True)
    for suffix in ("-wal", "-journal"):
        sidecar = Path(str(path) + suffix)
        if sidecar.exists() and sidecar.stat().st_size:
            raise ValueError("use a closed, checkpointed copy with no pending WAL or journal")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        columns = {r[1] for r in db.execute("PRAGMA table_info(WorkSpec)")}
        fields = ["id", "worker_class_name", "state", "interval_duration", "run_attempt_count"]
        if not set(fields).issubset(columns):
            raise ValueError("unsupported WorkSpec schema")
        fields += [name for name in ("period_count", "generation") if name in columns]
        db.row_factory = sqlite3.Row
        query = "SELECT " + ", ".join(fields) + " FROM WorkSpec"
        rows = {}
        for row in db.execute(query):
            if row["id"] in rows or row["state"] not in range(len(STATES)):
                raise ValueError("duplicate ID or unrecognized WorkSpec state")
            rows[row["id"]] = dict(row)
        return rows


def compare(before, after, workers, observe):
    results = []
    for worker in sorted(set(workers)):
        pending = [r for r in before.values()
                   if r["worker_class_name"] == worker and r["state"] in (0, 4)]
        changes = Counter()
        states = Counter()
        for old in pending:
            new = after.get(old["id"])
            if new is None:
                changes["missing_id"] += 1
                continue
            states[STATES[new["state"]]] += 1
            for field in ("worker_class_name", "interval_duration", "state",
                          "generation", "period_count", "run_attempt_count"):
                if field in old and field in new and new[field] != old[field]:
                    changes[field] += 1
        added = sum(r["worker_class_name"] == worker and r["id"] not in before
                    for r in after.values())
        failed = not pending or (not observe and bool(changes or added))
        results.append(dict(worker=worker, pending_before=len(pending), states_after=dict(states),
                            new_ids=added, changes=dict(changes), failed=failed))
    return dict(mode="observe" if observe else "restore", results=results,
                failed=sum(r["failed"] for r in results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--worker", action="append", required=True,
                        help="literal worker_class_name stored in the first snapshot (repeatable)")
    parser.add_argument("--observe", action="store_true",
                        help="describe changes after execution without requiring an unchanged queue")
    args = parser.parse_args()
    try:
        if args.before.samefile(args.after):
            raise ValueError("supply two distinct snapshots")
        report = compare(read(args.before), read(args.after), args.worker, args.observe)
    except (OSError, sqlite3.Error, ValueError) as err:
        parser.error(str(err))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
