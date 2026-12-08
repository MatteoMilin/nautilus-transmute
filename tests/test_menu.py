"""Which files get which menu entries, depending on the programs installed.

Run with: python3 -m unittest
"""
import unittest
from unittest import mock

from nautilus_transmute import formats, menu, tools

ALL_PROGRAMS = {p for programs in tools.NEEDS.values() for p in programs} | {"magick"}


def installed(*missing):
    """Pretend every program is installed except `missing`."""
    present = ALL_PROGRAMS - set(missing)
    return mock.patch.object(tools, "find", lambda program: f"/usr/bin/{program}" if program in present else None)


def labels(entries):
    return [(e.label, [c.label for c in e.entries]) if isinstance(e, menu.Submenu) else e.label for e in entries]


JPG = ("/home/me/photo.jpg", "image/jpeg")
PNG = ("/home/me/shot.png", "image/png")
PDF = ("/home/me/scan.pdf", "application/pdf")
MP4 = ("/home/me/clip.mp4", "video/mp4")
WAV = ("/home/me/take.wav", "audio/x-wav")
TXT = ("/home/me/notes.txt", "text/plain")


class Formats(unittest.TestCase):
    def test_extensions(self):
        self.assertEqual(formats.ext_of("/a/B.JPEG"), "jpg")
        self.assertEqual(formats.ext_of("/a/archive.tar.gz"), "gz")
        self.assertEqual(formats.ext_of("/a/README"), "")

    def test_kinds(self):
        self.assertEqual(formats.kind_for_mime("image/gif"), "gif")
        self.assertEqual(formats.kind_for_mime("application/vnd.oasis.opendocument.text"), "document")
        self.assertIsNone(formats.kind_for_mime("audio/x-mpegurl"))  # a playlist, not audio
        self.assertIsNone(formats.kind_for_mime("text/plain"))

    def test_shrink_types(self):
        self.assertEqual(formats.shrink_type("image", "jpg"), "photo")
        self.assertEqual(formats.shrink_type("image", "png"), "png")
        self.assertIsNone(formats.shrink_type("image", "bmp"))
        self.assertIsNone(formats.shrink_type("audio", "flac"))  # lossless: "Convert to" does it
        self.assertEqual(formats.shrink_type("document", "docx"), "office")
        self.assertIsNone(formats.shrink_type("document", "doc"))  # not a zip


class Menu(unittest.TestCase):
    def test_photo(self):
        with installed():
            entries = menu.build([JPG])
        convert, shrink = entries
        self.assertEqual(convert.label, "Convert to")
        self.assertNotIn("JPG", [e.label for e in convert.entries])  # already a JPG
        self.assertEqual(convert.entries[0].args, ["convert", "png", JPG[0]])
        self.assertEqual([e.args[:2] for e in shrink.entries], [["shrink", "light"], ["shrink", "medium"], ["shrink", "strong"]])

    def test_mixed_selection(self):
        with installed():
            entries = menu.build([JPG, PDF])
        self.assertEqual(labels(entries), [
            ("Convert to", ["JPG", "PNG"]),  # what both can become, labelled for the first file
            ("Reduce size", ["Light", "Medium", "Strong"]),
            "Combine into one PDF",
        ])

    def test_unsupported_files(self):
        with installed():
            self.assertEqual(menu.build([TXT]), [])
            self.assertEqual(menu.build([JPG, TXT]), [])
            self.assertEqual(menu.build([]), [])

    def test_lossless_audio_converts_but_isnt_reduced(self):
        with installed():
            self.assertEqual([e.label for e in menu.build([WAV])], ["Convert to"])

    def test_missing_programs_hide_entries(self):
        with installed("ffmpeg"):
            self.assertEqual(menu.build([MP4]), [])
        with installed("pdf2docx"):
            convert = menu.build([PDF])[0]
            self.assertNotIn("Word (DOCX)", [e.label for e in convert.entries])
        with installed("gs"):
            self.assertNotIn("Reduce size", [e.label for e in menu.build([PDF])])
        with installed("pngquant", "oxipng"):  # optional: PNGs still get reduced
            self.assertIn("Reduce size", [e.label for e in menu.build([PNG])])

    def test_combine_needs_imagemagick_for_images_only(self):
        with installed("magick"):
            self.assertNotIn("Combine into one PDF", labels(menu.build([JPG, PDF])))
            self.assertIn("Combine into one PDF", labels(menu.build([PDF, PDF])))

    def test_imagemagick_6(self):
        programs = ALL_PROGRAMS - {"magick"} | {"convert", "identify"}  # as on Debian and Ubuntu
        with mock.patch.object(tools, "find", lambda p: f"/usr/bin/{p}" if p in programs else None):
            self.assertEqual(tools.magick(), ["convert"])
            self.assertEqual(tools.identify(), ["identify"])
            self.assertIn("Reduce size", [e.label for e in menu.build([JPG])])


if __name__ == "__main__":
    unittest.main()
