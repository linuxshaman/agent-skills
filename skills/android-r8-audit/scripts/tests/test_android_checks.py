"""Focused tests of generated Java key parsing and Parcelable package selection."""

import sys
import unittest
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import check_parcelables
import check_workers


class WorkerKeysTest(unittest.TestCase):
    def keys(self, body):
        with TemporaryDirectory() as folder:
            component = Path(folder) / "Component.java"
            component.write_text(
                "class DaggerApp { Map<String, WorkerAssistedFactory> bindings() { "
                + body + " } }", encoding="utf-8"
            )
            return check_workers.generated_keys([component])

    def test_only_direct_keys(self):
        found = self.keys(
            'return ImmutableMap.of("pkg.First", factory("pkg.NotAKey", logger), '
            '"pkg.Second", second);'
        )
        self.assertEqual(found, {"pkg.First", "pkg.Second"})

    def test_builder_and_singleton(self):
        found = self.keys(
            'builder.put("pkg.A", provider).put("pkg.B$Nested", other); '
            'return Collections.singletonMap("pkg.C", factory(a, b));'
        )
        self.assertEqual(found, {"pkg.A", "pkg.B$Nested", "pkg.C"})

    def test_ignore_nested_and_unrelated_strings(self):
        self.assertEqual(self.keys(
            'builder.put("pkg.Actual", fn("pkg.Debug", logger)); '
            'String text = "https://example.invalid/"; '
            '/* builder.put("pkg.Comment", ignored); */ '
            'builder.put("pkg.Next", other);'
        ), {"pkg.Actual", "pkg.Next"})

    def test_dynamic_key_and_nested_map_do_not_supply_a_literal_key(self):
        self.assertEqual(self.keys(
            'map.put(lookup("pkg.Dynamic", arg), Map.of("pkg.Inner", val));'
        ), set())


class ParcelableScopeTest(unittest.TestCase):
    def scan(self, packages, classes=()):
        args = Namespace(variant="release", package=packages, classes=classes,
                         require_original_name=False, list=True)
        dex = FakeDex()
        with patch.object(check_parcelables, "artifact_paths", return_value=(None, None, None)), \
                patch.object(check_parcelables, "read_mapping",
                             return_value=({"demo.ui.Place": "demo.ui.Place"}, "id", None)), \
                patch.object(check_parcelables, "dex_files",
                             return_value=[("classes.dex", dex)]), \
                patch.object(check_parcelables, "creator_field",
                             return_value=(0x19, "Landroid/os/Parcelable$Creator;")):
            return check_parcelables.inspect(args)

    def test_one_unmatched_package_fails(self):
        with self.assertRaisesRegex(ValueError, "demo.other"):
            self.scan(["demo.ui", "demo.other"])

    def test_non_parcelable_match_is_not_coverage(self):
        with self.assertRaisesRegex(ValueError, "demo.data"):
            self.scan(["demo.ui", "demo.data"])

    def test_explicit_class_does_not_mask_package_typo(self):
        with self.assertRaisesRegex(ValueError, "demo.uix"):
            self.scan(["demo.uix"], ["demo.ui.Place"])

    def test_overlapping_packages_and_explicit_names(self):
        result = self.scan(["demo", "demo.ui."], ["demo.ui.Place", "missing.Other"])
        self.assertEqual(result["names"], ["demo.ui.Place"])
        self.assertEqual(set(result["failures"]), {"missing.Other"})


class FakeDex:
    def marker_ids(self):
        return ["id"]

    def classes(self):
        return [("demo.ui.Place", 0), ("demo.data.Plain", 32)]

    def uint(self, offset):
        return {8: 1, 40: 0xffffffff}.get(offset, 0)

    def class_name(self, index):
        return "android.os.Parcelable"


if __name__ == "__main__":
    unittest.main()
