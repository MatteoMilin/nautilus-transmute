"""Command line. The Nautilus menu runs these commands too."""
import argparse
import os
import signal
from pathlib import Path

from . import __version__, tools
from .formats import ALIASES, LEVELS, TARGETS

FORMATS = sorted({ext for targets in TARGETS.values() for ext, _ in targets})


def target_format(name):
    name = name.lower().lstrip(".")
    name = ALIASES.get(name, name)
    if name not in FORMATS:
        raise argparse.ArgumentTypeError(f"unknown format {name!r} (choose from {', '.join(FORMATS)})")
    return name


def formats_help():
    lines = ["formats, by kind of file:"]
    lines += [f"  {kind:<13} {' '.join(ext for ext, _ in targets)}" for kind, targets in TARGETS.items()]
    return "\n".join(lines)


def check():
    """Prints what works and what to install. Returns 1 if the extension can't load at all."""
    print(f"nautilus-transmute {__version__}\n")
    nautilus_python = tools.has_nautilus_python()
    print(f"  {'✓' if nautilus_python else '✗'} Nautilus extension support (nautilus-python)")
    missing = []
    for label, programs in tools.FEATURES:
        lacking = [p for p in programs if not tools.available(p)]
        missing += [p for p in lacking if p not in missing]
        print(f"  {'✗' if lacking else '✓'} {label}" + (f"  (missing: {', '.join(lacking)})" if lacking else ""))
    if missing or not nautilus_python:
        print("\nMenu entries that need a missing program don't show up. To get them all:")
        for hint in tools.install_hints(missing, nautilus_python=not nautilus_python):
            print(f"  {hint}")
    return 0 if nautilus_python else 1


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python3 -m nautilus_transmute",
        description="Convert, reduce and combine files. New files go next to the originals, "
                    "which are never modified or deleted.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    sub = commands.add_parser("convert", help="convert files to another format", epilog=formats_help(),
                              formatter_class=argparse.RawDescriptionHelpFormatter)
    sub.add_argument("format", type=target_format)
    sub.add_argument("files", nargs="+", type=Path)

    sub = commands.add_parser("shrink", help='make smaller copies, named "name (reduced).ext"')
    sub.add_argument("level", choices=LEVELS)
    sub.add_argument("files", nargs="+", type=Path)

    sub = commands.add_parser("combine", help="merge images and PDFs into one PDF, in file name order")
    sub.add_argument("files", nargs="+", type=Path)

    commands.add_parser("check", help="show which features work and what to install")

    args = parser.parse_args(argv)
    if args.command == "check":
        return check()
    not_files = [str(path) for path in args.files if not path.is_file()]
    if not_files:
        parser.error(f"not a file: {', '.join(not_files)}")
    files = [path.absolute() for path in args.files]
    os.environ["PATH"] = tools.PATH
    # Imported here: they need GObject, which `check` doesn't.
    from . import jobs
    for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(signum, jobs.abort)
    if args.command == "convert":
        from .convert import convert_main
        return convert_main(args.format, files)
    if args.command == "shrink":
        from .shrink import shrink_main
        return shrink_main(args.level, files)
    from .convert import combine_main
    return combine_main(files)
