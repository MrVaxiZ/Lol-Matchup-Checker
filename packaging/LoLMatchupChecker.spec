# PyInstaller build recipe for "LoL Matchup Checker.exe". Run build_exe.cmd (or:
#   python -m PyInstaller --noconfirm --clean packaging/LoLMatchupChecker.spec)
# Result: dist/LoL Matchup Checker.exe, a single file you can hand to anyone.
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files

ROOT = Path(SPECPATH).parent

# curl_cffi has native parts PyInstaller can't see on its own
datas, binaries, hiddenimports = collect_all("curl_cffi")
datas += collect_data_files("lol_matchup_checker")  # window icon
hiddenimports += ["lol_matchup_checker.gui", "lol_matchup_checker.live_gui", "lol_matchup_checker.live", "lol_matchup_checker.lcu",
                  "lol_matchup_checker.update_gui", "lol_matchup_checker.updater", "lol_matchup_checker.cli", "lol_matchup_checker.counters",
                  "lol_matchup_checker.ugg_data", "lol_matchup_checker.player", "lol_matchup_checker.tray", "lol_matchup_checker.builds",
                  "lol_matchup_checker.build_gui", "lol_matchup_checker.ingame", "lol_matchup_checker.runes", "lol_matchup_checker.rune_gui",
                  "lol_matchup_checker.pages", "lol_matchup_checker.sheet", "lol_matchup_checker.deeplol", "lol_matchup_checker.people_gui", "lol_matchup_checker.options_gui", "lol_matchup_checker.rune_page", "lol_matchup_checker.tips", "lol_matchup_checker.spells", "pystray._win32"]

a = Analysis(
    [str(ROOT / "packaging" / "app_entry.py")],
    pathex=[str(ROOT)],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["IPython", "pytest", "matplotlib", "numpy", "pandas", "lxml", "unittest", "pydoc"],  # optional extras of the libraries
    noarchive=False,
)
# A one-file exe unpacks everything in it on EVERY start, so what isn't needed to run is left out:
SKIP = (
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


def _file_details():
    """What Windows shows under Properties > Details. Without it the .exe looks anonymous, both to
    people and to antivirus programs."""
    import re
    import sys

    if sys.platform != "win32":
        return None
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)

    version = re.search(r'__version__ = "([^"]+)"', (ROOT / "lol_matchup_checker" / "__init__.py").read_text(encoding="utf-8"))[1]
    numbers = tuple(([int(x) for x in version.split(".")] + [0, 0, 0, 0])[:4])
    texts = {
        "CompanyName": "MrVaxiZ",
        "ProductName": "LoL Matchup Checker",
        "FileDescription": "LoL Matchup Checker",
        "FileVersion": version,
        "ProductVersion": version,
        "InternalName": "LoL Matchup Checker",
        "OriginalFilename": "LoL-Matchup-Checker.exe",
        "LegalCopyright": "MrVaxiZ, MIT License",
        "Comments": "Open source: https://github.com/MrVaxiZ/Lol-Matchup-Checker",
    }
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[StringFileInfo([StringTable("040904B0", [StringStruct(k, v) for k, v in texts.items()])]),
              VarFileInfo([VarStruct("Translation", [0x409, 1200])])],
    )


exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="LoL Matchup Checker",
    icon=str(ROOT / "packaging" / "icon.ico"),
    version=_file_details(),
    console=False,  # GUI app: no black console window
    upx=False,  # UPX-packed exes trigger far more antivirus false positives
    runtime_tmpdir=None,
)
