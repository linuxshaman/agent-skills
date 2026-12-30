#!/usr/bin/env python3
"""Find AndroidX @Keep in pre-R8 JVM classes and report simple whole-class rule overlaps."""

import argparse
import json
import re
import zipfile
from collections import Counter
from pathlib import Path

from measure import directives


KEEP = b"Landroidx/annotation/Keep;"
SERIALIZED_NAME = b"Lcom/google/gson/annotations/SerializedName;"
MARKER = "# The proguard configuration file for the following section is "


class ClassFile:
    """Read declaration annotations without loading or executing project classes."""

    def __init__(self, data):
        self.data = data
        self.pos = 0
        self.pool = {}

    def number(self, size=2):
        pos = self.pos
        self.pos += size
        if self.pos > len(self.data):
            raise ValueError("truncated class file")
        return int.from_bytes(self.data[pos:self.pos], "big")

    def utf(self, index):
        raw = self.pool[index].replace(b"\xc0\x80", b"\0")
        return raw.decode("utf-8", "surrogatepass")

    def constant_pool(self):
        if self.number(4) != 0xCAFEBABE:
            raise ValueError("invalid class header")
        self.pos += 4
        count = self.number()
        index = 1
        widths = {3: 4, 4: 4, 5: 8, 6: 8, 8: 2, 9: 4, 10: 4, 11: 4, 12: 4,
                  15: 3, 16: 2, 17: 4, 18: 4, 19: 2, 20: 2}
        while index < count:
            tag = self.number(1)
            if tag == 1:
                length = self.number()
                self.pool[index] = self.data[self.pos:self.pos + length]
                self.pos += length
            elif tag == 7:
                self.pool[index] = self.number()
            elif tag in widths:
                self.pos += widths[tag]
            else:
                raise ValueError(f"unknown constant pool tag {tag}")
            index += 2 if tag in (5, 6) else 1

    def skip_value(self):
        tag = chr(self.number(1))
        if tag == "@":
            self.annotation()
        elif tag == "[":
            for _ in range(self.number()):
                self.skip_value()
        elif tag == "e":
            self.pos += 4
        elif tag in "BCDFIJSZsc":
            self.pos += 2
        else:
            raise ValueError(f"unknown annotation tag {tag}")

    def annotation(self):
        descriptor = self.pool[self.number()]
        for _ in range(self.number()):
            self.pos += 2
            self.skip_value()
        return descriptor

    def annotations(self):
        found = set()
        for _ in range(self.number()):
            name = self.pool[self.number()]
            size = self.number(4)
            end = self.pos + size
            if end > len(self.data):
                raise ValueError("truncated attribute")
            if name in (b"RuntimeVisibleAnnotations", b"RuntimeInvisibleAnnotations"):
                for _ in range(self.number()):
                    found.add(self.annotation())
                if self.pos != end:
                    raise ValueError("incorrect annotation attribute length")
            self.pos = end
        return found

    def inspect(self, *, include_constructors=False):
        self.constant_pool()
        access = self.number()
        owner = self.utf(self.pool[self.number()])
        self.pos += 2
        interfaces = self.number()
        self.pos += 2 * interfaces
        members = []
        constructors = []
        counts = {}
        eligible = named = 0
        for kind in ("fields", "methods"):
            counts[kind] = self.number()
            for _ in range(counts[kind]):
                flags = self.number()
                name, descriptor = self.number(), self.number()
                annotations = self.annotations()
                if include_constructors and kind == "methods" and self.pool[name] == b"<init>":
                    constructors.append(self.utf(descriptor))
                if kind == "fields" and not flags & 0x1088:  # static, transient, synthetic
                    eligible += 1
                    named += int(SERIALIZED_NAME in annotations)
                if KEEP in annotations:
                    members.append([kind[:-1], self.utf(name), self.utf(descriptor)])
        whole = KEEP in self.annotations()
        if whole or members or include_constructors:
            result = dict(name=owner.replace("/", "."), class_keep=whole,
                          annotated_members=members, declared=counts,
                          gson_fields=dict(considered=eligible, serialized_name=named))
            if include_constructors:
                result.update(constructors=constructors, access=access)
            return result


def entries(path):
    if not path.exists():
        raise ValueError(f"no such input: {path}")
    found = False
    files = sorted(path.rglob("*")) if path.is_dir() else [path]
    for item in files:
        if item.suffix == ".class":
            found = True
            yield str(item), item.read_bytes()
        elif item.suffix == ".jar":
            with zipfile.ZipFile(item) as archive:
                for name in archive.namelist():
                    if name.endswith(".class") and not name.startswith("META-INF/"):
                        found = True
                        yield f"{item}!{name}", archive.read(name)
    if not found:
        raise ValueError(f"no .class files in {path}")


def sources(config, root):
    source = "(unattributed)"
    body = []
    for line in config.splitlines():
        if line.startswith((MARKER, "# End of content")):
            if body:
                yield source, directives("\n".join(body))
            source = "(unattributed)"
            if line.startswith(MARKER):
                source = line[len(MARKER):].partition(" (extracted file: ")[0]
                source = source.replace("\\", "/").removeprefix(root.as_posix() + "/")
            body = []
        else:
            body.append(line)
    if body:
        yield source, directives("\n".join(body))


