"""Shared R8 artifact discovery, mapping and DEX 035, 037–040 readers."""

import json
import os
import re
import struct
from pathlib import Path


def builder_jar(version):
    """Resolve the requested AGP builder only. Never guess from cached versions."""
    if not version or any(c not in "0123456789abcdefghijklmnopqrstuvwxyz.-" for c in version):
        raise ValueError("expected an exact AGP version")
    home = Path(os.environ.get("GRADLE_USER_HOME", Path.home() / ".gradle"))
    directory = home / "caches/modules-2/files-2.1/com.android.tools.build/builder" / version
    jars = list(directory.glob(f"*/builder-{version}.jar"))
    if len(jars) != 1:
        raise ValueError(f"found {len(jars)} builder JARs for AGP {version}; specify --r8-jar")
    return jars[0]


def add_r8_tool(parser):
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--agp-version", help="exact AGP version in the local Gradle cache")
    source.add_argument("--r8-jar", type=Path, help="trusted standalone R8 or AGP builder JAR")
    parser.add_argument("--java", default="java", help="java executable from a compatible JDK")


def add_inputs(parser):
    parser.add_argument("build_dir", type=Path, help="application module build directory")
    parser.add_argument("variant", help="exact Gradle variant, e.g. demoRelease")
    parser.add_argument("--dex-dir", type=Path, help="directory containing only one DEX set")
    parser.add_argument("--reports-dir", type=Path, help="directory with R8 text reports")
    parser.add_argument("--mapping", type=Path, help="explicit mapping.txt for this DEX set")


def artifact_paths(args):
    variant = args.variant
    if "/" in variant or "\\" in variant or variant in ("", ".", ".."):
        raise ValueError("variant must be a name, not a path")
    task = "minify" + variant[0].upper() + variant[1:] + "WithR8"
    dex = args.dex_dir or args.build_dir / "intermediates/dex" / variant / task
    reports = args.reports_dir or args.build_dir / "outputs/mapping" / variant
    if args.reports_dir and not reports.is_dir():
        raise ValueError(f"missing explicit report directory: {reports}")
    mapping = args.mapping or reports / "mapping.txt"
    if args.mapping and not mapping.is_file():
        raise ValueError(f"missing explicit mapping: {mapping}")
    if not args.mapping and not args.reports_dir and not getattr(args, "dex_names", False):
        intermediate = args.build_dir / "intermediates/mapping" / variant / task / "mapping.txt"
        if not mapping.is_file():
            mapping = intermediate
        elif intermediate.is_file():
            # A skipped mapping-upload task can leave an older copy in outputs/.
            primary, fallback = mapping_id(mapping), mapping_id(intermediate)
            if fallback and fallback != primary:
                ids = {i for _, file in dex_files(dex) for i in file.marker_ids()}
                if fallback in ids and primary not in ids:
                    mapping = intermediate
    return dex, reports, mapping


def mapping_id(path):
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            if line.startswith("# pg_map_id:"):
                return line.partition(":")[2].strip()
            if line.strip() and not line.startswith("#"):
                break
    return None


def read_mapping(path):
    """Class entries only. Keep the original names as keys, including merged classes."""
    map_id = version = None
    classes = {}
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            if line.startswith("# pg_map_id:"):
                map_id = line.partition(":")[2].strip()
            elif line.startswith("# compiler_version:") and version is None:
                version = line.partition(":")[2].strip()
            elif line[0] not in " \t#" and line.rstrip().endswith(":"):
                old, sep, new = line.rstrip()[:-1].partition(" -> ")
                if sep:
                    classes[old] = new
    return classes, map_id, version


def check_mapping_id(marker_ids, map_id, warnings):
    if marker_ids and map_id:
        if map_id not in marker_ids:
            raise ValueError("mapping ID does not match the DEX markers; check the build inputs")
    else:
        warnings.append("Cannot verify mapping ID against DEX markers.")
    if len(marker_ids) > 1:
        warnings.append("Multiple R8 DEX marker IDs found. Check for mixed inputs.")


