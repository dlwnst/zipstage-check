import contextlib
import io
import json
import random
import stat
import tempfile
import unittest
import warnings
from collections import defaultdict
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

import zipstage_check as z


def make_zip(entries):
    data = io.BytesIO()
    with ZipFile(data, "w", compression=ZIP_DEFLATED) as archive:
        for name, content in entries:
            archive.writestr(name, content)
    return ZipFile(data)


def oracle(entries):
    """Group by actual bytes without relying on any ZIP metadata."""
    groups = defaultdict(list)
    for name, content in entries:
        if content:
            groups[content].append(name)
    return {
        "files": len(entries),
        "groups": sorted(sorted(names) for names in groups.values() if len(names) > 1),
        "redundant_bytes": sum(len(data) * (len(names) - 1) for data, names in groups.items()),
    }


class VerifyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.stage = Path(temp.name) / "stage"
        self.stage.mkdir()
        (self.stage / "assets").mkdir()
        self.files = [("assets/한글.txt", b"text"), (".hidden", b""), ("app", b"123")]
        for name, content in self.files:
            (self.stage / name).write_bytes(content)

    def test_tree_and_empty_directories(self):
        with make_zip(self.files + [("empty/", b"")]) as archive:
            self.assertEqual(
                z.verify(archive, self.stage),
                {"files": 3, "missing": [], "extra": [], "changed": []},
            )

    def test_missing_extra_and_same_length_change(self):
        entries = [("extra", b"new"), ("app", b"124"), (".hidden", b"new")]
        with make_zip(entries) as archive:
            self.assertEqual(
                z.verify(archive, self.stage),
                {
                    "files": 3,
                    "missing": ["assets/한글.txt"],
                    "changed": [".hidden", "app"],
                    "extra": ["extra"],
                },
            )

    def test_prefix_is_required_for_every_file(self):
        entries = [("pkg/" + k, v) for k, v in self.files] + [("other", b"oops")]
        with make_zip(entries) as archive:
            result = z.verify(archive, self.stage, "pkg/")
            self.assertEqual(result["missing"], [])
            self.assertEqual(result["extra"], ["other"])
            with self.assertRaises(z.InputError):
                z.verify(archive, self.stage, "../")

    def test_empty_staging_dir(self):
        (self.stage / "empty").mkdir()
        with make_zip([]) as archive, self.assertRaises(z.InputError):
            z.verify(archive, self.stage / "empty")

    def test_no_linked_staging_files(self):
        try:
            (self.stage / "link").symlink_to(self.stage / "app")
        except OSError as err:
            self.skipTest(str(err))
        with self.assertRaises(z.InputError):
            z.staging_files(self.stage)

    def test_cli(self):
        path = self.stage.parent / "release.zip"
        with ZipFile(path, "w") as archive:
            for name, data in self.files:
                archive.writestr(name, data)
        args = ["verify", str(path), str(self.stage), "--json"]
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(z.main(args), 0)
        self.assertEqual(json.loads(output.getvalue())["files"], 3)
        (self.stage / "app").write_bytes(b"321")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(z.main(args), 1)
        path.write_bytes(b"no zip here")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(z.main(args), 2)

    def test_optional_duplicate_failure(self):
        path = self.stage.parent / "copies.zip"
        with ZipFile(path, "w") as archive:
            archive.writestr("a", b"same")
            archive.writestr("b", b"same")
        args = ["duplicates", str(path)]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(z.main(args), 0)
            self.assertEqual(z.main([*args, "--fail-on-duplicates"]), 1)


