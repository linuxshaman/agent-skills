#!/usr/bin/env python3
"""Check CREATOR declarations on concrete Parcelable classes in minified DEX."""

import argparse
import json
import struct
from collections import defaultdict
from functools import lru_cache

from r8_artifacts import add_inputs, artifact_paths, check_mapping_id, dex_files, read_mapping


def parents(dex, offset):
    parent = dex.uint(offset + 8)
    if parent != 0xffffffff:
        yield dex.class_name(parent)
    interfaces = dex.uint(offset + 12)
    if interfaces:
        for i in range(dex.uint(interfaces)):
            index = struct.unpack_from("<H", dex.data, interfaces + 4 + 2 * i)[0]
            yield dex.class_name(index)


def creator_field(dex, offset):
    for method, entry, flags in dex.members(offset):
        if not method and dex.string(dex.uint(entry + 4)) == "CREATOR":
            index = struct.unpack_from("<H", dex.data, entry + 2)[0]
            return flags, dex.string(dex.uint(dex.types[index]))
    return None


def inspect(args):
    directory, _, mapping = artifact_paths(args)
    classes, map_id, _ = read_mapping(mapping)
    if not classes:
        raise ValueError("no class entries in mapping.txt")
    originals = defaultdict(list)
    for original, final in classes.items():
        originals[final].append(original)

    requested = set(args.classes)
    prefixes = tuple(p.rstrip(".") + "." for p in args.package)
    if "." in prefixes:
        raise ValueError("empty package")
    hierarchy = {}
    candidates = {}
    markers = set()
    for filename, dex in dex_files(directory):
        markers.update(dex.marker_ids())
        for final, offset in dex.classes():
            if final in hierarchy:
                raise ValueError(f"{filename}: duplicate DEX class {final}")
            hierarchy[final] = tuple(parents(dex, offset))
            if dex.uint(offset + 4) & 0x600:  # interface or abstract
                continue
            for name in originals.get(final, [final]):
                if name in requested or name.startswith(prefixes):
                    candidates[name] = (final, creator_field(dex, offset))

    warnings = []
    check_mapping_id(markers, map_id, warnings)

    @lru_cache(None)
    def inherits(name, target):
        return name == target or any(inherits(p, target) for p in hierarchy.get(name, ()))

    checked, renamed, failures = [], [], {}
    for name, (final, field) in sorted(candidates.items()):
        if not inherits(final, "android.os.Parcelable"):
            continue
        checked.append(name)
        errors = []
        if len(originals[final]) > 1:
            errors.append("ambiguous mapping target")
        if final != name:
            renamed.append(name)
            if args.require_original_name:
                errors.append("class name changed")
        if field is None:
            errors.append("missing declared CREATOR")
        else:
            flags, descriptor = field
            if flags & 0x19 != 0x19:
                errors.append("CREATOR must be public static final")
            field_type = descriptor[1:-1].replace("/", ".") if descriptor.startswith("L") else ""
            if not (inherits(field_type, "android.os.Parcelable$Creator") or
                    inherits(field_type, "android.os.Parcelable$ClassLoaderCreator")):
                errors.append("unverified CREATOR type: " + descriptor)
        if errors:
            failures[name] = errors
    for name in sorted(requested.difference(checked)):
        failures[name] = ["not found as a concrete Parcelable in the DEX hierarchy"]
    unmatched = {p[:-1] for p in prefixes if not any(n.startswith(p) for n in checked)}
    if unmatched:
        raise ValueError(f"no concrete Parcelables in packages: {sorted(unmatched)}")
    report = dict(variant=args.variant, checked=len(checked), renamed=len(renamed),
                  failed=len(failures), failures=failures, warnings=warnings)
    if args.list:
        report["names"] = checked
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_inputs(parser)
    parser.add_argument("--package", action="append", default=[],
                        help="each original package must match a concrete Parcelable (repeatable)")
    parser.add_argument("--class", dest="classes", action="append", default=[], metavar="CLASS",
                        help="require a specific concrete Parcelable, repeatable")
    parser.add_argument("--require-original-name", action="store_true",
                        help="flag renamed types when the reader expects stable binary names")
    parser.add_argument("--list", action="store_true", help="include original names for comparison")
    args = parser.parse_args()
    if not args.package and not args.classes:
        parser.error("specify --package or --class")
    try:
        result = inspect(args)
    except (OSError, ValueError, IndexError, struct.error, RecursionError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, sort_keys=True))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
