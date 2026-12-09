"""Plumbing shared by every action: running the tools, work folders, output names, the
error log and the progress notification."""
import ctypes
import errno
import itertools
import os
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path

from gi.repository import Gio, GLib

from .formats import kind_for_mime

CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "nautilus-transmute"
LOG = CACHE / "errors.log"
LOG_LIMIT = 1024 * 1024  # then it starts over, keeping the previous one as errors.log.old
WORKERS = min(8, os.cpu_count() or 1)
APP_NAME = "Transmute"

try:
    _renameat2 = ctypes.CDLL(None, use_errno=True).renameat2  # glibc 2.28+
    _renameat2.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
except (OSError, AttributeError):
    _renameat2 = None
AT_FDCWD, RENAME_NOREPLACE = -100, 1

_log_lock = threading.Lock()
_work_dirs = set()
logged = False  # whether this run wrote to the log


class StepFailed(Exception):
    """A tool failed. The message is its last line of output; the rest is in the log."""


def kind_of(path):
    """Kind of file (see formats.kind_for_mime), from the content type Nautilus shows."""
    if not path.is_file():
        return None
    try:
        info = Gio.File.new_for_path(str(path)).query_info("standard::content-type", Gio.FileQueryInfoFlags.NONE, None)
    except GLib.Error:
        return None
    return kind_for_mime(Gio.content_type_get_mime_type(info.get_content_type()) or "")


def log(src, cmd, output):
    global logged
    with _log_lock:
        logged = True
        CACHE.mkdir(parents=True, exist_ok=True)
        if LOG.exists() and LOG.stat().st_size > LOG_LIMIT:
            LOG.replace(LOG.with_name("errors.log.old"))
        with LOG.open("a") as f:
            f.write(f"[{time.strftime('%F %T')}] {src}\n$ {' '.join(map(str, cmd))}\n{output.strip()}\n\n")


def failed(src, cmd, output):
    output = output.strip() or "no output file produced"
    log(src, cmd, output)
    return StepFailed(output.splitlines()[-1])


def run(cmds, out, src):
    """Try each command in turn until one produces `out`, and return what it printed.
    Raise StepFailed if none does."""
    for cmd in cmds:
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
        if proc.returncode == 0 and out.exists():
            return proc.stdout
    raise failed(src, cmd, proc.stderr.strip() or proc.stdout)


def run_ffmpeg(cmds, out, src, duration, progress):
    """run() for ffmpeg, reporting the percentage done to progress()."""
    for cmd in cmds:
        with tempfile.TemporaryFile("w+", errors="replace") as stderr:
            proc = subprocess.Popen([cmd[0], "-progress", "pipe:1", "-nostats", *cmd[1:]], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=stderr, text=True, errors="replace")
            shown = 0
            for line in proc.stdout:
                key, _, value = line.strip().partition("=")
                if key == "out_time_us" and value.isdigit() and duration:
                    percent = min(99, int(int(value) / 1e4 / duration))
                    if percent >= shown + 5:
                        shown = percent
                        progress(percent)
            proc.wait()
            if proc.returncode == 0 and out.exists():
                return
            stderr.seek(0)
            output = stderr.read()
    raise failed(src, cmd, output)


@contextmanager
def work_dir(parent):
    """Hidden folder next to the files: the final move is instant, and a failed job never
    leaves a half-written file behind."""
    try:
        work = Path(tempfile.mkdtemp(prefix=".transmute-", dir=parent))
    except OSError as e:
        raise StepFailed(f"can't create files in {parent} ({e.strerror})") from None
    _work_dirs.add(work)
    try:
        yield work
    finally:
        _work_dirs.discard(work)
        shutil.rmtree(work, ignore_errors=True)


def abort(signum, _frame):
    """Signal handler for SIGTERM (logging out, shutting down) and Ctrl+C: removes the
    unfinished work, then quits without waiting for the tools."""
    for work in list(_work_dirs):
        shutil.rmtree(work, ignore_errors=True)
    os._exit(128 + signum)


