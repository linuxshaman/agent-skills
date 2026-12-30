#!/usr/bin/env python3
"""Measure a single R8 output from a local Android build. Python 3.9+, stdlib only."""

import argparse
import json
import re
import struct
from collections import Counter
from pathlib import Path

from r8_artifacts import add_inputs, artifact_paths, check_mapping_id, dex_files, read_mapping


def dex_metrics(directory):
    files = []
    names = set()
    marker_ids = set()
    for filename, dex in dex_files(directory):
        before = len(names)
        names.update(name for name, _ in dex.classes())
        count = len(dex.definitions)
        if len(names) - before != count:
            raise ValueError(f"{filename}: duplicate class definitions in DEX inputs")
        files.append(dict(file=filename, bytes=len(dex.data), classes=count))
        marker_ids.update(dex.marker_ids())

    size = sum(f["bytes"] for f in files)
    summary = dict(files=files, bytes=size, mib=round(size / 2**20, 2), classes=len(names))
    return summary, names, marker_ids


def mapping_metrics(path, names, marker_ids, packages, warnings):
    classes, map_id, version = read_mapping(path)
    if not classes:
        warnings.append("No class entries found in mapping.txt.")
        return None
    check_mapping_id(marker_ids, map_id, warnings)
    changed = {old: new for old, new in classes.items()
               if old != new and (not packages or old.startswith(packages))}
    present = {old: new for old, new in changed.items() if new in names}
    return dict(
        compiler_version=version,
        changed_entries=len(changed),
        changed_without_external_synthetic=sum("$$ExternalSynthetic" not in n for n in changed),
        missing_targets=len(changed) - len(present),
        renamed_in_dex=len(present),
        renamed_in_dex_without_external_synthetic=sum(
            "$$ExternalSynthetic" not in n for n in present
        ),
        distinct_renamed_targets=len(set(present.values())),
    )


def seed_metrics(path, names, packages, prefixes):
    classes = set()
    members = Counter()
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            owner, sep, _ = line.strip().partition(":")
            if sep:
                members[owner] += 1
            elif owner:
                classes.add(owner)
    same = len(classes & names)
    counts = {}
    for prefix in prefixes:
        counts[prefix] = dict(
            classes=sum(c.startswith(prefix) for c in classes),
            members=sum(n for c, n in members.items() if c.startswith(prefix)),
        )
    return dict(
        classes=len(classes),
        scoped_classes=sum(c.startswith(packages) for c in classes) if packages else len(classes),
        exact_names_in_dex=same,
        percent_of_dex=round(100 * same / len(names), 2) if names else None,
        by_prefix=counts,
    )


def directives(text):
    """Normalize directive text for counting. This is not a ProGuard parser."""
    body = re.sub(r"#[^\n]*", "", text)
    return [" ".join(rule.split()) for rule in re.split(r"(?m)^[ \t]*(?=-)", body)
            if rule.strip().startswith("-")]


def config_metrics(path, prefixes, warnings):
    text = path.read_text(encoding="utf-8")
    sections = text.split("# The proguard configuration file for the following section is ")[1:]
    if not sections:
        warnings.append("No AGP source markers. Consumer rule counts unavailable.")
        return None
    groups = []
    sources = {prefix: Counter() for prefix in prefixes}
    root = Path.cwd().as_posix().rstrip("/") + "/"
    for section in sections:
        source, _, body = section.partition("\n")
        source = source.replace("\\", "/").partition(" (extracted file: ")[0]
        is_local = "/intermediates/consumer_proguard_dir/" in source
        if not is_local and not prefixes:
            continue
        rules = directives(body.split("# End of content", 1)[0])
        if is_local:
            groups.append(rules)
        for prefix, owners in sources.items():
            hits = sum(rule.startswith(prefix) for rule in rules)
            if hits:
                owners[source.removeprefix(root)] += hits
    local = [r for group in groups for r in group]
    all_rules = directives(text) if prefixes else []
    counts = {}
    for prefix in prefixes:
        counts[prefix] = dict(
            local=sum(r.startswith(prefix) for r in local),
            merged=sum(r.startswith(prefix) for r in all_rules),
            sources=dict(sources[prefix]),
        )
    return dict(
        by_prefix=counts,
        local_sections=len(groups),
        nonempty_sections=sum(bool(group) for group in groups),
        local_directives=len(local),
        distinct_local_directives=len(set(local)),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_inputs(parser)
    parser.add_argument("--package", action="append", default=[], metavar="NAME",
                        help="scope mapping and scoped seed counts to a package (repeatable)")
    parser.add_argument("--seed-prefix", action="append", default=[], metavar="PREFIX",
                        help="count seed classes and members by literal prefix (repeatable)")
    parser.add_argument("--class-suffix", action="append", default=[], metavar="SUFFIX",
                        help="count scoped final DEX names with this suffix (repeatable)")
    parser.add_argument("--rule-prefix", action="append", default=[], metavar="TEXT",
                        help="count normalized directives by literal prefix (repeatable)")
    args = parser.parse_args()
    try:
        dex, reports, mapping = artifact_paths(args)
    except ValueError as error:
        parser.error(str(error))
    packages = tuple(dict.fromkeys(p.rstrip(".") + "." for p in args.package))
    if "." in packages:
        parser.error("package must not be empty")
    seeds, config = reports / "seeds.txt", reports / "configuration.txt"
    warnings = []
    for path in (mapping, seeds, config):
        if not path.is_file():
            warnings.append(f"{path.name} unavailable. Related metrics omitted.")

    try:
        summary, names, ids = dex_metrics(dex)
        if args.class_suffix:
            summary["scoped_final_names_by_suffix"] = {
                suffix: sum(n.endswith(suffix) and (not packages or n.startswith(packages))
                            for n in names)
                for suffix in args.class_suffix
            }
        result = dict(variant=args.variant, packages=list(packages), dex=summary, warnings=warnings)
        if mapping.is_file():
            result["mapping"] = mapping_metrics(mapping, names, ids, packages, warnings)
        if seeds.is_file():
            result["seeds"] = seed_metrics(seeds, names, packages, args.seed_prefix)
        if config.is_file():
            result["consumer_rules"] = config_metrics(config, args.rule_prefix, warnings)
    except (OSError, ValueError, IndexError, struct.error) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
