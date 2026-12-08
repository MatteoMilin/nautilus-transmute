"""What each kind of file can become, and which engine does the work.

The menu imports this module inside the Nautilus process, so it stays light: no GObject,
no subprocesses.
"""
from pathlib import PurePath

IMAGES = [("jpg", "JPG"), ("png", "PNG"), ("webp", "WebP"), ("avif", "AVIF"), ("gif", "GIF")]
VIDEOS = [("mp4", "MP4"), ("webm", "WebM"), ("mkv", "MKV"), ("mov", "MOV")]
AUDIO = [("mp3", "MP3"), ("m4a", "M4A"), ("opus", "Opus"), ("ogg", "OGG"), ("flac", "FLAC"), ("wav", "WAV")]
PDF = ("pdf", "PDF")
# "Convert to" entries for each kind of file, in menu order.
TARGETS = {
    "image": IMAGES + [PDF],
    "gif": IMAGES + [PDF, ("mp4", "MP4 video"), ("webm", "WebM video")],
    "video": VIDEOS + [("gif", "GIF"), ("mp3", "MP3 audio")],
    "audio": AUDIO,
    "document": [PDF, ("docx", "Word (DOCX)"), ("odt", "ODT"), ("txt", "Text")],
    "spreadsheet": [PDF, ("xlsx", "Excel (XLSX)"), ("ods", "ODS"), ("csv", "CSV")],
    "presentation": [PDF, ("pptx", "PowerPoint (PPTX)"), ("odp", "ODP")],
    "pdf": [("docx", "Word (DOCX)"), ("png", "PNG (one per page)"), ("jpg", "JPG (one per page)"), ("txt", "Text")],
}
VIDEO_FORMATS = {ext for ext, _ in VIDEOS}
OFFICE_KINDS = {"document", "spreadsheet", "presentation"}
COMBINE_KINDS = {"image", "gif", "pdf"}

MIME_KINDS = {
    "image/gif": "gif",
    "application/pdf": "pdf",
    "application/msword": "document",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "document",
    "application/vnd.oasis.opendocument.text": "document",
    "application/rtf": "document",
    "text/rtf": "document",
    "application/vnd.ms-excel": "spreadsheet",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "spreadsheet",
    "application/vnd.oasis.opendocument.spreadsheet": "spreadsheet",
    "text/csv": "spreadsheet",
    "application/vnd.ms-powerpoint": "presentation",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "presentation",
    "application/vnd.oasis.opendocument.presentation": "presentation",
}
# audio/* types that are really playlists pointing at other files.
NOT_MEDIA = {"audio/x-mpegurl", "audio/mpegurl", "audio/x-scpls", "application/vnd.apple.mpegurl"}
ALIASES = {"jpeg": "jpg", "jpe": "jpg"}

# "Reduce size" levels, in menu order (settings in shrink.py).
LEVELS = {"light": "Light", "medium": "Medium", "strong": "Strong"}
PHOTOS = {"jpg", "webp", "avif"}
# Lossy formats only: WAV and FLAC get much smaller with "Convert to" instead.
REDUCIBLE_AUDIO = {"mp3", "m4a", "aac", "ogg", "opus"}
OFFICE_ZIPS = {"docx", "xlsx", "pptx", "odt", "ods", "odp"}
# Engine (see tools.NEEDS) behind each way of reducing a file.
SHRINK_ENGINES = {"photo": "magick", "png": "magick", "pdf": "ghostscript", "video": "ffmpeg",
                  "audio": "ffmpeg", "office": "magick"}


def ext_of(path):
    """Lower-case extension without the dot, with aliases resolved ("JPEG" → "jpg")."""
    ext = PurePath(path).suffix.lower().lstrip(".")
    return ALIASES.get(ext, ext)


def kind_for_mime(mime):
    """"image", "gif", "video", "audio", "pdf", "document", "spreadsheet",
    "presentation", or None for files Transmute doesn't handle."""
    if mime in MIME_KINDS:
        return MIME_KINDS[mime]
    top = mime.split("/")[0]
    return top if top in ("image", "video", "audio") and mime not in NOT_MEDIA else None


def convert_engine(kind, target):
    if kind in OFFICE_KINDS:
        return "libreoffice"
    if kind == "pdf":
        return "pdf2docx" if target == "docx" else "poppler"
    if kind in ("video", "audio") or target in VIDEO_FORMATS:
        return "ffmpeg"
    return "magick"


def shrink_type(kind, ext):
    """How a file gets reduced ("photo", "png", "pdf", "video", "audio", "office"), or None."""
    if kind == "image" and ext in PHOTOS:
        return "photo"
    if kind == "image" and ext == "png":
        return "png"
    if kind in ("pdf", "video"):
        return kind
    if kind == "audio" and ext in REDUCIBLE_AUDIO:
        return "audio"
    if kind in OFFICE_KINDS and ext in OFFICE_ZIPS:
        return "office"
    return None