def class_pattern(spec):
    """A standalone star matches any class. Inside a package it stops at a dot."""
    if spec == "*":
        return re.compile(".*")
    return re.compile(re.escape(spec).replace(r"\*\*", ".*").replace(r"\*", "[^.]*"))


def whole_class_rules(config, root):
    """Limit matches to unconditional, unmodified, positive class specifications."""
    patterns, owners = [], []
    for source, rules in sources(config, root):
        for i, rule in enumerate(rules):
            if i and rules[i - 1].startswith("-if "):
                continue
            compact = re.sub(r"\s+", "", rule)
            if compact == "-keep@androidx.annotation.Keepclass*{*;}":
                owners.append(source)
            match = re.fullmatch(r"-keep class ([\w.$*, ]+?)\s*\{\s*\*\s*;\s*\}", rule)
            if not match:
                continue
            for spec in match[1].split(","):
                spec = spec.strip()
                if not spec or " " in spec or "***" in spec:
                    continue
                patterns.append((class_pattern(spec), source, spec))
    return patterns, owners


def inputs(args, config, warnings):
    if args.app_input or args.library_input:
        for kind, paths in (("app", args.app_input), ("library", args.library_input)):
            for path in paths:
                yield kind, str(path), path
        return

    base = args.build_dir / "intermediates/classes" / args.variant
    transforms = sorted(base.glob("transform*ClassesWithAsm"))
    if len(transforms) != 1:
        warnings.append("App class tree unavailable or ambiguous. Supply explicit inputs.")
    else:
        yield "app", str(args.build_dir.parent), transforms[0]

    libs = set()
    for line in config.splitlines():
        if not line.startswith(MARKER):
            continue
        path = line[len(MARKER):].replace("\\", "/")
        build, sep, rest = path.partition("/intermediates/consumer_proguard_dir/")
        if not sep:
            continue
        variant = rest.split("/")[0]
        if not re.fullmatch(r"[\w.-]+", variant) or variant in (".", ".."):
            warnings.append("Unrecognized library variant in configuration.")
            continue
        libs.add((Path(build).resolve(), variant))
    if not libs:
        warnings.append("No local library variant markers found. Check library coverage.")
    root = Path.cwd().resolve()
    for build, variant in sorted(libs):
        if not build.is_relative_to(root):
            warnings.append(f"Skipped library outside working directory: {build}")
            continue
        module = str(build.parent.relative_to(root))
        jars = list((build / "intermediates/runtime_library_classes_jar" / variant).glob("*/*.jar"))
        if len(jars) != 1:
            warnings.append(f"{module} ({variant}): expected one runtime classes JAR.")
            continue
        yield "library", module, jars[0]


def audit(args):
    path = args.config or args.build_dir / "outputs/mapping" / args.variant / "configuration.txt"
    config = path.read_text(encoding="utf-8")
    patterns, owners = whole_class_rules(config, Path.cwd().resolve())
    warnings, results, overlaps = [], [], []
    scanned, classes, members = Counter(), Counter(), Counter()
    seen = {}
    for kind, module, path in inputs(args, config, warnings):
        for origin, data in entries(path):
            if KEEP not in data:
                continue
            try:
                item = ClassFile(data).inspect()
            except (IndexError, KeyError, ValueError, TypeError, RecursionError) as err:
                raise ValueError(f"{origin}: malformed class ({err})") from err
            if not item:
                continue
            name = item["name"]
            if name in seen:
                raise ValueError(f"duplicate annotated class {name} in {origin} and {seen[name]}")
            seen[name] = origin
            item.update(kind=kind, module=module)
            results.append(item)
            classes[kind] += int(item["class_keep"])
            members[kind] += len(item["annotated_members"])
            for regex, source, spec in patterns:
                if regex.fullmatch(name):
                    overlaps.append(dict(name=name, module=module, source=source, pattern=spec,
                                         match="wildcard" if "*" in spec else "exact"))
        scanned[kind] += 1
    if not scanned:
        raise ValueError("no inputs found, supply --app-input or --library-input")
    if not owners and any(classes.values()):
        warnings.append("No standard whole-class AndroidX @Keep rule detected. Inspect the config.")
    ranked = sorted((r for r in results if r["class_keep"]),
                    key=lambda r: (-sum(r["declared"].values()), r["name"]))
    report = dict(variant=args.variant, inputs=dict(scanned), class_annotations=dict(classes),
                  member_annotations=dict(members), annotation_rule_sources=owners,
                  largest_class_keeps=[dict(name=r["name"], module=r["module"],
                                            gson_fields=r["gson_fields"], **r["declared"])
                                       for r in ranked[:10]],
                  whole_class_overlaps=overlaps, warnings=warnings)
    if args.list:
        report["results"] = sorted(results, key=lambda x: (x["module"], x["name"]))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build_dir", type=Path)
    parser.add_argument("variant")
    parser.add_argument("--config", type=Path, help="override the merged configuration.txt")
    for kind in ("app", "library"):
        parser.add_argument(f"--{kind}-input", action="append", default=[], type=Path,
                            help=f"pre-R8 {kind} classes directory, JAR or class (repeatable). "
                                 "Any explicit input disables automatic discovery.")
    parser.add_argument("--list", action="store_true", help="include per-class annotation details")
    try:
        report = audit(parser.parse_args())
    except (OSError, ValueError, zipfile.BadZipFile) as err:
        parser.error(str(err))
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
