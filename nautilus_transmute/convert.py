"""Convert to, and Combine into one PDF."""
import codecs
import csv
import fcntl
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import pdf, tools
from .formats import COMBINE_KINDS, TARGETS, convert_engine, ext_of
from .jobs import CACHE, WORKERS, Batch, Notifier, StepFailed, kind_of, publish, run, run_ffmpeg, work_dir

# yuv420p (needed for playback almost everywhere) requires even dimensions.
EVEN = ["-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2"]
X264 = ["-c:v", "libx264", "-crf", "20", "-preset", "medium", "-pix_fmt", "yuv420p", *EVEN]
VP9 = ["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-row-mt", "1", "-cpu-used", "4", "-pix_fmt", "yuv420p", *EVEN]
AAC = ["-c:a", "aac", "-b:a", "192k"]
OPUS = ["-c:a", "libopus", "-b:a", "128k"]
# Target: (video codecs it can hold as they are, same for audio, video encoder, audio
# encoder). None means the container takes anything, so streams are always copied.
CONTAINERS = {
    "mp4": ({"h264", "hevc"}, {"aac", "mp3"}, X264, AAC),
    "mov": ({"h264", "hevc"}, {"aac", "mp3", "alac"}, X264, AAC),
    "webm": ({"vp8", "vp9", "av1"}, {"opus", "vorbis"}, VP9, OPUS),
    "mkv": (None, None, X264, AAC),
}
# Recent ffmpeg drops the recording date (creation_time) unless metadata is mapped
# explicitly. The source's file type tags would come along as junk: the muxer writes its own.
KEEP_TAGS = ["-map_metadata", "0",
             "-metadata", "major_brand=", "-metadata", "minor_version=", "-metadata", "compatible_brands="]
# MP4/MOV output: also keep phones' own tags (Apple's date with time zone, GPS position).
MOV_FLAGS = ["-movflags", "+faststart+use_metadata_tags"]
GIF_FILTER = "fps=15,scale='min(640,iw)':-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse"
AUDIO_ENC = {
    "mp3": ["-c:a", "libmp3lame", "-q:a", "2"],
    "m4a": ["-c:a", "aac", "-b:a", "192k"],
    "opus": ["-c:a", "libopus", "-b:a", "128k"],
    "ogg": ["-c:a", "libvorbis", "-q:a", "6"],
    "flac": ["-c:a", "flac"],
    "wav": ["-c:a", "pcm_s16le"],
}
COVER_ART_TARGETS = {"mp3", "m4a", "flac"}
# The main video, not the cover art some MP4s and MKVs carry as an extra video stream.
MAIN_VIDEO = ["-map", "0:V:0"]

IMAGE_QUALITY = {"jpg": ["-quality", "90"], "webp": ["-quality", "90"], "avif": ["-quality", "80"]}
ANIMATED = {"gif", "webp"}  # image formats that can hold an animation
NO_ALPHA = ["-background", "white", "-alpha", "remove", "-alpha", "off"]  # transparency becomes white
LO_FILTERS = {"txt": "txt:Text (encoded):UTF8", "csv": "csv:Text - txt - csv (StarCalc):44,34,76"}
# LibreOffice character set numbers, for CSV import.
UTF8, WINDOWS_1252 = 76, 1


@dataclass
class Job:
    src: Path
    kind: str
    target: str
    engine: str
    pages: int = 1  # PDF → images: several pages go in a folder named after the PDF

    @property
    def suffix(self):
        return "" if self.pages > 1 else f".{self.target}"

    @property
    def heavy(self):
        """Run on its own: video encoders use every core already, LibreOffice and pdf2docx
        are slow and hungry."""
        return self.engine in ("libreoffice", "pdf2docx") or (self.engine == "ffmpeg" and self.kind != "audio")


# --- Video and audio ----------------------------------------------------------------------

@dataclass
class Media:
    video: str | None  # codec of the main video stream
    audio: str | None  # codec of the first audio stream
    pix_fmt: str
    duration: float  # in seconds, 0 when unknown


def probe(src):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-of", "json", "-show_entries",
         "stream=codec_type,codec_name,pix_fmt:stream_disposition=attached_pic:format=duration", str(src)],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
    ).stdout
    info = json.loads(out or "{}")
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    try:
        duration = float(info.get("format", {}).get("duration", 0))
    except ValueError:
        duration = 0
    return Media(video.get("codec_name"), audio.get("codec_name"), video.get("pix_fmt", ""), duration)


def ffmpeg(src):
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(src), *KEEP_TAGS]


