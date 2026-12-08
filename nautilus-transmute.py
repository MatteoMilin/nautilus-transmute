"""nautilus-transmute: "Convert to", "Reduce size" and "Combine into one PDF" in the
right-click menu of GNOME Files (Nautilus).

This file only builds the menus. The work runs in a separate process
(python3 -m nautilus_transmute), so long jobs never freeze Nautilus.

https://github.com/MatteoMilin/nautilus-transmute
"""
import os
import shutil
import sys

from gi.repository import GObject, Gio, Nautilus

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:  # nautilus-python adds its extension folders, but don't rely on it
    sys.path.insert(0, HERE)

from nautilus_transmute import menu  # noqa: E402


def python():
    """The interpreter Nautilus embeds, so the worker gets the same GObject bindings."""
    same = os.path.join(sys.base_prefix, "bin", "python%d.%d" % sys.version_info[:2])
    return same if os.access(same, os.X_OK) else "python3"


def own_scope():
    """Command prefix that gives the worker its own systemd scope. Nautilus quits about ten
    seconds after its last window closes, and systemd then stops everything left in its
    unit: a conversion still running would go with it."""
    systemd_run = shutil.which("systemd-run")
    try:
        with open("/proc/self/cgroup") as f:
            under_systemd = "/user@" in f.read()
    except OSError:
        under_systemd = False
    return [systemd_run, "--user", "--scope", "--quiet", "--collect", "--"] if systemd_run and under_systemd else []


OWN_SCOPE = own_scope()


class TransmuteMenuProvider(GObject.GObject, Nautilus.MenuProvider):
    def get_file_items(self, files):
        if not files or any(f.get_uri_scheme() != "file" or f.is_directory() for f in files):
            return []
        selection = [(f.get_location().get_path(), f.get_mime_type()) for f in files]
        return [self.menu_item(entry) for entry in menu.build(selection)]

    def menu_item(self, entry):
        item = Nautilus.MenuItem(name=f"Transmute::{entry.id}", label=entry.label)
        if isinstance(entry, menu.Submenu):
            submenu = Nautilus.Menu()
            for child in entry.entries:
                submenu.append_item(self.menu_item(child))
            item.set_submenu(submenu)
        else:
            item.connect("activate", self.run, entry.args)
        return item

    def run(self, _item, args):
        launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.NONE)
        launcher.set_cwd(HERE)  # where python3 -m finds the package
        launcher.spawnv([*OWN_SCOPE, python(), "-m", "nautilus_transmute", *args])
