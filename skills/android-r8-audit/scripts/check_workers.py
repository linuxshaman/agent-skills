#!/usr/bin/env python3
"""Check expected WorkManager binary names, DEX ancestry and generated Hilt map keys."""

import argparse
import json
import re
import struct
from collections import Counter
from pathlib import Path

from r8_artifacts import add_inputs, artifact_paths, check_mapping_id, dex_files, read_mapping


BASE = "androidx.work.ListenableWorker"
JAVA_LITERAL_OR_COMMENT = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/', re.S)
MAP_CALL = re.compile(
    r"\b(?:put|singletonMap|(?P<multi>(?:ImmutableMap|Map)\s*\.\s*(?:<[^();]*>\s*)?of))\s*\("
)
KEY = re.compile(r'"([\w.$]+)"')
DELIMITER = re.compile(r"[(),<\[\]]|(?<!-)>")


def map_keys(body):
    """Read direct key arguments, skipping nested calls and provider expressions."""
    cursor = 0
    while call := MAP_CALL.search(body, cursor):
        cursor = start = call.end()
        depth = index = 0
        for delimiter in DELIMITER.finditer(body, start):
            pos = delimiter.start()
            char = delimiter[0]
            if char == ")" and depth == 0:
                cursor = pos + 1
                break
            if char in "(<[":
                depth += 1
            elif char in ")>]":
                depth -= 1
            elif depth == 0:
                if index == 0 or (call["multi"] and index % 2 == 0):
                    key = KEY.fullmatch(body[start:pos].strip())
                    if key:
                        yield key[1]
                index += 1
                start = pos + 1
        else:
            return


def generated_keys(paths):
    """Recognize literal Java map entries in Dagger worker factory bindings."""
    keys = set()
    for path in paths:
        code = path.read_text(encoding="utf-8")
        code = JAVA_LITERAL_OR_COMMENT.sub(
            lambda m: m[0] if KEY.fullmatch(m[0]) else '""' if m[0].startswith('"') else " ",
            code,
        )
        # Restrict the search to methods that reference worker factory bindings.
        for block in re.finditer(r"(?<![^;{}])([^;{}]*)\{([^{}]*)\}", code):
            if "WorkerAssistedFactory" not in block[0]:
                continue
            keys.update(map_keys(block[2]))
    return keys


def audit(args):
    dex_dir, _, mapping = artifact_paths(args)
    classes, map_id, _ = read_mapping(mapping)
    if not classes:
        raise ValueError("no class entries in mapping.txt")
    old = {}
    if args.previous_mapping:
        old, _, _ = read_mapping(args.previous_mapping)
        if not old:
            raise ValueError("no class entries in previous mapping")
    names = sorted(set(args.classes + args.hilt + args.default))
    aliases = Counter(classes.values())
    targets = {name: classes.get(name, name) for name in names}
    previous = {name: old.get(name, name) for name in names}
    keys = generated_keys(args.component)
    params = classes.get("androidx.work.WorkerParameters", "androidx.work.WorkerParameters")
    signature = "(Landroid/content/Context;L" + params.replace(".", "/") + ";)V"
    defaults = {targets[name] for name in args.default}
    public_constructors = set()
    parents, flags = {}, {}
    markers, warnings = set(), []
    for filename, dex in dex_files(dex_dir):
        markers.update(dex.marker_ids())
        for name, offset in dex.classes():
            if name in parents:
                raise ValueError(f"{filename}: duplicate class {name}")
            index = dex.uint(offset + 8)
            parents[name] = dex.class_name(index) if index != 0xffffffff else None
            flags[name] = dex.uint(offset + 4)
            if name in defaults:
                for method, entry, access in dex.members(offset):
                    if (method and access & 1 and dex.string(dex.uint(entry + 4)) == "<init>"
                            and dex.method_descriptor(entry) == signature):
                        public_constructors.add(name)
    check_mapping_id(markers, map_id, warnings)
    base = classes.get(BASE, BASE)
    if args.hilt and not keys:
        warnings.append("No recognized Hilt key literals. Verify the generated component format.")
    rows = []
    for name in names:
        target = targets[name]
        errors = []
        if target not in parents:
            errors.append("missing DEX class")
        else:
            if aliases[target] > 1 or (aliases[target] and name not in classes):
                errors.append("ambiguous mapping target")
            if flags[target] & 0x600:
                errors.append("abstract class or interface")
            current, seen = parents[target], set()
            while current and current != base and current not in seen:
                seen.add(current)
                current = parents.get(current)
            if current != base:
                errors.append("ListenableWorker ancestry not confirmed")
        if previous[name] != target:
            errors.append("previous worker name differs from DEX name")
        row = dict(original=name, expected_stored_name=previous[name], dex_name=target,
                   errors=errors)
        if name in args.default:
            row["public_default_constructor"] = target in public_constructors
            if not row["public_default_constructor"]:
                errors.append("missing public (Context, WorkerParameters) constructor")
        if name in args.hilt:
            row["generated_key"] = target in keys
            if not row["generated_key"]:
                errors.append("matching generated Hilt key not confirmed")
        rows.append(row)
    return dict(variant=args.variant, checked=len(rows), results=rows, warnings=warnings,
                failed=sum(bool(row["errors"]) for row in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_inputs(parser)
    parser.add_argument("--class", dest="classes", default=[], action="append",
                        help="expected concrete worker, original binary name (repeatable)")
    parser.add_argument("--default-class", dest="default", default=[], action="append",
                        help="also require a public (Context, WorkerParameters) constructor")
    parser.add_argument("--hilt-class", dest="hilt", default=[], action="append",
                        help="also require the generated Hilt map key (repeatable)")
    parser.add_argument("--component", type=Path, action="append", default=[],
                        help="generated Dagger component Java source (repeatable)")
    parser.add_argument("--previous-mapping", type=Path,
                        help="use previous build's final names as the expected stored names")
    args = parser.parse_args()
    if not (args.classes or args.hilt or args.default):
        parser.error("supply --class, --default-class or --hilt-class")
    if set(args.hilt).intersection(args.default):
        parser.error("choose one factory type per worker")
    if bool(args.component) != bool(args.hilt):
        parser.error("use --component and --hilt-class together")
    try:
        report = audit(args)
    except (OSError, ValueError, IndexError, struct.error) as err:
        parser.error(str(err))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
