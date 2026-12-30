#!/usr/bin/env python3
"""Validate Android library consumer rules using a trusted local R8 distribution."""

import argparse
import json
import os
import subprocess
import zipfile
from collections import Counter
from pathlib import Path

from r8_artifacts import add_r8_tool, builder_jar


def raise_error(error):
    raise error


def discover(inputs):
    skipped = {".git", ".gradle", ".idea", ".kotlin", "build", "build-cache", "node_modules"}
    files = set()
    for path in inputs:
        if path.is_file():
            files.add(path.resolve())
        elif path.is_dir():
            for folder, dirs, names in os.walk(path, onerror=raise_error):
                dirs[:] = [name for name in dirs if name not in skipped]
                if "consumer-rules.pro" in names:
                    files.add((Path(folder) / "consumer-rules.pro").resolve())
        else:
            raise ValueError(f"no such input: {path}")
    if not files:
        raise ValueError("no consumer-rules.pro found; pass custom consumer files explicitly")
    return sorted(files)


def validate(java, jar, files):
    with zipfile.ZipFile(jar) as archive:
        if "com/android/tools/r8/processkeeprules/ProcessKeepRules.class" not in archive.namelist():
            raise ValueError("JAR lacks the R8 consumer rule validator")
    bridge = Path(__file__).with_name("ConsumerRules.java")
    command = [java, "-Dfile.encoding=UTF-8", "-cp", str(jar), str(bridge)]
    result = subprocess.run(command + [str(p) for p in files], stdout=subprocess.PIPE,
                            encoding="utf-8")
    if result.returncode:
        raise ValueError("cannot run validator; check JDK, R8 API and diagnostics above")
    version, *lines = result.stdout.splitlines()
    failures = set()
    diagnostics = []
    counts = Counter()
    for entry in lines:
        index, level, line, message = entry.split("\t", 3)
        path = files[int(index)]
        if level == "error":
            failures.add(path)
        counts[level] += 1
        name = path.relative_to(Path.cwd()) if path.is_relative_to(Path.cwd()) else path
        diagnostics.append(dict(file=str(name), level=level, line=int(line) or None,
                                message=message))
    return dict(r8_version=version, checked=len(files), failed=len(failures),
                errors=counts["error"], warnings=counts["warning"], diagnostics=diagnostics)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+",
                        help="source directories or explicit consumer rule files")
    add_r8_tool(parser)
    args = parser.parse_args()
    try:
        jar = args.r8_jar or builder_jar(args.agp_version)
        report = validate(args.java, jar.resolve(), discover(args.paths))
    except (OSError, ValueError, IndexError, zipfile.BadZipFile) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