def ffmpeg_cmds(job, out, media):
    cmd = ffmpeg(job.src)
    if job.target in AUDIO_ENC:
        audio_only = cmd + ["-map", "0:a:0", *AUDIO_ENC[job.target], str(out)]
        if job.kind != "audio" or job.target not in COVER_ART_TARGETS:
            return [audio_only]
        # Keep the album art when there is one, otherwise fall back to audio only.
        cover = ["-map", "0:v?", "-c:v", "copy", "-disposition:v", "attached_pic"]
        return [cmd + ["-map", "0:a:0", *cover, *AUDIO_ENC[job.target], str(out)], audio_only]
    if job.target == "gif":
        return [cmd + [*MAIN_VIDEO, "-vf", GIF_FILTER, "-loop", "0", str(out)]]

    copy_video, copy_audio, video_enc, audio_enc = CONTAINERS[job.target]

    def container_cmd(copy):
        # Copying streams that already fit the container is instant and lossless.
        copy_v = copy and (copy_video is None or media.video in copy_video)
        copy_a = copy and (copy_audio is None or media.audio in copy_audio)
        args = [*MAIN_VIDEO, "-map", "0:a?"]
        args += ["-c:v", "copy"] if copy_v else video_enc
        args += ["-c:a", "copy"] if copy_a else audio_enc
        if copy_v and media.video == "hevc" and job.target in ("mp4", "mov"):
            args += ["-tag:v", "hvc1"]  # otherwise Apple devices refuse to play it
        if job.target in ("mp4", "mov"):
            args += MOV_FLAGS
        return cmd + args + [str(out)]

    # If copying the streams fails (odd codec/container combination), re-encode them.
    cmds = [container_cmd(copy=True), container_cmd(copy=False)]
    return cmds[:1] if cmds[0] == cmds[1] else cmds


# --- Images ---------------------------------------------------------------------------------

def image_cmd(src, out, target):
    # Keep every frame only from one animated format to another: otherwise the first
    # frame, rather than an animation of an icon's sizes or a TIFF's pages.
    frames = "" if {ext_of(src), target} <= ANIMATED else "[0]"
    cmd = [*tools.magick(), f"{src}{frames}", "-auto-orient"]
    if target == "jpg":
        cmd += NO_ALPHA
    return cmd + IMAGE_QUALITY.get(target, []) + [str(out)]


def image_pdf(src, out):
    """`src` as a one-page PDF: ImageMagick makes a JPEG of it, which goes in the PDF as is."""
    jpeg = out.with_suffix(".jpg")
    size = run([[*tools.magick(), f"{src}[0]", "-auto-orient", *NO_ALPHA, "-colorspace", "sRGB",
                 "-type", "TrueColor", "-quality", "90", "-write", str(jpeg), "-format", "%w %h", "info:"]], jpeg, src)
    width, height = map(int, size.split())
    out.write_bytes(pdf.jpeg_page(jpeg.read_bytes(), width, height))


# --- Office documents -------------------------------------------------------------------------

def csv_import(path):
    """LibreOffice import options for a CSV: its delimiter, double quotes, and its character
    set: UTF-8, else Windows-1252, as in CSV files saved by Excel."""
    with open(path, "rb") as f:
        head = f.read(64 * 1024)
    try:
        text, charset = codecs.getincrementaldecoder("utf-8")().decode(head), UTF8  # may end mid-character
    except UnicodeDecodeError:
        text, charset = head.decode("cp1252", errors="replace"), WINDOWS_1252
    try:
        delimiter = csv.Sniffer().sniff(text, delimiters=",;\t|").delimiter
    except csv.Error:
        delimiter = ","
    return f"CSV:{ord(delimiter)},34,{charset}"


def office_cmd(src, work, target):
    # A private profile, so it works even while LibreOffice is open.
    cmd = [
        "soffice", f"-env:UserInstallation={(CACHE / 'libreoffice-profile').as_uri()}",
        "--headless", "--norestore", "--convert-to", LO_FILTERS.get(target, target), "--outdir", str(work),
    ]
    if ext_of(src) == "csv":
        cmd.append(f"--infilter={csv_import(src)}")
    return cmd + [str(src)]


