"""The window for picking a player to build like: everyone known to play the champion, or any Riot ID."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from .builds import BuildData, Player
from .deeplol import SERVERS, account
from .gui import C, FlatButton


class PlayerPicker:
    def __init__(self, app, champ: dict, builds: BuildData, server: str, pick: Callable[[str, str], None]):
        self.app, self.champ, self.builds, self.pick = app, champ, builds, pick
        self.rows: dict[str, Player] = {}
        self.checking: Player | None = None  # looking through this one's latest matches
        self.drawn: tuple | None = None
        f, px, name = app.f, app.px, champ["name"]
        self.top = top = tk.Toplevel(app.root, bg=C["panel"], highlightthickness=px(1), highlightbackground=C["gold_dim"])
        top.title(f"Runes and builds like… ({name})")
        top.transient(app.root)
        top.geometry(f"{px(560)}x{px(600)}+{app.root.winfo_rootx() + px(60)}+{app.root.winfo_rooty() + px(90)}")
        tk.Label(top, text=f"Whose runes and builds on {name}?", font=f["h1"], fg=C["text"], bg=C["panel"]).pack(
            anchor="w", padx=px(16), pady=(px(14), px(2)))
        tk.Label(top, text=f"Everyone here has games on {name}. For anyone else, type a Riot ID like Name#TAG.", font=f["small"],
                 fg=C["muted"], bg=C["panel"]).pack(anchor="w", padx=px(16))
        row = tk.Frame(top, bg=C["panel"])
        row.pack(fill="x", padx=px(16), pady=(px(10), px(2)))
        self.note = tk.Label(top, text="", font=f["small"], fg=C["yellow"], bg=C["panel"], anchor="w", justify="left", wraplength=px(528))
        self.note.pack(fill="x", padx=px(16), pady=(0, px(2)))
        self.text = tk.StringVar(top)
        self.entry = tk.Entry(row, textvariable=self.text, font=f["body"], bg=C["card"], fg=C["text"], insertbackground=C["text"],
                              relief="flat", highlightthickness=px(1), highlightbackground=C["line"], highlightcolor=C["gold"])
        self.entry.pack(side="left", fill="x", expand=True, ipady=px(5))
        self.server = tk.StringVar(top, value=server if server in SERVERS else "EUW")
        self.server_menu = tk.OptionMenu(row, self.server, *SERVERS, command=lambda _v: self.draw())
        self.server_menu.configure(bg=C["card"], fg=C["text"], activebackground=C["hover"], activeforeground=C["text"], font=f["body"],
                                   bd=0, highlightthickness=0, relief="flat")
        self.server_menu["menu"].configure(bg=C["card"], fg=C["text"], activebackground=C["hover"], font=f["body"])

        style = ttk.Style(top)
        style.configure("Players.Treeview", background=C["card"], fieldbackground=C["card"], foreground=C["text"], font=f["body"],
                        rowheight=px(32), borderwidth=0, relief="flat")
        style.map("Players.Treeview", background=[("selected", C["hover"])], foreground=[("selected", C["gold"])])
        style.configure("Players.Treeview.Heading", background=C["panel"], foreground=C["muted"], font=f["small"], relief="flat", borderwidth=0)
        style.map("Players.Treeview.Heading", background=[("active", C["panel"])])
        style.layout("Players.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        middle = tk.Frame(top, bg=C["panel"])
        middle.pack(fill="both", expand=True, padx=px(16))
        bar = ttk.Scrollbar(middle)
        bar.pack(side="right", fill="y")
        self.list = ttk.Treeview(middle, style="Players.Treeview", columns=("team", "server", "games"), selectmode="browse",
                                 yscrollcommand=bar.set)
        for column, label, width, anchor in (("#0", "Player", 230, "w"), ("team", "Team", 80, "w"), ("server", "Server", 80, "w"),
                                             ("games", f"Games on {name}   ", 130, "e")):
            self.list.heading(column, text=label, anchor=anchor)
            self.list.column(column, width=px(width), anchor=anchor, stretch=column == "#0")
        self.list.pack(side="left", fill="both", expand=True)
        bar.configure(command=self.list.yview)

        legend = tk.Frame(top, bg=C["panel"])
        legend.pack(fill="x", padx=px(16), pady=(px(8), 0))
        for status in ("Streamer", "Pro"):
            mark = app.icons.badge(status, px(16))
            if mark:
                tk.Label(legend, image=mark, bg=C["panel"], bd=0).pack(side="left")
            tk.Label(legend, text=status, font=f["small"], fg=C["muted"], bg=C["panel"]).pack(side="left", padx=(px(5), px(14)))
        buttons = tk.Frame(top, bg=C["panel"])
        buttons.pack(fill="x", padx=px(16), pady=px(10))
        self.button = FlatButton(buttons, "Use", self.use, bg=C["gold"], fg="#10151a", hover="#e0c48a", font=f["btn"])
        self.button.pack(side="right")
        FlatButton(buttons, "Cancel", top.destroy, bg=C["panel"], fg=C["muted"], font=f["body"]).pack(side="right", padx=px(6))

        self.text.trace_add("write", lambda *_a: self.typed())
        for widget, event, action in ((self.entry, "<Return>", self.use), (self.list, "<Double-Button-1>", self.use),
                                      (self.list, "<Return>", self.use), (top, "<Escape>", top.destroy)):
            widget.bind(event, lambda _e, a=action: a())
        self.entry.bind("<Down>", lambda _e: (self.list.focus_set(), self.list.event_generate("<Down>")))
        self.draw()
        self.entry.focus_set()
        self.watch()

    def typed(self) -> None:
        self.checking = None
        self.note.configure(text="")
        self.draw()

    def found(self) -> tuple[list[Player], list[Player]]:
        """(who fits what's typed and has games on the champion, known players that fit but don't)."""
        text = self.text.get().strip().lower()
        if "#" in text:
            return [], []
        cid = self.champ["key"]
        shown = [p for p in self.builds.players(cid) if text in p.shown.lower()]
        return shown, [p for p in self.builds.not_seen_on(cid) if text in p.name.lower()] if text and not shown else []

    def draw(self) -> None:
        text = self.text.get().strip()
        self.server_menu.pack(side="left", padx=(self.app.px(8), 0)) if "#" in text else self.server_menu.pack_forget()
        shown, others = self.found()
        if self.drawn != (text, shown):
            self.drawn = (text, shown)
            chosen = self.rows.get(next(iter(self.list.selection()), ""))
            self.list.delete(*self.list.get_children())
            self.rows.clear()
            for p in shown:
                mark = self.app.icons.badge(p.status, self.app.px(18))
                row = self.list.insert("", "end", text=f"   {p.shown}", image=mark or self.app.icons.blank(self.app.px(18)), values=(p.team, p.servers, f"{p.games:,}   "))
                self.rows[row] = p
                if p == chosen:
                    self.list.selection_set(row)
            if self.rows and not self.list.selection():
                self.list.selection_set(next(iter(self.rows)))
        if self.checking or self.note.cget("text").endswith("."):
            return
        name = self.champ["name"]
        if others:
            self.note.configure(text=f"No games on {name} seen from {others[0].name} so far")
        elif text and not shown and "#" not in text:
            self.note.configure(text="Nobody found: type the full Riot ID, Name#TAG")
        else:
            self.note.configure(text="")
        self.button.configure(text="Look for games" if others or "#" in text else "Use")

    def use(self) -> None:
        """Take the player. Someone we haven't seen on the champion is looked up first: nobody without games is taken."""
        if self.checking:
            return
        row = self.rows.get(next(iter(self.list.selection()), ""))
        if row:
            self.top.destroy()
            self.pick(row.key, row.name)
            return
        acc = account(self.text.get(), SERVERS[self.server.get()])
        others = self.found()[1]
        if acc:
            self.checking = Player(f"riot:{acc.platform}:{acc.riot_id}", acc.name)
        elif others:
            self.checking = others[0]
        else:
            return
        self.builds.prefetch_person(self.champ["key"], (self.checking.key, self.checking.name))
        self.note.configure(text=f"Looking through {self.checking.name}'s latest matches…")

    def watch(self) -> None:
        """Pick up what arrives in the background: more players, or the answer to a look-up."""
        if not self.top.winfo_exists():
            return
        if self.checking:
            cid, p = self.champ["key"], self.checking
            answer = self.builds.found_games(cid, p.key)
            if answer:
                self.top.destroy()
                self.pick(p.key, p.name)
                return
            if answer is False:
                self.checking = None
                looked = self.builds.looked.get((cid, p.key), 0)
                self.note.configure(text="DeepLoL couldn't be read just now, try again in a moment." if "DeepLoL" in self.builds.failed else
                                    f"{p.name} has no games on {self.champ['name']} in the latest {looked} matches." if looked else
                                    f"No matches of {p.name} found. Check the name and the server.")
        self.draw()
        self.top.after(250, self.watch)