class Dex:
    """Read class definitions and the string/type tables they reference."""

    def __init__(self, data):
        if len(data) < 112 or data[:8] not in {
            b"dex\n035\0", b"dex\n037\0", b"dex\n038\0", b"dex\n039\0", b"dex\n040\0"
        }:
            raise ValueError("expected a standard DEX file, version 035 or 037–040")
        if struct.unpack_from("<3I", data, 32) != (len(data), 112, 0x12345678):
            raise ValueError("invalid DEX size, header or byte order")
        self.data = data
        self.strings = self.table(56, 4)
        self.types = self.table(64, 4)
        self.definitions = self.table(96, 32)

    def uint(self, offset):
        return struct.unpack_from("<I", self.data, offset)[0]

    def table(self, offset, stride):
        count, start = struct.unpack_from("<II", self.data, offset)
        end = start + stride * count
        if end > len(self.data) or (count and start < 112):
            raise ValueError("DEX table outside file")
        return range(start, end, stride)

    def uleb(self, pos):
        value = 0
        for shift in range(0, 35, 7):
            byte = self.data[pos]
            pos += 1
            value |= (byte & 127) << shift
            if byte < 128 and value < 2**32:
                return value, pos
        raise ValueError("invalid ULEB128 in DEX")

    def string(self, index):
        _, pos = self.uleb(self.uint(self.strings[index]))
        raw = self.data[pos:self.data.index(0, pos)]
        # Class and member names cannot contain NUL. MUTF-8 encodes surrogate pairs.
        name = raw.decode("utf-8", "surrogatepass")
        if not name.isascii():
            name = name.encode("utf-16-le", "surrogatepass").decode("utf-16-le")
        return name

    def class_name(self, type_index):
        desc = self.string(self.uint(self.types[type_index]))
        if len(desc) < 3 or not desc.startswith("L") or not desc.endswith(";"):
            raise ValueError("invalid class descriptor")
        return desc[1:-1].replace("/", ".")

    def classes(self):
        for offset in self.definitions:
            yield self.class_name(self.uint(offset)), offset

    def members(self, definition):
        """Yield (is_method, ID table offset, access flags) for declarations only."""
        pos = self.uint(definition + 24)
        if not pos:
            return
        sizes = []
        for _ in range(4):
            count, pos = self.uleb(pos)
            sizes.append(count)
        # Each of the four lists has an independent delta-encoded index.
        for kind, count in enumerate(sizes):
            is_method = kind >= 2
            table = self.table(88 if is_method else 80, 8)
            index = 0
            for _ in range(count):
                delta, pos = self.uleb(pos)
                index += delta
                flags, pos = self.uleb(pos)
                if is_method:
                    _, pos = self.uleb(pos)  # code offset
                yield is_method, table[index], flags

    def method_descriptor(self, method):
        """Raw JVM descriptor, including all argument types and the return type."""
        proto = self.table(72, 12)[struct.unpack_from("<H", self.data, method + 2)[0]]
        params = self.uint(proto + 8)
        args = []
        if params:
            for i in range(self.uint(params)):
                idx = struct.unpack_from("<H", self.data, params + 4 + 2 * i)[0]
                args.append(self.string(self.uint(self.types[idx])))
        result = self.string(self.uint(self.types[self.uint(proto + 4)]))
        return "(" + "".join(args) + ")" + result

    def marker_ids(self):
        # A dependency may carry its own classfile compilation markers.
        for match in re.finditer(rb"~~R8(\{[^\x00]{1,8192}\})\x00", self.data):
            try:
                marker = json.loads(match[1])
            except ValueError:
                continue
            if marker.get("backend") == "dex" and marker.get("pg-map-id"):
                yield marker["pg-map-id"]


def dex_files(directory):
    paths = sorted(p for p in directory.glob("classes*.dex")
                   if re.fullmatch(r"classes(?:[1-9][0-9]*)?\.dex", p.name))
    if not paths:
        raise ValueError(f"no classes*.dex in {directory}; check the variant or --dex-dir")
    for path in paths:
        yield path.name, Dex(path.read_bytes())