class MemberTests(unittest.TestCase):
    def test_ambiguous_paths(self):
        for name in ("../x", "a/../b", "/abs", "c:/x", "a//b", "./a", "x\\y"):
            with self.subTest(name=name), self.assertRaises(z.InputError):
                z.validate_path(name)

    def test_duplicate_member_names(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with make_zip([("a", b"1"), ("a", b"2")]) as archive, self.assertRaises(z.InputError):
                z.duplicates(archive)

    def test_directories_cannot_also_be_files(self):
        with make_zip([("a", b"1"), ("a/b/c", b"2")]) as archive, self.assertRaises(z.InputError):
            z.duplicates(archive)

    def test_symlink_in_zip(self):
        link = ZipInfo("link")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        with make_zip([(link, b"target")]) as archive, self.assertRaises(z.InputError):
            z.duplicates(archive)


class DuplicateTests(unittest.TestCase):
    def test_small_repeated_payload_is_read_once_per_member(self):
        entries = [(str(i), b"alias") for i in range(12)]
        with (
            make_zip(entries) as archive,
            patch.object(archive, "open", wraps=archive.open) as opened,
        ):
            self.assertEqual(z.duplicates(archive), oracle(entries))
            self.assertEqual(opened.call_count, len(entries))

    def test_large_bucket_uses_streams_for_exact_comparison(self):
        prefix = b"0" * z.BLOCK
        entries = [(str(i), prefix + tail) for i, tail in enumerate([b"a", b"b", b"a", b"b"])]
        with make_zip(entries) as archive, patch.object(archive, "read") as read:
            with patch.object(z, "candidates", return_value=[archive.infolist()]):
                self.assertEqual(z.duplicates(archive), oracle(entries))
            read.assert_not_called()

    def test_same_size_different_metadata_no_payload_reads(self):
        entries = [("a", b"abc"), ("b", b"zxy"), ("c", b"unique size")]
        with make_zip(entries) as archive, patch.object(archive, "open") as opened:
            self.assertEqual(z.duplicates(archive), oracle(entries))
            opened.assert_not_called()

    def test_force_coarse_candidates_and_compare_all_bytes(self):
        entries = [("k", b"cat"), ("j", b"dog"), ("q", b"cat"), ("w", b"dog")]
        with (
            make_zip(entries) as archive,
            patch.object(z, "candidates", return_value=[archive.infolist()]),
        ):
            self.assertEqual(z.duplicates(archive), oracle(entries))

    def test_empty_members_are_not_duplicates(self):
        with make_zip([("a", b""), ("b", b""), ("docs/", b"")]) as archive:
            self.assertEqual(
                z.duplicates(archive), {"files": 2, "groups": [], "redundant_bytes": 0}
            )

    def test_same_contents_with_different_compression(self):
        raw = ZipInfo("raw")
        raw.compress_type = ZIP_STORED
        content = b"abc" * z.BLOCK
        with make_zip([(raw, content), ("deflated", content)]) as archive:
            self.assertEqual(
                z.duplicates(archive),
                {"files": 2, "groups": [["deflated", "raw"]], "redundant_bytes": len(content)},
            )

    def test_one_candidate_bucket_can_contain_multiple_values(self):
        entries = [("z", b"ab"), ("a", b"cd"), ("b", b"ab"), ("c", b"cd"), ("d", b"xy")]
        with make_zip(entries) as archive:
            groups = z.partition(archive, archive.infolist())
            self.assertEqual(
                [[i.filename for i in g] for g in groups], [["z", "b"], ["a", "c"], ["d"]]
            )

    def test_difference_across_chunk_boundary(self):
        head = b"x" * z.BLOCK
        self.assertFalse(z.equal_streams(io.BytesIO(head + b"a"), io.BytesIO(head + b"b")))
        self.assertFalse(z.equal_streams(io.BytesIO(head), io.BytesIO(head + b"b")))

    def test_exact_oracle(self):
        rng = random.Random(79)
        for case in range(100):
            pool = [rng.randbytes(rng.randrange(10)) for _ in range(18)]
            entries = [(f"{i}/테스트", rng.choice(pool)) for i in range(rng.randrange(60))]
            rng.shuffle(entries)
            with self.subTest(case=case), make_zip(entries) as archive:
                self.assertEqual(z.duplicates(archive), oracle(entries))


if __name__ == "__main__":
    unittest.main()
