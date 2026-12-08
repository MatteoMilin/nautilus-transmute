"""Reduce size: a smaller copy, "name (reduced).ext", next to the original."""
import shutil
import subprocess
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from . import tools
from .convert import MAIN_VIDEO, MOV_FLAGS, ffmpeg, probe
from .formats import SHRINK_ENGINES, ext_of, shrink_type
from .jobs import WORKERS, Batch, Notifier, StepFailed, format_size, kind_of, publish, run, run_ffmpeg, work_dir

# side: longest side of photos, in pixels. q: JPEG/WebP quality (avif_q for AVIF).
# quant: pngquant quality range, None for lossless only. png_side: longest side of PNGs.
# pdf: Ghostscript preset and image resolution. crf: x265 quality, lower is better (av1_crf
# for WebM). video_side: shortest side of videos. aac/opus: kbit/s of the sound in videos
# and Opus files; audio: other audio files.
SETTINGS = {
    "light": dict(side=4096, q=85, avif_q=70, quant=None, png_side=None, pdf=("/printer", 300),
                  crf=24, av1_crf=30, video_side=None, aac=160, opus=128, audio=192),
    "medium": dict(side=2560, q=78, avif_q=60, quant="65-90", png_side=None, pdf=("/ebook", 150),
                   crf=28, av1_crf=35, video_side=1080, aac=128, opus=96, audio=128),
    "strong": dict(side=1600, q=70, avif_q=50, quant="40-80", png_side=1920, pdf=("/screen", 100),
                   crf=30, av1_crf=40, video_side=720, aac=96, opus=64, audio=96),
}
MIN_GAIN = 0.95  # a copy that isn't at least 5% smaller isn't worth keeping
AUDIO_CODECS = {"mp3": "libmp3lame", "m4a": "aac", "aac": "aac", "ogg": "libvorbis", "opus": "libopus"}
VIDEO_CONTAINERS = {"mp4", "mov", "mkv", "webm"}  # other videos become MP4
# Keep the date, camera, GPS position and colour profile; drop XMP, IPTC and the like.
KEEP_METADATA = ["+profile", "!exif,!icc,*"]


@dataclass
class Job:
    src: Path
    type: str  # see formats.shrink_type
    ext: str  # format of the reduced copy
    level: str

    @property
    def suffix(self):
        return self.src.suffix if self.ext == ext_of(self.src) else f".{self.ext}"  # keeps .JPG, .MOV...


def image_info(src):
    """(width, height, estimated JPEG quality), zeros when unknown."""
    out = subprocess.run([*tools.identify(), "-format", "%w %h %Q", f"{src}[0]"], stdin=subprocess.DEVNULL,
                         capture_output=True, text=True, errors="replace").stdout.split()
    try:
        return tuple(map(int, out)) if len(out) == 3 else (0, 0, 0)
    except ValueError:
        return 0, 0, 0


def shrink_photo(src, out, level, ext, auto_orient=True):
    s = SETTINGS[level]
    w, h, q = image_info(src)
    quality = s["avif_q"] if ext == "avif" else s["q"]
    if ext == "jpg" and q:
        if q <= quality and max(w, h) <= s["side"]:
            # Already compressed this much: re-encoding would only lose detail, so just
            # repack it losslessly (or leave it, if jpegtran isn't there).
            if not tools.find("jpegtran"):
                shutil.copyfile(src, out)
                return
            run([["jpegtran", "-copy", "all", "-optimize", "-progressive", "-outfile", str(out), str(src)]], out, src)
            return
        quality = min(quality, q)
    cmd = [*tools.magick(), str(src) if ext == "webp" else f"{src}[0]"]  # animated WebPs keep their frames
    if auto_orient:
        cmd.append("-auto-orient")  # turns the pixels upright and resets the EXIF orientation
    cmd += ["-resize", f"{s['side']}x{s['side']}>", *KEEP_METADATA, "-quality", str(quality)]
    if ext == "jpg":
        cmd += ["-interlace", "Plane"]  # progressive JPEG: a bit smaller
    run([cmd + [str(out)]], out, src)


