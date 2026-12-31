"""The Options window: everything that can be switched on or off, in one place."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from . import __version__
from .gui import C, FlatButton
from .tips import KINDS
from .window import fit, monitors, on_screen


class Switch(tk.Canvas):
    """An on/off switch that follows a BooleanVar."""

    def __init__(self, parent, var: tk.BooleanVar, px: Callable[[float], int], icons):
        self.var, self.w, self.h, self.icons = var, px(34), px(18), icons
        super().__init__(parent, width=self.w, height=self.h, bg=parent.cget("bg"), highlightthickness=0, cursor="hand2")
        trace = var.trace_add("write", lambda *_a: self.draw())
        self.bind("<Destroy>", lambda _e: var.trace_remove("write", trace))
        self.draw()

    def draw(self) -> None:
        on, w, h = self.var.get(), self.w, self.h
        self.delete("all")
        smooth = self.smooth = self.icons.switch(on, w, h)
        if smooth:
            self.create_image(0, 0, image=smooth, anchor="nw")
            return
        back, knob = (C["gold"], "#10151a") if on else (C["line"], C["muted"])
        self.create_oval(0, 0, h - 1, h - 1, fill=back, outline="")
        self.create_oval(w - h, 0, w - 1, h - 1, fill=back, outline="")
        self.create_rectangle(h / 2, 0, w - h / 2, h - 1, fill=back, outline="")
        gap, x = h * 0.17, w - h if on else 0
        self.create_oval(x + gap, gap, x + h - 1 - gap, h - 1 - gap, fill=knob, outline="")


def help_mark(window, parent, key: str) -> tk.Canvas:
    from .live_gui import HelpTip  # (that one needs this module)
    return HelpTip(window, parent, key, parent.cget("bg")).w


def thrown_away(s) -> list[str]:
    """The kinds of tips in the garbage bin. (A newer version may have saved some that this one doesn't know.)"""
    return [kind for kind in s.garbage if kind in KINDS]


class GarbageBin:
    """The tips you threw away, each with a button to get it back."""

    def __init__(self, options: OptionsWindow):
        self.options, self.s, self.f, self.px = options, options.s, options.f, options.px
        px = self.px
        self.top = top = tk.Toplevel(options.top, bg=C["panel"], highlightthickness=px(1), highlightbackground=C["gold_dim"], highlightcolor=C["gold_dim"])
        top.withdraw()
        top.title("Garbage bin")
        top.transient(options.top)
        top.resizable(False, False)
        top.bind("<Escape>", lambda _e: self.close())
        options._text(top, "Garbage bin", "h1").pack(anchor="w", padx=px(20), pady=(px(16), 0))
        options._text(top, "These tips aren't shown in any game.", "small", "muted").pack(anchor="w", padx=px(20), pady=(0, px(8)))
        self.list = tk.Frame(top, bg=C["panel"])
        self.list.pack(fill="x", padx=px(20))
        bottom = tk.Frame(top, bg=C["panel"])
        bottom.pack(fill="x", padx=px(20), pady=px(16))
        FlatButton(bottom, "Done", self.close, bg=C["gold"], fg="#10151a", hover="#e0c48a", font=self.f["btn"], padx=px(22)).pack(side="right")
        if len(thrown_away(self.s)) > 1:
            FlatButton(bottom, "Bring all back", lambda: self.bring_back(*thrown_away(self.s)), font=self.f["body"], padx=px(12)).pack(side="left")
        self.rows: dict[str, tk.Frame] = {}
        for kind in thrown_away(self.s):
            self.rows[kind] = row = tk.Frame(self.list, bg=C["card"])
            row.pack(fill="x", pady=(0, px(2)))
            options._text(row, KINDS[kind]).pack(side="left", padx=(px(12), px(28)), pady=px(5))
            FlatButton(row, "Bring back", lambda k=kind: self.bring_back(k), bg=C["card"], fg=C["gold"], hover=C["hover"],
                       font=self.f["body"], padx=px(12), pady=px(5)).pack(side="right")
        top.update_idletasks()
        size, over = (top.winfo_reqwidth(), top.winfo_reqheight()), options.top
        x = over.winfo_rootx() + (over.winfo_width() - size[0]) // 2
        y = over.winfo_rooty() + (over.winfo_height() - size[1]) // 3
        x, y = fit(x, y, size, on_screen(over), monitors(over))
        top.geometry(f"+{x}+{y}")
        top.deiconify()
        top.focus_set()

    def bring_back(self, *kinds: str) -> None:
        self.s.garbage = [k for k in self.s.garbage if k not in kinds]
        self.s.save()
        for kind in kinds:
            self.rows.pop(kind).destroy()
        self.options.refresh()
        self.options._redraw()
        if not self.rows:
            self.close()

    def close(self) -> None:
        self.top.destroy()
        if self.options.top.winfo_exists():
            self.options.top.focus_set()


class OptionsWindow:
    def __init__(self, app):
        self.app, self.s, self.f, self.px = app, app.live, app.f, app.px
        px, root = app.px, app.root
        self.top = top = tk.Toplevel(root, bg=C["panel"], highlightthickness=px(1), highlightbackground=C["gold_dim"], highlightcolor=C["gold_dim"])
        top.withdraw()  # until it's complete and in its place
        top.title("Options")
        top.transient(root)
        top.resizable(False, False)
        top.bind("<Escape>", lambda _e: top.destroy())
        self._text(top, "Options", "h1").pack(anchor="w", padx=px(20), pady=(px(16), px(6)))
        body = tk.Frame(top, bg=C["panel"])
        body.pack(fill="both", expand=True, padx=px(20))
        left, right = tk.Frame(body, bg=C["panel"]), tk.Frame(body, bg=C["panel"])
        left.grid(row=0, column=0, sticky="n")
        right.grid(row=0, column=1, sticky="n", padx=(px(36), 0))
        s = self.s
        if s:
            self._section(left, "Suggestions")
            for label, var in (("Champions to ban", s.ban_tips), ("What your team still needs", s.team_tips), ("Runes after you lock in", s.rune_tips),
                               ("Summoner spells next to the runes", s.spell_tips),
                               ("Which skill to max first", s.skill_tips),
                               ("Always import those runes into League", s.rune_import),
                               ("Items during the game", s.build_tips), ("Safer items when you're behind", s.behind_tips),
                               ("Tips for the running game", s.advice_tips),
                               ("Timer when you click a summoner spell", s.spell_timers)):
                self._switch(left, label, var, lambda v=var: self._changed(v))
        self._section(left, "Window")
        if s:
            self._switch(left, "Come to the front when your opponent locks in", s.pop_up, lambda: self._changed(s.pop_up))
            self._switch(left, "Stay on top of other windows", s.on_top, lambda: self._changed(s.on_top))
        if s:
            self._switch(left, "Show Zest, the little orange", s.mascot, lambda: self._changed(s.mascot))
        self._switch(left, "Open the live screen when the app starts", app.start_live, app.save_start_screen)
        self._switch(left, app.tray_text(), app.in_tray, app.tray_changed)

        self._section(right, "Win rates from")
        self.rank = self._choice(right, "Rank", app.rank_text(), lambda b: app.rank_menu(b, self._rank_changed))
        self.likes: list[tuple[dict, FlatButton]] = []
        screen = app.live_screen
        pool = [c for n in s.pool(s.lane()[0]) for c in app.champions if c["name"] == n] if s and s.builds and screen else []
        if pool:
            self._section(right, "Runes and items like")
            for champ in pool[:10]:
                button = self._choice(right, champ["name"], "", lambda b, c=champ: screen.like_menu(b, c, self.refresh), champ["name"])
                self.likes.append((champ, button))
        if s:
            self._section(right, "Garbage bin")
            row = self._row(right)
            self._text(row, "Tips you threw away").pack(side="left")
            help_mark(self, row, "garbage").pack(side="left", padx=(px(6), px(28)))
            self.bin = FlatButton(row, "", self._open_bin, font=self.f["body"], padx=px(10), pady=px(4))
            self.bin.pack(side="right")
        bottom = tk.Frame(top, bg=C["panel"])
        bottom.pack(fill="x", padx=px(20), pady=px(16))
        FlatButton(bottom, "Done", top.destroy, bg=C["gold"], fg="#10151a", hover="#e0c48a", font=self.f["btn"], padx=px(22)).pack(side="right")
        self._text(bottom, f"Version {__version__}", "small", "muted").pack(side="left")
        self.update_btn = FlatButton(bottom, "Check for updates", self._look_for_updates, bg=C["panel"], font=self.f["small"], padx=px(8), pady=px(4))
        self.update_btn.pack(side="left", padx=px(8))
        self.refresh()
        top.update_idletasks()
        x = root.winfo_rootx() + (root.winfo_width() - top.winfo_reqwidth()) // 2
        y = root.winfo_rooty() + (root.winfo_height() - top.winfo_reqheight()) // 3
        x, y = fit(x, y, (top.winfo_reqwidth(), top.winfo_reqheight()), on_screen(root), monitors(root))
        top.geometry(f"+{x}+{y}")
        top.deiconify()
        top.focus_set()

    # ---- parts

    def _text(self, parent, text: str, font: str = "body", fg: str = "text") -> tk.Label:
        return tk.Label(parent, text=text, font=self.f[font], fg=C[fg], bg=parent.cget("bg"))

    def _section(self, parent, title: str) -> None:
        self._text(parent, title, "small", "gold").pack(anchor="w", pady=(self.px(12), self.px(4)))

    def _row(self, parent) -> tk.Frame:
        row = tk.Frame(parent, bg=C["panel"])
        row.pack(fill="x", pady=self.px(4))
        return row

    def _switch(self, parent, label: str, var: tk.BooleanVar, changed: Callable[[], None]) -> None:
        row = self._row(parent)
        text = self._text(row, label)
        text.configure(cursor="hand2")
        text.pack(side="left", padx=(0, self.px(28)))
        switch = Switch(row, var, self.px, self.app.icons)
        switch.pack(side="right")

        def flip(_e) -> None:
            var.set(not var.get())
            changed()
        for w in (text, switch):
            w.bind("<Button-1>", flip)

    def _choice(self, parent, label: str, value: str, menu: Callable[[tk.Widget], tk.Menu], icon: str = "") -> FlatButton:
        row = self._row(parent)
        photo = self.app.icons.get(icon, self.px(24)) if icon else None
        if photo:
            tk.Label(row, image=photo, bg=C["panel"], bd=0).pack(side="left", padx=(0, self.px(8)))
        self._text(row, label).pack(side="left", padx=(0, self.px(28)))
        button = FlatButton(row, f"{value}  ▾", None, font=self.f["body"], padx=self.px(10), pady=self.px(4))
        button._command = lambda: menu(button).tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
        button.pack(side="right")
        return button

    # ---- what happens

    def refresh(self) -> None:
        """Show the players as they're chosen now."""
        for champ, button in self.likes:
            mark = self.app.icons.badge(self.s.status_of(champ["key"]), self.px(16))
            name = self.s.like_for(champ["key"])[1] or "All pros"
            button.configure(text=f"  {name}  ▾" if mark else f"{name}  ▾", image=mark or "", compound="left")
        if self.s:
            many = len(thrown_away(self.s))
            self.bin.configure(text=f"Open ({many})" if many else "Empty", fg=C["text" if many else "muted"])

    def _open_bin(self) -> None:
        if thrown_away(self.s):
            GarbageBin(self)

    def _look_for_updates(self) -> None:
        self.update_btn.configure(text="Checking…")
        self.app.updates.check(self._looked_for_updates)

    def _looked_for_updates(self, result: str) -> None:
        if not self.top.winfo_exists():
            return
        if result == "found" and not self.app.updates.busy():
            self.top.destroy()  # the pop-up is there now
            return
        self.update_btn.configure(text={"newest": "✓ You have the newest version", "failed": "GitHub didn't answer. Try again",
                                        "found": f"Version {self.app.updates.release.version} is out: it's offered {self.app.updates.later()}"
                                        if result == "found" else ""}[result])

    def _redraw(self) -> None:
        if self.app.live_screen:
            self.app.live_screen.redraw()

    def _rank_changed(self) -> None:
        self.rank.configure(text=f"{self.app.rank_text()}  ▾")
        self._redraw()

    def _changed(self, var: tk.BooleanVar) -> None:
        self.s.option_changed(var)
        self._redraw()
