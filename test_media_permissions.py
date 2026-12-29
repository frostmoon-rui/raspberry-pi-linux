import os
from pathlib import Path
import tempfile
import unittest

if os.name == "posix":
    from media_permissions import repair


@unittest.skipUnless(os.name == "posix", "Linux directory descriptors required")
class MediaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "gmn-media"
        (self.root / "voice").mkdir(parents=True)
        self.other = self.root.parent / "other"
        self.other.mkdir()
        self.other.chmod(0o750)

    def test_repeated_check_preserves_contents(self):
        (self.root / "tmp").mkdir()
        item = self.root / "voice" / "sample"
        item.write_text("test")
        item.chmod(0o640)
        for _ in range(2):
            repair(self.root, os.getuid(), os.getgid())
        for path in (self.root, self.root / "voice", self.root / "tmp"):
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)
        self.assertEqual(item.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.other.stat().st_mode & 0o777, 0o750)

    def test_symlink_rejected_before_writes(self):
        self.root.chmod(0o750)
        (self.root / "tmp").symlink_to(self.other)
        with self.assertRaises(OSError):
            repair(self.root, os.getuid(), os.getgid())
        self.assertEqual(self.other.stat().st_mode & 0o777, 0o750)
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o750)