def shrink_png(src, out, level, work):
    s = SETTINGS[level]
    current, side = src, s["png_side"]
    if side and max(image_info(src)[:2]) > side:
        current = work / "resized.png"
        run([[*tools.magick(), str(src), "-resize", f"{side}x{side}>", str(current)]], current, src)
    if s["quant"] and tools.find("pngquant"):
        quantized = work / "quantized.png"
        cmd = ["pngquant", "--quality", s["quant"], "--speed", "3", "--strip", "--force",
               "--output", str(quantized), str(current)]
        # Fails (code 99) when 256 colours can't look good enough, like photos: those stay lossless.
        if subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True).returncode == 0:
            current = quantized
    if tools.find("oxipng"):
        cmd = ["oxipng", "--quiet", "-o", "2", "--strip", "safe", "--out", str(out), str(current)]
    else:
        cmd = [*tools.magick(), str(current), "-define", "png:compression-level=9",
               "-define", "png:compression-filter=5", str(out)]
    run([cmd], out, src)


def shrink_pdf(src, out, level):
    """Ghostscript rewrites the PDF with its images downsampled and recompressed."""
    preset, dpi = SETTINGS[level]["pdf"]
    run([[
        "gs", "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.5",
        f"-dPDFSETTINGS={preset}", f"-dColorImageResolution={dpi}", f"-dGrayImageResolution={dpi}",
        "-dDetectDuplicateImages=true",
        "-dAutoRotatePages=/None",  # otherwise pages get turned to follow their text
        "-sOutputFile=" + str(out).replace("%", "%%"),  # a lone % would be a page number pattern
        str(src),
    ]], out, src)


def video_scale(side):
    """Limits the shortest side, so portrait videos get the same treatment as landscape
    ones. yuv420p needs even dimensions."""
    if not side:
        return "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    w = f"if(gt(iw,ih),-2,trunc(min({side},iw)/2)*2)"
    h = f"if(gt(iw,ih),trunc(min({side},ih)/2)*2,-2)"
    return f"scale='{w}':'{h}'"


def shrink_video(src, out, level, ext, progress):
    s = SETTINGS[level]
    media = probe(src)
    cmd = ffmpeg(src) + [
        *MAIN_VIDEO, "-map", "0:a?", "-vf", video_scale(s["video_side"]),
        # 10-bit (HDR) phone videos stay 10-bit, otherwise their colours look washed out.
        "-pix_fmt", "yuv420p10le" if "10" in media.pix_fmt else "yuv420p",
    ]
    if ext == "webm":
        cmd += ["-c:v", "libsvtav1", "-crf", str(s["av1_crf"]), "-preset", "8",
                "-c:a", "libopus", "-b:a", f"{s['opus']}k"]
    else:
        cmd += ["-c:v", "libx265", "-crf", str(s["crf"]), "-preset", "medium", "-x265-params", "log-level=error",
                "-c:a", "aac", "-b:a", f"{s['aac']}k"]
    if ext in ("mp4", "mov"):
        cmd += ["-tag:v", "hvc1", *MOV_FLAGS]  # without hvc1, Apple devices refuse to play it
    cmds = [cmd + [str(out)]]
    if ext == ext_of(src):
        # Same container: keep the subtitles, or do without if they can't be copied.
        cmds.insert(0, cmd + ["-map", "0:s?", "-c:s", "copy", str(out)])
    run_ffmpeg(cmds, out, src, media.duration, progress)


def shrink_audio(src, out, level, ext, progress):
    s = SETTINGS[level]
    rate = s["opus"] if ext == "opus" else s["audio"]
    cmd = ffmpeg(src) + ["-map", "0:a:0", "-c:a", AUDIO_CODECS[ext], "-b:a", f"{rate}k"]
    cover = ["-map", "0:v?", "-c:v", "copy", "-disposition:v", "attached_pic"]
    # Keep the album art when there is one, audio only if the format can't hold it.
    run_ffmpeg([cmd + cover + [str(out)], cmd + [str(out)]], out, src, probe(src).duration, progress)


def shrink_office(src, out, level, work):
    """Office files are zip archives: shrink the photos and PNGs inside, copy the rest as
    is. The document sets each picture's size on the page, so fewer pixels don't change
    the layout."""
    try:
        zin = zipfile.ZipFile(src)
    except zipfile.BadZipFile:
        raise StepFailed("not a zip archive (password-protected document?)") from None
    with zin:
        infos = zin.infolist()
        pictures = {}
        for n, info in enumerate(infos):
            ext = ext_of(info.filename)
            if ext in ("jpg", "png") and info.file_size > 32 * 1024:  # skip icons and thumbnails
                folder = work / str(n)
                folder.mkdir()
                pictures[info.filename] = folder / f"in.{ext}"
                pictures[info.filename].write_bytes(zin.read(info))

        def smaller(name):
            pic = pictures[name]
            small = pic.with_name(f"out{pic.suffix}")
            try:
                if pic.suffix == ".png":
                    shrink_png(pic, small, level, pic.parent)
                else:
                    # Pixels and EXIF orientation stay as they are, so it shows exactly as before.
                    shrink_photo(pic, small, level, "jpg", auto_orient=False)
            except StepFailed:
                return None
            return small if small.stat().st_size < pic.stat().st_size else None

        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            replacements = dict(zip(pictures, pool.map(smaller, pictures)))

        # Same entries in the same order (OpenDocument needs "mimetype" first and uncompressed).
        with zipfile.ZipFile(out, "w") as zout:
            for info in infos:
                entry = zipfile.ZipInfo(info.filename, info.date_time)
                entry.compress_type, entry.external_attr = info.compress_type, info.external_attr
                small = replacements.get(info.filename)
                zout.writestr(entry, small.read_bytes() if small else zin.read(info))


