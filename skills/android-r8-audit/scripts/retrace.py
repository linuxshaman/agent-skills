#!/usr/bin/env python3
"""Run the selected local R8 Retrace on a matching build. Read a trace from stdin or a file."""

import argparse
import struct
import subprocess
import sys
from pathlib import Path

from r8_artifacts import (
    add_inputs, add_r8_tool, artifact_paths, builder_jar, check_mapping_id, dex_files, mapping_id,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_inputs(parser)
    add_r8_tool(parser)
    parser.add_argument("--trace", type=Path, help="existing stack trace file (default: stdin)")
    args = parser.parse_args()
    try:
        dex, _, mapping = artifact_paths(args)
        jar = (args.r8_jar or builder_jar(args.agp_version)).resolve(strict=True)
        ids = {i for _, file in dex_files(dex) for i in file.marker_ids()}
        warnings = []
        check_mapping_id(ids, mapping_id(mapping), warnings)
        for warning in warnings:
            print(warning, file=sys.stderr)
        if warnings and not args.mapping:
            parser.error("check provenance and pass an explicit --mapping for an unverified build")
        if args.trace:
            trace = args.trace.read_text(encoding="utf-8")
        else:
            trace = sys.stdin.read()
        if not trace.strip():
            parser.error("expected a non-empty stack trace")
        command = [args.java, "-Dfile.encoding=UTF-8", "-cp", str(jar),
                   "com.android.tools.r8.retrace.Retrace", "--quiet", str(mapping)]
        return subprocess.run(command, input=trace, encoding="utf-8").returncode
    except (OSError, ValueError, IndexError, struct.error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
