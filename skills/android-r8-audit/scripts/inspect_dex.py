#!/usr/bin/env python3
"""Check runtime-visible class annotations and declared member names in optimized DEX."""

import argparse
import json
import struct
from collections import Counter, defaultdict

from r8_artifacts import add_inputs, artifact_paths, check_mapping_id, dex_files, read_mapping


def runtime_annotations(dex, definition):
    directory = dex.uint(definition + 20)
    annotation_set = dex.uint(directory) if directory else 0
    result = set()
    if annotation_set:
        for i in range(dex.uint(annotation_set)):
            offset = dex.uint(annotation_set + 4 + i * 4)
            if dex.data[offset] == 1:  # VISIBILITY_RUNTIME
                index, _ = dex.uleb(offset + 1)
                result.add(dex.class_name(index))
    return result


def declared_members(dex, definition):
    fields, methods, constants = set(), set(), set()
    for is_method, entry, flags in dex.members(definition):
        name = dex.string(dex.uint(entry + 4))
        (methods if is_method else fields).add(name)
        if not is_method and flags & 0x4000:  # ACC_ENUM
            constants.add(name)
    return fields, methods, constants


def inspect(args):
    directory, _, mapping = artifact_paths(args)
    warnings = []
    classes = {}
    if not args.dex_names:
        if not mapping.is_file():
            raise ValueError("mapping.txt unavailable; supply --mapping or use --dex-names")
        classes, map_id, _ = read_mapping(mapping)
        if not classes:
            raise ValueError("no class entries in mapping.txt")

    aliases = Counter(classes.values())
    wanted = defaultdict(list)
    for name in dict.fromkeys(args.classes):
        wanted[classes.get(name, name)].append(name)
    checks = {name: classes.get(name, name) for name in args.annotation}
    markers = set()
    results = {}
    for filename, dex in dex_files(directory):
        markers.update(dex.marker_ids())
        for name, offset in dex.classes():
            if name not in wanted:
                continue
            if name in results:
                raise ValueError(f"duplicate class definition: {name}")
            annotations = runtime_annotations(dex, offset)
            fields, methods, constants = declared_members(dex, offset)
            missing = [original for original, final in checks.items() if final not in annotations]
            errors = []
            if (aliases[name] > 1 or len(wanted[name]) > 1
                    or (aliases[name] and wanted[name][0] not in classes)):
                errors.append("ambiguous mapping target")
            if args.require_original_name and any(old != name for old in wanted[name]):
                errors.append("class name changed")
            if args.enum and not (dex.uint(offset + 4) & 0x4000
                                  and dex.class_name(dex.uint(offset + 8)) == "java.lang.Enum"):
                errors.append("class is not an enum")
            if missing:
                errors.append("missing runtime annotations")
            if not fields.issuperset(args.field):
                errors.append("missing fields")
            if not methods.issuperset(args.method):
                errors.append("missing methods")
            results[name] = dict(
                dex=filename,
                runtime_annotations=sorted(annotations),
                missing_annotations=missing,
                missing_fields=sorted(set(args.field) - fields),
                missing_methods=sorted(set(args.method) - methods),
                errors=errors,
            )
            if args.enum:
                results[name]["enum_fields"] = sorted(constants)

    if not args.dex_names:
        check_mapping_id(markers, map_id, warnings)
    rows = []
    for name, originals in wanted.items():
        result = results.get(name, dict(errors=["class absent from DEX"]))
        for original in originals:
            rows.append(dict(requested=original, dex_name=name, **result))
    return dict(variant=args.variant, checked=len(rows), failed=sum(bool(r["errors"]) for r in rows),
                annotation_names=checks, results=rows, warnings=warnings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_inputs(parser)
    parser.add_argument("--class", dest="classes", action="append", required=True, metavar="NAME",
                        help="binary class name, repeat for each expected class")
    parser.add_argument("--annotation", action="append", default=[], metavar="NAME",
                        help="require this runtime-visible class annotation (repeatable)")
    parser.add_argument("--field", action="append", default=[], metavar="NAME",
                        help="require a declared field with this final name (repeatable)")
    parser.add_argument("--method", action="append", default=[], metavar="NAME",
                        help="require a declared method with this final name (repeatable)")
    parser.add_argument("--require-original-name", action="store_true",
                        help="fail if a requested class changed name in the mapping")
    parser.add_argument("--enum", action="store_true",
                        help="require enum classes and list their final enum field names")
    parser.add_argument("--dex-names", action="store_true",
                        help="use literal DEX names for classes and annotations, skip mapping")
    args = parser.parse_args()
    if args.dex_names and args.require_original_name:
        parser.error("--require-original-name requires a mapping")
    if args.dex_names and args.mapping:
        parser.error("--dex-names cannot be combined with --mapping")
    try:
        report = inspect(args)
    except (OSError, ValueError, IndexError, struct.error) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