@contextmanager
def office_lock():
    """LibreOffice can't share its profile between two conversions running at once, even
    from two different clicks."""
    CACHE.mkdir(parents=True, exist_ok=True)
    with open(CACHE / "libreoffice.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


# --- PDF --------------------------------------------------------------------------------------

def pdf_pages(src):
    out = subprocess.run(["pdfinfo", str(src)], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                         errors="replace").stdout
    return next((int(line.split()[-1]) for line in out.splitlines() if line.startswith("Pages:")), 1)


def poppler_cmd(job, work):
    src = str(job.src)
    if job.target == "txt":
        out = work / "out.txt"
        return ["pdftotext", "-layout", src, str(out)], out
    fmt = ["-png"] if job.target == "png" else ["-jpeg", "-jpegopt", "quality=90"]
    if job.pages == 1:
        return ["pdftoppm", *fmt, "-r", "150", "-singlefile", src, str(work / "out")], work / f"out.{job.target}"
    out = work / "pages"
    out.mkdir()
    return ["pdftoppm", *fmt, "-r", "150", src, str(out / "page")], out


# --- Convert to -------------------------------------------------------------------------------

def convert_one(job, progress):
    """Returns the new file's path; raises StepFailed when the tool fails."""
    with work_dir(job.src.parent) as work:
        out = work / f"out.{job.target}"
        if job.engine == "ffmpeg":
            media = probe(job.src)
            run_ffmpeg(ffmpeg_cmds(job, out, media), out, job.src, media.duration, progress)
        elif job.engine == "magick" and job.target == "pdf":
            image_pdf(job.src, out)
        elif job.engine == "magick":
            run([image_cmd(job.src, out, job.target)], out, job.src)
        elif job.engine == "pdf2docx":
            # Rebuilds real paragraphs and tables; LibreOffice turns every line into a text box.
            run([["pdf2docx", "convert", str(job.src), str(out)]], out, job.src)
        elif job.engine == "poppler":
            cmd, out = poppler_cmd(job, work)
            run([cmd], out, job.src)
        else:
            out = work / f"{job.src.stem}.{job.target}"  # LibreOffice names it after the original
            with office_lock():
                run([office_cmd(job.src, work, job.target)], out, job.src)
        return publish(out, job.src, job.src.stem, job.suffix)


def plan(target, paths):
    """One job per file to convert, and error messages for the others."""
    jobs, errors = [], []
    for src in paths:
        kind = kind_of(src)
        if target not in {ext for ext, _ in TARGETS.get(kind, [])}:
            errors.append(f"{src.name}: can't be converted to {target.upper()}")
            continue
        if ext_of(src) == target:
            continue  # already in that format
        engine = convert_engine(kind, target)
        missing = tools.missing(engine)
        if missing:
            errors.append(f"{src.name}: needs {', '.join(missing)}, which isn't installed")
            continue
        pages = pdf_pages(src) if kind == "pdf" and target in ("png", "jpg") else 1
        jobs.append(Job(src, kind, target, engine, pages))
    return jobs, errors


def convert_main(target, paths):
    label = target.upper()
    jobs, errors = plan(target, paths)
    for error in errors:
        print(f"✗ {error}", file=sys.stderr)
    if not jobs:
        if errors:  # from the menu, nothing would happen otherwise
            Notifier().failure(f"Couldn't convert to {label}", errors)
        return 1 if errors else 0

    batch = Batch(f"Converting to {label}…", jobs, workers=1 if any(job.heavy for job in jobs) else WORKERS,
                  announce=len(jobs) > 5 or any(job.engine in ("ffmpeg", "libreoffice", "pdf2docx") for job in jobs))
    created = []

    def work(job):
        return convert_one(job, lambda percent: batch.progress(job.src.name, percent))

    for job, dst, error in batch.results(work):
        if error:
            errors.append(f"{job.src.name}: {error}")
            print(f"✗ {job.src.name}: {error}", file=sys.stderr)
        else:
            created.append(dst)
            print(f"{job.src.name} → {dst.name}")

    if errors:
        batch.notifier.failure(f"{len(errors)} problem(s) converting to {label}", errors)
        return 1
    batch.notifier.send(f"Converted to {label}", created[0].name if len(created) == 1 else f"{len(created)} files",
                        "emblem-ok-symbolic")
    return 0


# --- Combine into one PDF ---------------------------------------------------------------------

def natural_key(path):
    """Sorts scan2 before scan10."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", path.name)]


def combine(paths, kinds):
    """Merges images and PDFs into "<first file> (combined).pdf". Returns its path."""
    first = paths[0]
    with work_dir(first.parent) as work:
        def as_pdf(i):
            if kinds[i] == "pdf":
                return paths[i]
            out = work / f"{i}.pdf"
            try:
                image_pdf(paths[i], out)
            except StepFailed as e:
                raise StepFailed(f"{paths[i].name}: {e}") from None
            return out

        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            parts = list(pool.map(as_pdf, range(len(paths))))
        out = work / "combined.pdf"
        run([["pdfunite", *map(str, parts), str(out)]], out, first)
        return publish(out, first, f"{first.stem} (combined)", ".pdf")


def combine_main(paths):
    paths = sorted(paths, key=natural_key)
    kinds = [kind_of(p) for p in paths]
    notifier = Notifier()
    bad = [p.name for p, kind in zip(paths, kinds) if kind not in COMBINE_KINDS]
    missing = tools.missing("poppler") + ([] if set(kinds) <= {"pdf"} else tools.missing("magick"))
    error = None
    if bad:
        error = f"only images and PDFs can be combined ({', '.join(bad)})"
    elif missing:
        error = f"needs {', '.join(missing)}, which isn't installed"
    else:
        notifier.send(f"Combining {len(paths)} files into a PDF…")
        try:
            dst = combine(paths, kinds)
        except Exception as e:
            error = str(e) or type(e).__name__
    if error:
        print(f"✗ {error}", file=sys.stderr)
        notifier.failure("Couldn't combine into a PDF", [error])
        return 1
    print(f"→ {dst.name}")
    notifier.send("Combined into a PDF", dst.name, "emblem-ok-symbolic")
    return 0
