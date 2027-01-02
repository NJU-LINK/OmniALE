"""Offline archive tests for restoring only the active task subset."""
import hashlib
import importlib.util
import io
from pathlib import Path
import tarfile
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("restore_active", REPO / "host/archive_utils.py")
restore = importlib.util.module_from_spec(spec)
spec.loader.exec_module(restore)


class ActiveArchiveTests(unittest.TestCase):
    def bundle(self, root, entries):
        path = root / "archive.tar"
        with tarfile.open(path, "w") as archive:
            for name, data, kind in entries:
                entry = tarfile.TarInfo(name)
                entry.type = kind
                if kind == tarfile.REGTYPE:
                    entry.size = len(data)
                    archive.addfile(entry, io.BytesIO(data))
                else:
                    entry.linkname = "input_assets_manifest.json"
                    archive.addfile(entry)
        meta = {"bytes": path.stat().st_size, "sha256": restore.digest(path)}
        expected = {"materials/active/input.wav": {
            "bytes": 5, "sha256": hashlib.sha256(b"audio").hexdigest()}}
        return path, meta, expected

    def run_fixture(self, extra, rejected=False):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entries = [("materials/active/input.wav", b"audio", tarfile.REGTYPE)] + extra
            path, meta, expected = self.bundle(root, entries)
            cache = root / "cache"
            cache.mkdir()
            if rejected:
                with self.assertRaises(ValueError):
                    restore.extract_archive(path, meta, cache, expected)
                self.assertEqual(list(cache.iterdir()), [])
            else:
                result = restore.extract_archive(path, meta, cache, expected)
                self.assertEqual((cache / "materials/active/input.wav").read_bytes(), b"audio")
                self.assertFalse((cache / "materials/retired").exists())
                self.assertEqual(result["inactive_members_skipped"], 1)

    def test_restores_active_files_and_skips_inactive_files(self):
        self.run_fixture([("materials/retired/input.wav", b"old", tarfile.REGTYPE)])

    def test_rejects_unlisted_active_file_before_extraction(self):
        self.run_fixture([("materials/active/unlisted.wav", b"bad", tarfile.REGTYPE)], True)

    def test_rejects_traversal_even_for_inactive_task(self):
        self.run_fixture([("materials/retired/../../outside", b"bad", tarfile.REGTYPE)], True)

    def test_rejects_symlink_even_for_inactive_task(self):
        self.run_fixture([("materials/retired/link", b"", tarfile.SYMTYPE)], True)

    def test_rejects_changed_archive_checksum(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, meta, expected = self.bundle(root, [])
            path.write_bytes(path.read_bytes() + b"changed")
            with self.assertRaises(ValueError):
                restore.extract_archive(path, meta, root / "cache", expected)

    def test_rejects_duplicate_member(self):
        self.run_fixture([("materials/active/input.wav", b"audio", tarfile.REGTYPE)], True)

    def test_rejects_missing_member(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, meta, expected = self.bundle(root, [])
            with self.assertRaisesRegex(ValueError, 'Missing archive members'):
                restore.extract_archive(path, meta, root / 'cache', expected)

    def test_rejects_wrong_content_with_correct_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, meta, expected = self.bundle(root, [('materials/active/input.wav', b'wrong', tarfile.REGTYPE)])
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                restore.extract_archive(path, meta, root / 'cache', expected)
            self.assertFalse((root / 'cache/materials/active/input.wav').exists())