def publish(out, src, stem, suffix):
    """Moves the finished `out` next to `src` under the first free name among
    `stem + suffix`, `stem (1) + suffix`..., with the original's dates so the two sort
    together, and its permissions. Returns the new path. Nothing that exists can be
    overwritten, not even a file made at the same moment by another program."""
    st = src.stat()
    if not out.is_dir():
        os.chmod(out, st.st_mode & 0o666)  # a private file stays private
    os.utime(out, ns=(st.st_atime_ns, st.st_mtime_ns))
    for n in itertools.count():
        dst = src.parent / (f"{stem}{suffix}" if n == 0 else f"{stem} ({n}){suffix}")
        try:
            move_new(out, dst)
        except FileExistsError:
            continue
        return dst


def move_new(src, dst):
    """Moves `src` to `dst`, or raises FileExistsError if `dst` exists.

    Done in one step, so the file appears whole. Only where the filesystem can't (NFS) is
    the name claimed with an empty file first, then replaced: Nautilus takes that empty
    file for a text document, and keeps thinking so until it restarts."""
    if _renameat2:
        if _renameat2(AT_FDCWD, os.fsencode(src), AT_FDCWD, os.fsencode(dst), RENAME_NOREPLACE) == 0:
            return
        err = ctypes.get_errno()
        if err not in (errno.EINVAL, errno.ENOSYS):  # EINVAL: not supported by this filesystem
            raise OSError(err, os.strerror(err), str(dst))  # FileExistsError for EEXIST
    dst.mkdir() if src.is_dir() else dst.touch(exist_ok=False)
    src.replace(dst)


def format_size(size):
    return GLib.format_size(size)


def error_summary(errors):
    return "\n".join(errors[:5]) + (f"\n…and {len(errors) - 5} more" if len(errors) > 5 else "")


class Notifier:
    """One desktop notification, replaced in place as things progress."""

    def __init__(self):
        self.id = None
        self.broken = False

    def send(self, summary, body="", icon="emblem-synchronizing-symbolic"):
        if self.broken:
            return
        cmd = ["notify-send", "-a", APP_NAME, "-i", icon, "-p"]
        if self.id:
            cmd += ["-r", self.id]
        try:
            proc = subprocess.run([*cmd, "--", summary, body], stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            self.broken = True  # no notify-send, or nothing showing notifications: the work still gets done
            return
        if proc.returncode == 0 and proc.stdout.strip().isdigit():
            self.id = proc.stdout.strip()

    def failure(self, summary, errors, before=""):
        # Failed tools leave their full output in the log.
        body = "\n".join(filter(None, [before, error_summary(errors), f"Details: {LOG}" if logged else ""]))
        self.send(summary, body, "dialog-error")


class Batch:
    """Runs jobs on a thread pool, keeping one notification up to date."""

    def __init__(self, title, jobs, workers=WORKERS, announce=False):
        self.title, self.jobs, self.workers = title, jobs, workers
        self.total, self.done = len(jobs), 0
        self.next_update = 0
        self.notifier = Notifier()
        if announce:
            self.notifier.send(title, f"0/{self.total}")

    def progress(self, name, percent):
        """For long jobs: shows how far along the current file is."""
        if self.notifier.id:
            count = f" ({self.done + 1}/{self.total})" if self.total > 1 else ""
            self.notifier.send(self.title, f"{name}: {percent}%{count}")

    def results(self, work):
        """Runs work(job) on every job. Yields (job, result, error message or None) as each finishes."""
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            futures = {pool.submit(work, job): job for job in self.jobs}
            for future in as_completed(futures):
                job, result, error = futures[future], None, None
                try:
                    result = future.result()
                except Exception as e:  # StepFailed, or a file that vanished, a full disk...
                    error = str(e) or type(e).__name__
                self.done += 1
                yield job, result, error
                # At most once a second: a batch of quick jobs would flood the notification.
                if self.notifier.id and self.done < self.total and time.monotonic() >= self.next_update:
                    self.next_update = time.monotonic() + 1
                    self.notifier.send(self.title, f"{self.done}/{self.total} — {job.src.name}")
