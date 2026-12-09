"""Output files: never overwrite anything, valid PDFs, CSV import options.

Run with: python3 -m unittest
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nautilus_transmute import pdf

try:
    from nautilus_transmute import convert, jobs  # need GObject (python-gobject)
except ImportError:
    jobs = None


class TempDir(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def file(self, name, data=b"data"):
        path = self.dir / name
        path.write_bytes(data)
        return path


@unittest.skipIf(jobs is None, "needs python-gobject")
class Publish(TempDir):
    def test_never_overwrites(self):
        src = self.file("photo.jpg")
        taken = self.file("photo.png", b"someone else's")
        os.symlink(self.dir / "nowhere", self.dir / "photo (1).png")  # a dangling link counts as taken
        with jobs.work_dir(self.dir) as work:
            dst = jobs.publish(self.file(work / "out.png", b"new"), src, "photo", ".png")
        self.assertEqual(dst.name, "photo (2).png")
        self.assertEqual(dst.read_bytes(), b"new")
        self.assertEqual(taken.read_bytes(), b"someone else's")

    def test_never_overwrites_without_renameat2(self):  # NFS
        with mock.patch.object(jobs, "_renameat2", None):
            self.test_never_overwrites()

    def test_appears_whole(self):
        """No empty file under the final name, even for a moment: Nautilus would take it
        for a text document."""
        src = self.file("clip.mp4")
        with mock.patch.object(Path, "touch", side_effect=AssertionError("empty placeholder")), \
                jobs.work_dir(self.dir) as work:
            dst = jobs.publish(self.file(work / "out.mp4", b"video"), src, "clip (reduced)", ".mp4")
        self.assertEqual(dst.read_bytes(), b"video")

    def test_keeps_dates_and_permissions(self):
        src = self.file("song.mp3")
        os.utime(src, (1_600_000_000, 1_600_000_000))
        src.chmod(0o600)
        with jobs.work_dir(self.dir) as work:
            dst = jobs.publish(self.file(work / "out.mp3"), src, "song", ".mp3")
        self.assertEqual(dst.name, "song (1).mp3")
        self.assertEqual(dst.stat().st_mtime, 1_600_000_000)
        self.assertEqual(dst.stat().st_mode & 0o777, 0o600)

    def test_folder(self):
        src = self.file("scan.pdf")
        (self.dir / "scan").mkdir()
        with jobs.work_dir(self.dir) as work:
            pages = work / "pages"
            pages.mkdir()
            self.file(pages / "page-1.png")
            dst = jobs.publish(pages, src, "scan", "")
        self.assertEqual(sorted(p.name for p in dst.iterdir()), ["page-1.png"])
        self.assertEqual(dst.name, "scan (1)")

    def test_work_dir_is_removed(self):
        with self.assertRaises(RuntimeError), jobs.work_dir(self.dir) as work:
            raise RuntimeError
        self.assertFalse(work.exists())


class Pdf(TempDir):
    def test_a4_density(self):
        self.assertAlmostEqual(pdf.a4_density(2480, 3508), 300, delta=1)  # A4 at 300 dpi, portrait
        self.assertAlmostEqual(pdf.a4_density(3508, 2480), 300, delta=1)  # and landscape
        self.assertEqual(pdf.a4_density(100, 100), 72)  # small pictures aren't blown up

    @unittest.skipUnless(shutil.which("pdfinfo"), "needs poppler")
    def test_readers_open_it(self):
        jpeg = bytes.fromhex(  # 1×1 white JPEG
            "ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f"
            "141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101"
            "011100ffc4001f0000010501010101010100000000000000000102030405060708090a0bffc400b5100002010303020403"
            "050504040000017d01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a1617"
            "18191a25262728292a3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a83"
            "8485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7"
            "d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffda0008010100003f00fbd3ffd9")
        out = self.file("page.pdf", pdf.jpeg_page(jpeg, 2480, 3508))
        info = subprocess.run(["pdfinfo", out], capture_output=True, text=True, check=True).stdout
        self.assertIn("Pages:           1", info)
        self.assertIn("pts (A4)", info)


@unittest.skipIf(jobs is None, "needs python-gobject")
class Csv(TempDir):
    def test_excel_french_export(self):
        path = self.file("ventes.csv", "Région;Total\nSud;12\n".encode("cp1252"))
        self.assertEqual(convert.csv_import(path), "CSV:59,34,1")  # ";", Windows-1252

    def test_utf8(self):
        path = self.file("sales.csv", "Région,Total\nSud,12\n".encode())
        self.assertEqual(convert.csv_import(path), "CSV:44,34,76")  # ",", UTF-8


if __name__ == "__main__":
    unittest.main()