def shrink_one(job, progress):
    """(new path, size before, size after), or None when the copy wouldn't be at least
    5% smaller. Raises StepFailed when a tool fails."""
    src = job.src
    with work_dir(src.parent) as work:
        out = work / f"out.{job.ext}"
        if job.type == "photo":
            shrink_photo(src, out, job.level, job.ext)
        elif job.type == "png":
            shrink_png(src, out, job.level, work)
        elif job.type == "pdf":
            shrink_pdf(src, out, job.level)
        elif job.type == "video":
            shrink_video(src, out, job.level, job.ext, progress)
        elif job.type == "audio":
            shrink_audio(src, out, job.level, job.ext, progress)
        else:
            shrink_office(src, out, job.level, work)
        before, after = src.stat().st_size, out.stat().st_size
        if after > before * MIN_GAIN:
            return None
        return publish(out, src, f"{src.stem} (reduced)", job.suffix), before, after


def plan(level, paths):
    """One job per file to reduce, and error messages for the others."""
    jobs, errors = [], []
    for src in paths:
        ext = ext_of(src)
        stype = shrink_type(kind_of(src), ext)
        if not stype:
            errors.append(f"{src.name}: can't reduce this kind of file")
            continue
        missing = tools.missing(SHRINK_ENGINES[stype])
        if missing:
            errors.append(f"{src.name}: needs {', '.join(missing)}, which isn't installed")
            continue
        if stype == "pdf":
            ext = "pdf"
        elif stype == "video" and ext not in VIDEO_CONTAINERS:
            ext = "mp4"
        jobs.append(Job(src, stype, ext, level))
    return jobs, errors


def gain(before, after):
    return f"{format_size(before)} → {format_size(after)} (−{round(100 * (1 - after / before))}%)"


def shrink_main(level, paths):
    jobs, errors = plan(level, paths)
    for error in errors:
        print(f"✗ {error}", file=sys.stderr)
    if not jobs:
        if errors:
            Notifier().failure("Couldn't reduce size", errors)
        return 1 if errors else 0

    # Videos and office files one at a time: x265 uses every core already, and an office file
    # has its pictures reduced in parallel. Everything else is quick, so several files at once.
    heavy = any(job.type in ("video", "office") for job in jobs)
    batch = Batch("Reducing size…", jobs, workers=1 if heavy else WORKERS,
                  announce=len(jobs) > 5 or any(job.type in ("video", "audio", "pdf", "office") for job in jobs))
    reduced, skipped, before, after = [], [], 0, 0

    def work(job):
        return shrink_one(job, lambda percent: batch.progress(job.src.name, percent))

    for job, result, error in batch.results(work):
        name = job.src.name
        if error:
            errors.append(f"{name}: {error}")
            print(f"✗ {name}: {error}", file=sys.stderr)
        elif result is None:
            skipped.append(name)
            print(f"= {name}: already as small as it gets at this level")
        else:
            dst, size_before, size_after = result
            reduced.append(dst)
            before, after = before + size_before, after + size_after
            print(f"{name} → {dst.name}: {gain(size_before, size_after)}")

    what = reduced[0].name if len(reduced) == 1 else f"{len(reduced)} files"
    summary = f"{what}: {gain(before, after)}" if reduced else ""
    if errors:
        batch.notifier.failure(f"{len(errors)} problem(s) reducing size", errors, before=summary)
        return 1
    if not reduced:
        what = skipped[0] if len(skipped) == 1 else f"these {len(skipped)} files"
        batch.notifier.send("Already as small as it gets", f"Couldn't make {what} at least 5% smaller",
                            "dialog-information")
        return 0
    if skipped:
        summary += f"\n{len(skipped)} already as small as they get, left alone"
    batch.notifier.send("Size reduced", summary, "emblem-ok-symbolic")
    return 0
