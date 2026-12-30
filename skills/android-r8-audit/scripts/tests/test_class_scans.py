"""Regression tests for the pre-R8 class scanners. Requires a JDK on PATH."""

import subprocess
import sys
import unittest
import zipfile
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import check_constructors
import check_enum_rules
import check_keep


class ClassScansTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.classes = cls.root / "compiled classes"
        cls.classes.mkdir()
        sources = {
            "Keep.java": "package androidx.annotation; public @interface Keep {}",
            "SerializedName.java": (
                "package com.google.gson.annotations; "
                "public @interface SerializedName { String value(); }"
            ),
            "Item.java": (
                "package example.api; "
                "@androidx.annotation.Keep public class Item { "
                '@com.google.gson.annotations.SerializedName("id") long id; }'
            ),
        }
        for name, code in sources.items():
            (cls.root / name).write_text(code, encoding="utf-8")
        subprocess.run(["javac", "-proc:none", "-d", str(cls.classes), *sources],
                       cwd=cls.root, check=True)
        cls.item = cls.classes / "example/api/Item.class"

    def overlaps(self, rules):
        config = self.root / "configuration.txt"
        config.write_text(rules, encoding="utf-8")
        args = Namespace(config=config, variant="release", app_input=[self.classes],
                         library_input=[], list=False)
        return [r["pattern"] for r in check_keep.audit(args)["whole_class_overlaps"]]

    def test_global_star_includes_packaged_classes(self):
        self.assertEqual(self.overlaps("-keep class * { *; }"), ["*"])
        self.assertEqual(self.overlaps("-keep class ** { *; }"), ["**"])

    def test_package_star_is_still_limited_to_one_segment(self):
        rules = ("-keep class example.* { *; }\n"
                 "-keep class example.api.* { *; }\n"
                 "-keep class example.** { *; }")
        self.assertEqual(self.overlaps(rules), ["example.api.*", "example.**"])

    def test_skip_conditional_modified_and_partial_rules(self):
        rules = ("-if class example.Trigger\n"
                 "-keep class * { *; }\n"
                 "-keep,allowshrinking class * { *; }\n"
                 "-keep class * { int id; }\n"
                 "-keep class *")
        self.assertEqual(self.overlaps(rules), [])

    def test_enum_and_keep_scans_agree_on_wildcards(self):
        for pattern in ("*", "**", "example.*", "example.**", "example.api.Item"):
            rules = "-keep class " + pattern + " { *; }"
            enum = check_enum_rules.inspect(rules, ["example.api.Item"], set())
            self.assertEqual(bool(enum["rules"]), bool(self.overlaps(rules)), pattern)

    def select(self, *inputs, packages=()):
        args = Namespace(input=inputs, classes=[], package=packages)
        return check_constructors.select(args)

    def test_reject_missing_directory_even_with_valid_input(self):
        with self.assertRaisesRegex(ValueError, "missing-dir"):
            self.select(self.classes, self.root / "missing-dir")

    def test_reject_empty_directory_and_jar(self):
        empty = self.root / "empty"
        empty.mkdir()
        archive = self.root / "empty.jar"
        with zipfile.ZipFile(archive, "w") as jar:
            jar.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\n")
        for path in (empty, archive):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "empty"):
                self.select(path, self.item)

    def test_reject_unmatched_package_even_with_other_matches(self):
        for other in ("example.ap", "example.typo", "androidx.annotation", ""):
            with self.subTest(package=other):
                with self.assertRaises(ValueError) as error:
                    self.select(self.classes, packages=["example.api", other])
                self.assertIn(other or "empty package", str(error.exception))

    def test_overlapping_prefixes_select_each_model_once(self):
        result = self.select(self.classes, packages=["example", "example.api."])
        self.assertEqual(set(result), {"example.api.Item"})


if __name__ == "__main__":
    unittest.main()
