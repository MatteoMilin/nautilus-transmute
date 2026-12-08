"""The programs Transmute drives: finding them, and telling people what to install."""
import glob
import os
import shutil
from pathlib import Path

# Programs each engine needs. "magick" is satisfied by ImageMagick 7, or 6's "convert".
NEEDS = {
    "magick": ["magick"],
    "ffmpeg": ["ffmpeg", "ffprobe"],
    "libreoffice": ["soffice"],
    "poppler": ["pdftoppm", "pdftotext", "pdfinfo", "pdfunite"],
    "pdf2docx": ["pdf2docx"],
    "ghostscript": ["gs"],
}

# What each program brings, for `check`. jpegtran, pngquant and oxipng are optional
# extras: without them, JPEGs and PNGs still get reduced, just less well.
FEATURES = [
    ("Images: convert, reduce size, combine into PDF", ["magick"]),
    ("Video and audio", ["ffmpeg", "ffprobe"]),
    ("Office documents", ["soffice"]),
    ("PDF to images or text, combine into PDF", ["pdftoppm", "pdftotext", "pdfinfo", "pdfunite"]),
    ("PDF to Word", ["pdf2docx"]),
    ("PDF: reduce size", ["gs"]),
    ("JPEG: lossless repacking when already compressed", ["jpegtran"]),
    ("PNG: much smaller files", ["pngquant", "oxipng"]),
    ("Progress notifications", ["notify-send"]),
]
# Package providing each program on Arch, Debian/Ubuntu and Fedora.
PACKAGES = {
    "magick": ("imagemagick", "imagemagick", "ImageMagick"),
    "ffmpeg": ("ffmpeg", "ffmpeg", "ffmpeg"),
    "ffprobe": ("ffmpeg", "ffmpeg", "ffmpeg"),
    "soffice": ("libreoffice-fresh", "libreoffice", "libreoffice"),
    "pdftoppm": ("poppler", "poppler-utils", "poppler-utils"),
    "pdftotext": ("poppler", "poppler-utils", "poppler-utils"),
    "pdfinfo": ("poppler", "poppler-utils", "poppler-utils"),
    "pdfunite": ("poppler", "poppler-utils", "poppler-utils"),
    "gs": ("ghostscript", "ghostscript", "ghostscript"),
    "jpegtran": ("libjpeg-turbo", "libjpeg-turbo-progs", "libjpeg-turbo-utils"),
    "pngquant": ("pngquant", "pngquant", "pngquant"),
    "oxipng": ("oxipng", "oxipng", "oxipng"),
    "notify-send": ("libnotify", "libnotify-bin", "libnotify"),
}
NAUTILUS_PYTHON = ("nautilus-python", "python3-nautilus", "nautilus-python")
DISTROS = ["arch", "debian", "fedora"]  # same order as the PACKAGES columns
INSTALL = {"arch": "sudo pacman -S --needed", "debian": "sudo apt install", "fedora": "sudo dnf install"}
# Not packaged by distributions: installed from PyPI as an isolated tool.
PYPI = {"pdf2docx": "uv tool install pdf2docx   (or: pipx install pdf2docx)"}


# Also ~/.local/bin, where uv and pipx put tools: it isn't always in the PATH Nautilus
# starts with. The worker runs with this PATH, so programs are called by name.
PATH = os.environ.get("PATH", os.defpath) + os.pathsep + str(Path.home() / ".local" / "bin")


def find(program):
    """Path to `program`, or None."""
    return shutil.which(program, path=PATH)


def magick():
    """Command for ImageMagick: `magick` (version 7), or `convert` (6, as on Debian and Ubuntu)."""
    if find("magick"):
        return ["magick"]
    return ["convert"] if find("convert") else None


def identify():
    if find("magick"):
        return ["magick", "identify"]
    return ["identify"] if find("identify") else None


def available(program):
    return bool(magick()) if program == "magick" else bool(find(program))


def missing(engine):
    """Programs `engine` needs that aren't installed."""
    return [program for program in NEEDS[engine] if not available(program)]


def ready(engine):
    return not missing(engine)


def has_nautilus_python():
    patterns = ["/usr/lib*/nautilus/extensions-4/libnautilus-python.so",
                "/usr/lib/*/nautilus/extensions-4/libnautilus-python.so"]  # Debian's multiarch
    return any(glob.glob(pattern) for pattern in patterns)


def distro():
    """"arch", "debian" or "fedora" (or a derivative of one), from /etc/os-release, else None."""
    try:
        lines = Path("/etc/os-release").read_text().splitlines()
    except OSError:
        return None
    fields = dict(line.split("=", 1) for line in lines if "=" in line)
    ids = f"{fields.get('ID', '')} {fields.get('ID_LIKE', '')}".replace('"', "").split()
    return next((name for name in DISTROS if name in ids), None)


def install_hints(programs, nautilus_python=False):
    """Commands that install `programs` (and nautilus-python), for this distribution."""
    family = distro()
    column = DISTROS.index(family) if family else None
    packages = [NAUTILUS_PYTHON] if nautilus_python else []
    packages += [PACKAGES[p] for p in programs if p in PACKAGES]
    hints = []
    if packages:
        if column is None:
            names = sorted({p[0] for p in packages})
            hints.append(f"Install these (names from Arch Linux, yours may differ): {' '.join(names)}")
        else:
            names = list(dict.fromkeys(p[column] for p in packages))
            hints.append(f"{INSTALL[family]} {' '.join(names)}")
    hints += [PYPI[p] for p in programs if p in PYPI]
    return hints
