#!/usr/bin/env python3
"""Identify merged rules that may mask enum field renaming in a consuming app."""

import argparse
import json
import re
from pathlib import Path

from check_keep import MARKER, class_pattern, sources


RULE = re.compile(
    r"-(keep|keepclassmembers|keepnames|keepclassmembernames)((?:,\w+)*) "
    r"(?:enum|class) ([\w.$*]+)(?: extends java\.lang\.Enum)?\s*\{(.*)\}"
)
FIELD = re.compile(
    r"(?:@([\w.$]+)\s+)?(?:public\s+)?(?:static\s+)?(?:final\s+)?"
    r"(?:\*|<fields>|\*{2,3}\s+\*)"
)


def classify(source):
    if source == "(unattributed)":
        return "unknown"
    if source.startswith("Android Gradle plugin "):
        return "agp"
    if re.match(r"^[\w.-]+:[\w.-]+:", source):
        return "dependency"
    return "file"


def inspect(config, names, annotations):
    warnings, hits = [], []
    if MARKER not in config:
        warnings.append("No AGP source markers. Cannot identify the contributing dependencies.")
    for source, rules in sources(config, Path.cwd().resolve()):
        for index, rule in enumerate(rules):
            if index and rules[index - 1].startswith("-if "):
                continue
            match = RULE.fullmatch(rule)
            if not match:
                continue
            option, modifiers, pattern, body = match.groups()
            if "allowobfuscation" in modifiers.split(",") or "***" in pattern:
                continue
            regex = class_pattern(pattern)
            applies = sorted(n for n in set(names) if regex.fullmatch(n))
            if not applies:
                continue
            fields = [m[1] for item in body.split(";") if (m := FIELD.fullmatch(item.strip()))
                      and (m[1] is None or m[1] in annotations)]
            if not fields:
                continue
            hits.append(dict(source=source, kind=classify(source), pattern=pattern,
                             classes=applies, all_fields=None in fields,
                             annotations=sorted(set(fields) - {None}),
                             permits_shrinking=option.endswith("names") or
                             "allowshrinking" in modifiers.split(","), rule=rule))
    candidates = sorted({n for hit in hits if hit["kind"] == "dependency" for n in hit["classes"]})
    return dict(possible_dependency_masking=candidates, field_annotations=sorted(annotations),
                rules=hits, warnings=warnings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("configuration", type=Path, help="AGP merged configuration.txt")
    parser.add_argument("--class", dest="classes", action="append", required=True,
                        help="original enum binary name, repeatable")
    parser.add_argument("--field-annotation", action="append", metavar="NAME",
                        help="consider rules for this annotation (repeatable, default Gson SerializedName)")
    args = parser.parse_args()
    try:
        selected = set(args.field_annotation or ["com.google.gson.annotations.SerializedName"])
        report = inspect(args.configuration.read_text(encoding="utf-8"), args.classes, selected)
    except (OSError, ValueError) as err:
        parser.error(str(err))
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
