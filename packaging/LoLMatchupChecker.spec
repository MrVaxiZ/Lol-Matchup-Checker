# PyInstaller build recipe for "LoL Matchup Checker.exe". Run build_exe.cmd (or:
#   python -m PyInstaller --noconfirm --clean packaging/LoLMatchupChecker.spec)
# Result: dist/LoL Matchup Checker.exe, a single file you can hand to anyone.
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files

ROOT = Path(SPECPATH).parent

datas, binaries, hiddenimports = [], [], []
# packages with data files / native parts / lazy imports PyInstaller can't see on its own
for package in ("patchright", "scrapling", "browserforge", "apify_fingerprint_datapoints", "curl_cffi", "tld"):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hiddenimports += h
datas += collect_data_files("lol_matchup_checker")  # window icon
hiddenimports += ["lol_matchup_checker.gui", "lol_matchup_checker.live_gui", "lol_matchup_checker.live", "lol_matchup_checker.lcu",
                  "lol_matchup_checker.update_gui", "lol_matchup_checker.updater", "lol_matchup_checker.cli", "lol_matchup_checker.counters",
                  "lol_matchup_checker.ugg_data"]

a = Analysis(
    [str(ROOT / "packaging" / "app_entry.py")],
    pathex=[str(ROOT)],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    # Scrapling's optional IPython shell and AI tools aren't used by this app.
    excludes=["IPython", "mcp", "markdownify", "pytest", "matplotlib", "numpy", "pandas"],
    noarchive=False,
)
# A one-file exe unpacks everything in it on EVERY start, so what isn't needed to run is left out:
SKIP = (
    "playwright/driver/",  # Scrapling imports playwright only for type names; the browser runs through patchright
    "patchright/driver/",  # Node.js, 107 MB: only for the browser fallback, downloaded on first use (browser.py)
    "_tcl_data/tzdata/", "_tcl_data/msgs/",  # ~740 tiny files: Tcl's own time zones and month names
    "PIL/_avif", "PIL/_webp",  # image formats this app never opens (AVIF alone is ~7 MB)
)

def _needed(entry):
    dest = entry[0].replace("\\", "/")
    # .py files are already inside the exe as compiled modules (collect_all adds the sources as well)
    return not dest.startswith(SKIP) and not dest.endswith((".py", ".pyi"))

a.datas = [e for e in a.datas if _needed(e)]
a.binaries = [e for e in a.binaries if _needed(e)]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="LoL Matchup Checker",
    icon=str(ROOT / "packaging" / "icon.ico"),
    console=False,  # GUI app: no black console window
    upx=False,  # UPX-packed exes trigger far more antivirus false positives
    runtime_tmpdir=None,
)
