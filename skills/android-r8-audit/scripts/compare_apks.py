#!/usr/bin/env python3
"""Compare local APKs without extracting their contents or executing any app code."""

import argparse
import hashlib
import json
import re
import struct
import subprocess
import zipfile
from pathlib import Path

from r8_artifacts import Dex


def digest(archive, filename):
    value = hashlib.sha256()
    with archive.open(filename) as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def native_methods(dex):
    for owner, offset in dex.classes():
        for is_method, entry, flags in dex.members(offset):
            if is_method and flags & 0x100:  # ACC_NATIVE
                name = dex.string(dex.uint(entry + 4))
                kind = "static" if flags & 0x8 else "instance"
                yield f"{kind} {owner}.{name}{dex.method_descriptor(entry)}"


def resource_names(apk, aapt2):
    command = [aapt2, "dump", "resources", "--no-values", str(apk.resolve())]
    result = subprocess.run(command, stdout=subprocess.PIPE, encoding="utf-8", check=True)
    names = set(re.findall(r"(?m)^[ \t]*resource\s+0x[0-9a-fA-F]+\s+(\S+)", result.stdout))
    if not names:
        raise ValueError(f"{apk.name}: no resource names recognized in aapt2 output")
    return names


def scan(apk, aapt2):
    dex_bytes = 0
    natives, resources, libraries = set(), {}, {}
    with zipfile.ZipFile(apk) as archive:
        entries = archive.namelist()
        if len(set(entries)) != len(entries):
            raise ValueError(f"{apk.name}: duplicate ZIP entries")
        for entry in entries:
            if re.fullmatch(r"classes(?:[1-9][0-9]*)?\.dex", entry):
                dex = Dex(archive.read(entry))
                dex_bytes += len(dex.data)
                natives.update(native_methods(dex))
            elif entry.startswith("res/") and not entry.endswith("/"):
                resources[entry] = digest(archive, entry)
            elif entry.startswith("lib/") and entry.endswith(".so"):
                libraries[entry] = digest(archive, entry)
        if not dex_bytes or "AndroidManifest.xml" not in entries:
            raise ValueError(f"{apk.name}: expected an APK containing DEX and a manifest")
        table = digest(archive, "resources.arsc") if "resources.arsc" in entries else None

    summary = dict(apk_bytes=apk.stat().st_size, dex_bytes=dex_bytes, native_methods=len(natives),
                   res_files=len(resources), libraries=len(libraries), resources_sha256=table)
    groups = dict(jni=dict.fromkeys(natives), res_files=resources, libraries=libraries)
    if aapt2:
        if table is None:
            raise ValueError(f"{apk.name}: no resources.arsc for aapt2")
        names = resource_names(apk, aapt2)
        groups["resource_names"] = dict.fromkeys(names)
        summary["resource_names"] = len(names)
    return summary, groups


def differences(before, after, limit):
    difference = {}
    groups = {
        "removed": before.keys() - after.keys(),
        "added": after.keys() - before.keys(),
        "changed": {key for key in before.keys() & after.keys() if before[key] != after[key]},
    }
    for kind, keys in groups.items():
        difference[kind] = dict(count=len(keys), sample=sorted(keys)[:limit])
    return difference


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--aapt2", help="trusted SDK aapt2 executable to compare resource names")
    parser.add_argument("--limit", type=int, default=10, help="sample size per change category")
    parser.add_argument("--check-jni", action="store_true", help="exit 1 for any JNI signature change")
    args = parser.parse_args()
    if args.limit < 0:
        parser.error("--limit must be non-negative")
    try:
        old, left = scan(args.before, args.aapt2)
        new, right = scan(args.after, args.aapt2)
    except (OSError, ValueError, IndexError, struct.error, zipfile.BadZipFile,
            subprocess.CalledProcessError) as error:
        parser.error(str(error))
    changes = {key: differences(left[key], right[key], args.limit) for key in left}
    delta = {key: new[key] - old[key] for key in ("apk_bytes", "dex_bytes")}
    print(json.dumps(dict(before=old, after=new, delta=delta, changes=changes),
                     indent=2, sort_keys=True))
    return 1 if args.check_jni and left["jni"] != right["jni"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
