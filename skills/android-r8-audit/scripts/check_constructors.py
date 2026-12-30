#!/usr/bin/env python3
"""Compare constructors of concrete JVM input classes and their optimized DEX targets."""

import argparse
import json
import struct
import zipfile
from collections import Counter
from pathlib import Path

from check_keep import ClassFile, SERIALIZED_NAME, entries
from r8_artifacts import add_inputs, artifact_paths, check_mapping_id, dex_files, read_mapping


def select(args):
    chosen = {}
    requested = set(args.classes)
    prefixes = tuple(p.rstrip(".") + "." for p in args.package)
    if "." in prefixes:
        raise ValueError("empty package")
    for path in args.input:
        for origin, data in entries(path):
            if not requested and SERIALIZED_NAME not in data:
                continue
            row = ClassFile(data).inspect(include_constructors=True)
            name = row["name"]
            if requested:
                if name not in requested:
                    continue
            elif (prefixes and not name.startswith(prefixes)
                  or not row["gson_fields"]["serialized_name"]):
                continue
            if row["access"] & 0x4600:  # enum, abstract class or interface
                if requested:
                    raise ValueError(f"{name} is not a concrete non-enum class")
                continue
            if name in chosen:
                raise ValueError(f"duplicate input class {name} in {origin}")
            chosen[name] = row
    if requested.difference(chosen):
        raise ValueError(f"missing input classes: {sorted(requested.difference(chosen))}")
    unmatched = {p[:-1] for p in prefixes if not any(n.startswith(p) for n in chosen)}
    if unmatched:
        raise ValueError(f"no matching Gson models in packages: {sorted(unmatched)}")
    if not chosen:
        raise ValueError("no matching input classes")
    return chosen


def describe(constructors):
    return dict(count=len(constructors), no_arg="()V" in constructors)


def classify(before, after):
    if after is None:
        return "absent"
    if after["ambiguous"]:
        return "ambiguous"
    if after["abstract"]:
        return "became_abstract"
    if before["no_arg"]:
        return "no_arg_retained" if after["no_arg"] else "no_arg_lost"
    if after["no_arg"]:
        return "no_arg_introduced"
    if not before["count"]:
        return "no_constructor_in_input"
    return "parameterized_input" if after["count"] else "all_parameterized_removed"


def check(args):
    original = select(args)
    directory, reports, mapping = artifact_paths(args)
    classes, map_id, _ = read_mapping(mapping)
    if not classes:
        raise ValueError("empty mapping")
    aliases = Counter(classes.values())
    targets = {name: classes.get(name, name) for name in original}
    wanted = Counter(targets.values())
    found, markers, warnings = {}, set(), []
    for _, dex in dex_files(directory):
        markers.update(dex.marker_ids())
        for name, offset in dex.classes():
            if name not in wanted:
                continue
            if name in found:
                raise ValueError(f"duplicate DEX class {name}")
            ctors = [dex.method_descriptor(entry)
                     for method, entry, _ in dex.members(offset)
                     if method and dex.string(dex.uint(entry + 4)) == "<init>"]
            found[name] = dict(**describe(ctors), abstract=bool(dex.uint(offset + 4) & 0x600),
                               ambiguous=aliases[name] > 1 or wanted[name] > 1
                               or (aliases[name] > 0 and name in original and name not in classes))
    check_mapping_id(markers, map_id, warnings)
    removed = set()
    usage = reports / "usage.txt"
    if usage.is_file():
        with usage.open(encoding="utf-8") as lines:
            removed = {line.strip() for line in lines if line.strip() in original}
    else:
        warnings.append("usage.txt missing, cannot confirm whole-class removals.")
    rows = []
    for name in sorted(original):
        before = describe(original[name]["constructors"])
        after = found.get(targets[name])
        status = classify(before, after)
        rows.append(dict(name=name, dex_name=targets[name], before=before, after=after,
                         status=status, listed_in_usage=name in removed,
                         class_keep=original[name]["class_keep"]))
    summary = dict(variant=args.variant, checked=len(rows), warnings=warnings,
                   counts=dict(Counter(r["status"] for r in rows)))
    if args.list:
        summary["results"] = rows
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_inputs(parser)
    parser.add_argument("--input", type=Path, action="append", required=True,
                        help="pre-R8 JAR, .class or directory, each with classes (repeatable)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--class", dest="classes", action="append", default=[],
                       help="select original binary names instead of Gson discovery")
    group.add_argument("--package", action="append", default=[],
                       help="each package must match a concrete model with @SerializedName fields")
    parser.add_argument("--list", action="store_true", help="show per-class results")
    try:
        report = check(parser.parse_args())
    except (OSError, ValueError, KeyError, IndexError, struct.error, zipfile.BadZipFile) as err:
        parser.error(str(err))
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
