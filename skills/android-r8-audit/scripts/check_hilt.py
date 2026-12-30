#!/usr/bin/env python3
"""Check Hilt aggregation metadata against a generated Java tree, R8 reports and DEX."""

import argparse
import hashlib
import json
import re
import struct
from pathlib import Path

from r8_artifacts import add_inputs, artifact_paths, check_mapping_id, dex_files, read_mapping


PREFIX = "hilt_aggregated_deps."


def fingerprint(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check(args):
    directory, reports, mapping = artifact_paths(args)
    source = args.tree.read_text(encoding="utf-8")
    expected = set(re.findall(r"(?m)^\s*import\s+(hilt_aggregated_deps\.[\w$]+)\s*;", source))
    if not expected:
        raise ValueError("no individual hilt_aggregated_deps imports in the supplied Java tree")

    classes, map_id, _ = read_mapping(mapping)
    if not classes:
        raise ValueError("no class entries in mapping.txt")
    names = set()
    ids = set()
    for _, dex in dex_files(directory):
        names.update(name for name, _ in dex.classes())
        ids.update(dex.marker_ids())
    warnings = []
    check_mapping_id(ids, map_id, warnings)

    with (reports / "usage.txt").open(encoding="utf-8") as lines:
        # Owner headings ending in ':' describe removed members only.
        removed = {line.strip() for line in lines if line.startswith(PREFIX) and ":" not in line}
    literal = {name for name in names if name.startswith(PREFIX)}
    mapped = {old for old, new in classes.items() if old.startswith(PREFIX) and new in names}
    remaining = literal | mapped
    unconfirmed = expected - removed - remaining
    report = dict(
        variant=args.variant,
        tree_sha256=fingerprint(source),
        expected=len(expected),
        confirmed_removed=len((expected & removed) - remaining),
        remaining=sorted(remaining),
        unconfirmed=sorted(unconfirmed),
        other_removals=len(removed - expected),
        warnings=warnings,
    )
    if args.component:
        component = args.component.read_text(encoding="utf-8")
        report["component_sha256"] = fingerprint(component)
        report["component_mentions"] = component.count(PREFIX)
        if PREFIX in component:
            warnings.append("Check references to aggregation metadata in the generated component.")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_inputs(parser)
    parser.add_argument("--tree", required=True, type=Path, help="generated *_ComponentTreeDeps.java")
    parser.add_argument("--component", type=Path, help="generated Dagger component to fingerprint")
    args = parser.parse_args()
    try:
        report = check(args)
    except (OSError, ValueError, IndexError, struct.error) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 1 if report["remaining"] or report["unconfirmed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
