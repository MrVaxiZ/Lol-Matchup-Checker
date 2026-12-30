"""The "new version available" pop-up: update now, skip this version, or later.

It never gets in the way: not during champ select (you have ~20 seconds there), not during a game and not while
results are loading. If one of them starts while it's open, it goes away and comes back afterwards. The same goes for
the download's progress, for what went wrong, and above all for the restart.
"""

from __future__ import annotations

import sys
import threading
import time
import tkinter as tk
from collections.abc import Callable
from pathlib import Path

from . import __version__, single, updater
from .gui import C, FlatButton, note_error

CHECK_AFTER_MS = 1500  # after the window is up, so it doesn't slow the start down
CHECK_EVERY_MS = 15 * 60_000  # the app can be open all day (GitHub allows 60 questions an hour)
RETRY_MS = 2 * 60_000  # GitHub didn't answer, or the internet wasn't there yet
RECENT_SECONDS = 60  # asked just now: no need to ask again when the window is opened
TICK_MS = 400


class Updates:
    def __init__(self, app):
        self.app = app
        self.release: updater.Release | None = None
        self.exe = Path(sys.executable)
        self.card: tk.Frame | None = None
        self.state = "idle"  # idle, waiting (to be shown), offer, downloading, ready (to install), installing,
        # installed (to restart), failed (to be shown), error
        self.problem = ""
        self.turn = 0  # only the latest _tick goes on
        self.cancel = threading.Event()
        self.put_off = ""  # "Later": not again before the app is started again or there's an even newer one
        self.asked_at = float("-inf")
        self.tidied = self.retrying = False
        app.root.after(CHECK_AFTER_MS, self._regularly)

    def _regularly(self) -> None:
        self.check()
        self.app.root.after(CHECK_EVERY_MS, self._regularly)

    def check(self, tell: Callable[[str], None] | None = None) -> None:
        """Ask GitHub, unless there's already something on the screen or on its way.
        tell: asked by hand. Gets "newest", "found" or "failed", and versions you skipped count too."""
        if self.state in ("idle", "waiting"):
            self.asked_at = time.monotonic()
            threading.Thread(target=self._check, args=(tell,), daemon=True).start()
        elif tell:
            tell("found")

    def _retry(self) -> None:
        if not self.retrying:
            self.retrying = True

            def again() -> None:
                self.retrying = False
                self.check()
            self.app.root.after(RETRY_MS, again)

    def window_opened(self) -> None:
        """Also when you start the app although it's already running: then only its window comes to the front."""
        if time.monotonic() - self.asked_at > RECENT_SECONDS:
            self.check()

    def _check(self, tell: Callable[[str], None] | None = None) -> None:  # in the background
        first, self.tidied = not self.tidied, True
        if first and updater.can_replace_itself():
            updater.discard(self.exe)  # a download that was interrupted last time
        try:
            release = updater.find_update(__version__)
            self.app.events.put(("update", "checked", ("found" if release else "newest", release, tell)))
        except Exception:  # noqa: BLE001 - offline, GitHub down...
            self.app.events.put(("update", "checked", ("failed", None, tell)))
        if first and updater.can_replace_itself():
            updater.clean_up(self.exe)

    # ---- what happens when

    def handle(self, what: str, value) -> None:
        """Events from the background threads, in the window's thread."""
        if what == "checked":
            result, release, tell = value
            if release:
                if tell:  # you asked: then "skip" and "later" don't count any more
                    self.put_off = ""
                    self.app.settings.put("skip_version", None)
                self.handle("found", release)
            elif result == "failed" and not tell:
                self._retry()
            if tell:
                tell(result)
        elif what == "found":
            self.release = value
            self.app.paint_update_link()
            if value.version not in (self.app.settings.data.get("skip_version"), self.put_off):
                self.offer()
        elif what == "newer":  # than the one in the pop-up
            self.release = value
            self.app.paint_update_link()
            if self.state == "downloading" and not self.busy():
                self._show_progress()
        elif what == "progress" and self.state == "downloading" and self.card is not None:
            done, total = value
            self.status.configure(text=f"Downloading…  {done / 1e6:.0f} of {total / 1e6:.0f} MB" if total else "Downloading…")
            self.bar.place(relx=0, rely=0, relheight=1, relwidth=min(1.0, done / total) if total else 0)
        elif what == "downloaded":
            if self.state != "downloading":  # cancelled at the very last moment
                updater.discard(self.exe)
                return
            self.new, self.state = value, "ready"
            self._tick()
        elif what == "installed" and self.state == "installing":
            self.state = "installed"
            self._tick()
        elif what == "failed" and self.state in ("downloading", "installing"):
            self.problem, self.state = value, "failed"
            note_error(updater.UpdateError, updater.UpdateError(f"update from {__version__} to {self.release.version}, {self.exe}: {value}"), None)
            self._tick()

    def busy(self) -> bool:
        """Something more important is on the screen, or the window is hidden in the tray."""
        live = self.app.live
        return self.app.running or self.app.hidden or bool(live and (live.draft or live.phase == "ChampSelect" or live.playing()))

    def later(self) -> str:
        """When it's shown, if not now."""
        return "after your game" if self.app.live and self.app.live.playing() else "after champ select"

    def offer(self) -> None:
        if self.state == "idle" and self.release:  # (waiting: it's shown as soon as it can be)
            self.state = "waiting"
            self._tick()

    def _tick(self) -> None:
        self.turn += 1
        turn, busy = self.turn, self.busy()
        if self.state == "waiting" and not busy:
            self._show_offer()
        elif self.state == "offer" and busy:
            self.close("waiting")
        elif self.state == "downloading":
            if busy:
                self._hide()  # it goes on in the background
            elif self.card is None:
                self._show_progress()
        elif self.state == "ready":
            if not busy:
                return self._finish()
            self._hide()  # downloaded, but don't restart in the middle of champ select or a game
        elif self.state == "installed":
            if not busy:
                return self._restart()
            self._hide()
        elif self.state == "failed":
            if not busy:
                return self._error(self.problem)
            self._hide()
        if self.state in ("waiting", "offer", "downloading", "ready", "installed", "failed"):
            self.app.root.after(TICK_MS, lambda: turn == self.turn and self._tick())

    def skip(self) -> None:
        self.app.settings.put("skip_version", self.release.version)
        self.close()

    def close(self, state: str = "idle") -> None:
        self.cancel.set()
        if state == "idle" and self.release:
            self.put_off = self.release.version
        self.state = state
        self._hide()

    def update(self) -> None:
        self.state = "downloading"
        self.cancel = cancel = threading.Event()
        self._show_progress()
        self._tick()
        put, release = self.app.events.put, self.release

        def work() -> None:
            newest = release
            try:  # the pop-up may have been open, or put off, since before the latest release
                newest = updater.find_update(release.version) or release
            except Exception:  # noqa: BLE001 - then the one we know about
                pass
            if newest is not release and not cancel.is_set():
                put(("update", "newer", newest))
            try:
                new = updater.download(newest, self.exe, lambda *p: put(("update", "progress", p)), cancel.is_set)
                put(("update", "downloaded", new))
            except updater.Cancelled:
                pass
            except updater.UpdateError as exc:
                put(("update", "failed", str(exc)))
            except Exception as exc:  # noqa: BLE001
                put(("update", "failed", f"The update failed ({exc})."))

        threading.Thread(target=work, daemon=True).start()

    def _finish(self) -> None:
        self.state = "installing"
        self._show_installing()

        def work() -> None:  # it may have to wait for a virus scanner
            try:
                updater.install(self.new, self.exe)
                self.app.events.put(("update", "installed", None))
            except Exception as exc:  # noqa: BLE001
                self.app.events.put(("update", "failed", str(exc) or type(exc).__name__))
        threading.Thread(target=work, daemon=True).start()

    def _restart(self) -> None:
        self.app.save_everything()  # the new version reads it when it starts
        single.release()  # or the new version would see this one still closing, and close itself
        try:
            updater.start(self.exe)
        except OSError:
            single.claim(0)
            return self._error(f"Version {self.release.version} is installed. Close the app and start it again to use it.")
        self.app.quit()

    def open_page(self) -> None:
        import webbrowser

        webbrowser.open(self.release.page)

    # ---- drawing

    def _hide(self) -> None:
        if self.card is not None:
            self.card.destroy()
            self.card = None

    def _new_card(self, title: str) -> tk.Frame:
        self._hide()
        px, f = self.app.px, self.app.f
        self.card = tk.Frame(self.app.root, bg=C["panel"], highlightthickness=px(2), highlightbackground=C["gold"])
        self.card.place(relx=0.5, rely=0.45, anchor="center")
        inner = tk.Frame(self.card, bg=C["panel"])
        inner.pack(padx=px(28), pady=px(22))
        tk.Label(inner, text=title, font=f["h1"], fg=C["gold"], bg=C["panel"]).pack(anchor="w")
        return inner

    def _text(self, parent, text: str) -> tk.Label:
        lbl = tk.Label(parent, text=text, font=self.app.f["body"], fg=C["text"], bg=C["panel"], justify="left",
                       wraplength=self.app.px(440))
        lbl.pack(anchor="w", pady=(self.app.px(8), 0))
        return lbl

    def _buttons(self, parent, *buttons) -> None:
        px, f = self.app.px, self.app.f
        row = tk.Frame(parent, bg=C["panel"])
        row.pack(fill="x", pady=(px(18), 0))
        for text, command, style in buttons:
            if style == "main":
                b = FlatButton(row, text, command, bg=C["gold"], fg="#10151a", hover="#e0c48a", font=f["btn"], padx=px(16))
            elif style == "normal":
                b = FlatButton(row, text, command, font=f["btn"], padx=px(16))
            else:
                b = FlatButton(row, text, command, bg=C["panel"], fg=C["muted"], font=f["body"], padx=px(10))
            b.pack(side="left", padx=(0, px(8)))

    def _show_offer(self) -> None:
        self.state = "offer"
        r = self.release
        box = self._new_card(f"Version {r.version} is available")
        if updater.can_replace_itself():
            size = f" ({r.size / 1e6:.0f} MB)" if r.size else ""
            self._text(box, f"You have {__version__}. Update now? The app downloads the new version{size}, replaces "
                            "itself and restarts. Your champions and settings stay.")
            main = ("Update now", self.update, "main")
        else:
            self._text(box, f"You have {__version__}, running from the source code, so it can't replace itself.")
            main = ("Open download page", lambda: (self.open_page(), self.close()), "main")
        self._buttons(box, main, ("Skip this version", self.skip, "normal"), ("Later", self.close, "link"),
                      ("What's new ↗", self.open_page, "link"))

    def _show_progress(self) -> None:
        px = self.app.px
        box = self._new_card(f"Updating to {self.release.version}")
        self.status = self._text(box, "Downloading…")
        track = tk.Frame(box, bg=C["card"], height=px(8), width=px(440))
        track.pack(anchor="w", pady=(px(12), 0))
        self.bar = tk.Frame(track, bg=C["gold"])
        self._buttons(box, ("Cancel", self.close, "normal"))

    def _show_installing(self) -> None:
        self._text(self._new_card(f"Updating to {self.release.version}"), "Installing… The app restarts in a moment.")

    def _error(self, message: str) -> None:
        self.state = "error"
        box = self._new_card("The update didn't finish")
        self._text(box, message + ("" if "installed." in message else " The version you have still works."))
        self._buttons(box, ("Open download page", lambda: (self.open_page(), self.close()), "main"),
                      ("Close", self.close, "normal"))
