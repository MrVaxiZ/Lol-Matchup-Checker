"""The live screen during a game: what to build, and what about the two teams led to it."""

from __future__ import annotations

import tkinter as tk
from collections import Counter

from .builds import Build, Item, Situation, icon_name
from .gui import C, FlatButton
from .ugg_data import RANK_LABELS


class CardView:
    """What the build and the rune view share."""

    def __init__(self, screen):
        self.screen, self.app, self.s = screen, screen.app, screen.s
        self.f, self.px = screen.f, screen.px

    def send_icon(self, name: str, data: bytes) -> None:
        self.app.events.put(("icon", name, data))

    def item_picture(self, item: Item, size: int, grey: bool = False):
        photo = self.app.icons.get(icon_name(item), self.px(size), grey=grey)
        if photo is None:
            self.s.builds.icon(item, self.send_icon)
        return photo

    def _label(self, parent, text, font="body", fg="text", **kw) -> tk.Label:
        return tk.Label(parent, text=text, font=self.f[font], fg=C[fg], bg=parent.cget("bg"), **kw)

    def _line(self, parent, **pack) -> tk.Frame:
        line = tk.Frame(parent, bg=parent.cget("bg"))
        line.pack(**{"anchor": "w", **pack})
        return line

    def _ask(self, box, question: str, answer) -> None:
        px = self.px
        outer = tk.Frame(box, bg=C["card"])
        outer.pack(fill="x", padx=px(12), pady=(px(2), px(8)))
        ask = self._line(outer)
        self._label(ask, question).pack(side="left", padx=px(10), pady=px(6))
        FlatButton(ask, "Keep it", lambda: answer(True), bg=C["gold"], fg="#10151a", hover="#e0c48a",
                   font=self.f["btn"], padx=px(12), pady=px(3)).pack(side="left", padx=px(4))
        FlatButton(ask, "Never show it again", lambda: answer(False), bg=C["card"], fg=C["muted"],
                   hover=C["hover"], font=self.f["body"], padx=px(10), pady=px(3)).pack(side="left")
        self._label(outer, "You can turn it on or off later under ⚙ Options.", "small", "muted").pack(
            anchor="w", padx=px(10), pady=(0, px(6)))

    def like_button(self, head, champ: dict) -> None:
        """"Build like" in the corner of a card: all pros, or one player."""
        _key, name = self.s.like_for(champ["key"])
        status = self.s.status_of(champ["key"])
        button = FlatButton(head, f"Like: {name or 'all pros'}  ▾", None, font=self.f["body"], padx=self.px(10), pady=self.px(4))
        if mark := self.app.icons.badge(status, self.px(16)):
            button.configure(image=mark, text=f"  {name}  ▾", compound="left")
        button._command = lambda: self.screen.like_menu(button, champ).tk_popup(
            button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
        button.place(relx=1.0, rely=0.0, anchor="ne")  # over the title's empty end, however long the line below is

    def failures(self, box, champ: dict) -> None:
        """Say so if a site couldn't be read, or has nothing about the chosen player."""
        s, cid = self.s, champ["key"]
        key, name = s.like_for(cid)
        lines = [f"{site} couldn't be read just now, so its numbers are missing." for site in sorted(s.builds.failed)]
        if key and s.builds.ready(cid, key) and not s.builds.setups.get((cid, key)) and not (
                key.startswith("pro:") and any(g.player == name for g in s.builds.pro.get(cid, []))):
            looked = s.builds.looked.get((cid, key), 0)
            lines.append(f"{name} has no games on {champ['name']}" + (f" in the latest {looked} matches" if looked else "")
                         + ": showing all pros.")
        for text in lines:
            self._label(box, text, "small", "yellow").pack(side="bottom", anchor="w", padx=self.px(14), pady=self.px(4))


class BuildView(CardView):
    """Draws into the live screen's team strip and its two cards."""

    def key(self, state, situation: Situation) -> tuple:
        """Changes when there's something new to draw."""
        s = self.s
        cid = situation.me.champ["key"]
        base = (s.build_asked, s.behind_asked, s.like_for(cid), s.status_of(cid), tuple((f.champ["name"], f.known_as) for f in situation.allies + situation.enemies), s.app.rank_text(),
                tuple(sorted(s.builds.failed)))
        if not isinstance(state, Build):
            return base + (state,)
        shown = [r.item for r in state.rows] + state.start + state.buy_now
        b = state.behind
        return base + (b and (b.champ["name"], b.gold, b.levels, tuple(i.id for i in state.usual)), tuple((r.item.id, r.owned, *r.why) for r in state.rows), state.missing_gold, state.pro_games, state.keystone, state.like,
                       tuple(i.id for i in state.start + state.buy_now), str(state.teams),
                       tuple(bool(self.item_picture(i, 32)) for i in shown))

    # ---- top: both teams

    def paint_teams(self, state, situation: Situation) -> None:
        px, box = self.px, self.screen.teams
        for w in box.winfo_children():
            w.destroy()
        notes: dict[str, list[str]] = {}
        if isinstance(state, Build):
            t = state.teams
            for names, word in ((dict.fromkeys(t.armored + t.resistant + t.healthy), "tanky"), (t.healers, "heals"),
                                (t.crit, "crit"), (t.shielders, "shields"), (t.stunners, "stuns")):
                for n in names:
                    notes.setdefault(n, []).append(word)
        for side, title, color, fighters in ((0, "YOUR TEAM", "teal", [situation.me, *situation.allies]),
                                             (1, "ENEMY TEAM", "red", situation.enemies)):
            col = tk.Frame(box, bg=C["panel"])
            col.pack(side="left", fill="x", expand=True, anchor="n", padx=px(10), pady=px(8))
            self._label(col, title, "small", color).pack(anchor="w")
            strip = self._line(col, pady=(px(4), 0))
            for n, fighter in enumerate(fighters):
                me = side == 0 and n == 0
                name = fighter.champ["name"]
                cell = tk.Frame(strip, bg=C["panel"])
                cell.pack(side="left", padx=(0, px(10)), anchor="n")
                self.screen._icon_tile(cell, name, px(40), C["gold"] if me else C["panel"], C["panel"]).pack()
                self._label(cell, name if len(name) <= 13 else name[:12] + "…", "small").pack()
                note = "you" if me else ", ".join(notes.get(name, [])[:2]) if side else ""
                who, status = fighter.known_as
                if who:  # you're playing with a pro or streamer
                    line = self._line(cell, anchor="center")
                    mark = self.app.icons.badge(status, px(15))
                    if mark:
                        tk.Label(line, image=mark, bg=C["panel"], bd=0).pack(side="left", padx=(0, px(4)))
                    self._label(line, who if len(who) <= 14 else who[:13] + "…", "small", "text").pack(side="left")
                if note or not who:
                    self._label(cell, note, "small", "gold" if me else "yellow").pack()

    # ---- left: the build

    def paint_build(self, state, situation: Situation) -> None:
        px, s, box = self.px, self.s, self.screen.left
        name = situation.me.champ["name"]
        rank = RANK_LABELS[s.app.rank_id()]
        if isinstance(state, Build):
            runes = s.builds.runes
            with_ = f" with {runes.by_id[state.keystone].name}" if state.keystone and runes else ""
            source = f"{state.pro_games} pro games{with_}, u.gg ({rank})" if state.pro_games else f"u.gg ({rank})"
            if state.like:
                source = f"{state.like} first, then {source}"
            head = self.screen._card_head(box, f"What to build: {name}", f"from {source}", name,
                                   help_key="build", border="gold")
        else:
            head = self.screen._card_head(box, f"What to build: {name}", "from pro games and u.gg, fitted to both teams", name,
                                          border="gold")
            self.like_button(head, situation.me.champ)
            text = (f"Loading builds for {name}…" if state == "loading" else
                    f"Couldn't load any builds for {name}. The app tries again by itself in two minutes.")
            self._label(box, text, fg="muted" if state == "loading" else "yellow").pack(anchor="w", padx=px(14), pady=px(8))
            return
        self.like_button(head, situation.me.champ)
        if not s.build_asked:
            self._ask(box, "This is a build suggestion. Keep it?", self.screen.keep_builds)
        if state.behind:
            self._behind(box, state)
        if state.start:
            line = self._line(box, padx=px(14), pady=(px(2), px(4)))
            self._label(line, "Start with", fg="muted").pack(side="left", padx=(0, px(8)))
            self._items(line, state.start, 22)
        grid = tk.Frame(box, bg=C["panel"])
        grid.pack(fill="x", padx=px(8), pady=(px(2), px(6)))
        grid.grid_columnconfigure(2, weight=1)
        if state.pro_games:
            self._label(grid, f"In {state.like}'s games" if state.own_shares else "Pros who build it", "small", "muted").grid(
                row=0, column=2, columnspan=2, sticky="e", padx=px(5))
        for r, row in enumerate(state.rows, start=1):
            following = state.next is not None and row.item.id == state.next.id
            self._label(grid, "✓" if row.owned else str(r), "h2", "green" if row.owned else "gold" if following else "muted").grid(
                row=r, column=0, sticky="e", padx=px(5))
            tile = tk.Frame(grid, bg=C["gold"] if following else C["panel"], padx=px(2), pady=px(2))
            tile.grid(row=r, column=1, pady=px(2))
            photo = self.item_picture(row.item, 32, grey=row.owned)
            if photo:
                tk.Label(tile, image=photo, bg=C["card"], bd=0).pack()
            else:
                tk.Frame(tile, bg=C["card"], width=px(32), height=px(32)).pack()
            cell = tk.Frame(grid, bg=C["panel"])
            cell.grid(row=r, column=2, sticky="we", padx=px(6))
            self._label(cell, row.item.name, "h2", "muted" if row.owned else "gold" if following else "text").pack(anchor="w")
            line = self._line(cell)
            if row.core_of:
                self._label(line, f"{row.core_of}'s core item" + ("  ·  " if row.why else ""), "small", "teal").pack(side="left")
            if row.why:
                self._label(line, "  ·  ".join(row.why[:1] if row.core_of else row.why), "small", "yellow", wraplength=px(270 if row.core_of else 400),
                            justify="left").pack(side="left")
            share = "" if not state.pro_games else "–" if row.pro_share is None else f"{100 * row.pro_share:.0f}%"
            self._label(grid, share, "body", "muted").grid(row=r, column=3, sticky="e", padx=px(5))
        if state.next and state.missing_gold is not None and not state.start:
            line = self._line(box, padx=px(14), pady=(px(2), px(8)))
            if not state.missing_gold:
                self._label(line, f"You can buy {state.next.name} now", "h2", "green").pack(side="left")
            else:
                self._label(line, f"{state.missing_gold:,} gold to go", "h2").pack(side="left")
                if state.buy_now:
                    self._label(line, "   Buy now", fg="muted").pack(side="left", padx=(0, px(8)))
                    self._items(line, state.buy_now, 22)

    def _behind(self, box, state: Build) -> None:
        """Your lane opponent is ahead: say so, and what that changes."""
        px, b = self.px, state.behind
        todo = [r.item for r in state.rows if not r.owned]
        if not todo:
            return
        changed = todo != state.usual
        text = (f"So {todo[0].name} comes before {state.usual[0].name} now." if todo[0] != state.usual[0] else
                f"So after {todo[0].name} you get safer or cheaper items first." if changed else
                "Your usual items are still the best ones here.")
        gap = " and ".join(([f"about {b.gold:,} gold"] if b.gold else []) + ([f"{b.levels} level{'s' if b.levels > 1 else ''}"] if b.levels else []))
        line = self._line(box, padx=px(14), pady=(px(2), px(4)))
        self._label(line, f"{b.champ['name']} is {gap} ahead", "h2", "red").pack(side="left")
        self.screen.help_mark(line, "behind").pack(side="left", padx=px(8))
        self._label(box, text, "small", "yellow" if changed else "muted").pack(anchor="w", padx=px(14), pady=(0, px(4)))
        if changed and self.s.build_asked and not self.s.behind_asked:  # one question at a time
            self._ask(box, "This is a catch-up build. Keep it?", self.screen.keep_behind)

    def _items(self, line, items: list[Item], size: int) -> None:
        for item, count in Counter(items).items():
            photo = self.item_picture(item, size)
            if photo:
                tk.Label(line, image=photo, bg=C["panel"], bd=0).pack(side="left")
            self._label(line, (f"{count}× " if count > 1 else "") + item.name).pack(side="left", padx=(self.px(4), self.px(12)))

    # ---- right: why

    def paint_why(self, state, situation: Situation) -> None:
        px, box = self.px, self.screen.right
        self.screen._card_head(box, "What decides it", "what they play and, as the game goes on, what they buy")
        if not isinstance(state, Build):
            return
        t = state.teams
        physical = round(20 * t.physical) * 5
        self._label(box, "THEIR DAMAGE", "small", "muted").pack(anchor="w", padx=px(14), pady=(px(6), px(3)))
        bar = tk.Canvas(box, height=px(22), bg=C["card"], highlightthickness=0)
        bar.pack(fill="x", padx=px(14))

        def draw(_e=None) -> None:
            width, height = bar.winfo_width(), bar.winfo_height()
            bar.delete("all")
            edge = width * physical / 100
            bar.create_rectangle(0, 0, edge, height, fill="#b5562f", outline="")
            bar.create_rectangle(edge, 0, width, height, fill="#3f6fc4", outline="")
            for share, x, anchor, word in ((physical, px(8), "w", "physical"), (100 - physical, width - px(8), "e", "magic")):
                if share >= 25:
                    bar.create_text(x, height / 2, text=f"{share}% {word}", anchor=anchor, fill="#ffffff", font=self.f["small"])

        bar.bind("<Configure>", draw)
        grid = tk.Frame(box, bg=C["panel"])
        grid.pack(fill="x", padx=px(9), pady=(px(10), 0))
        grid.grid_columnconfigure(1, weight=1)
        lines = [("Hard to kill", ", ".join(dict.fromkeys(t.armored + t.resistant + t.healthy)), "")]
        cutter = f"{t.we_have_wounds} already cuts it" if t.we_have_wounds else "nobody on your team cuts it yet"
        lines += [("Healing", ", ".join(t.healers), cutter if t.healers else ""), ("Shields", ", ".join(t.shielders), ""),
                  ("Stuns", ", ".join(t.stunners), ""), ("Crit", ", ".join(t.crit), ""),
                  ("Squishy", ", ".join(t.squishy) if len(t.squishy) < 5 else "all of them", "")]
        yours = "has a tank" if t.we_have_tank else "has no tank besides you" if self._i_am_tank(situation) else "has no tank"
        lines.append(("Your team", yours + (f", hardly any {t.we_lack} damage" if t.we_lack else ""), ""))
        for r, (what, who, note) in enumerate(line for line in lines if line[1]):
            self._label(grid, what, "body", "muted").grid(row=r, column=0, sticky="nw", padx=px(5), pady=px(3))
            cell = tk.Frame(grid, bg=C["panel"])
            cell.grid(row=r, column=1, sticky="we", padx=px(8), pady=px(3))
            self._label(cell, who, "body", wraplength=px(380), justify="left").pack(anchor="w")
            if note:
                self._label(cell, note, "small", "yellow").pack(anchor="w")
        self.failures(box, situation.me.champ)

    @staticmethod
    def _i_am_tank(situation: Situation) -> bool:
        return "Tank" in situation.me.champ.get("tags", ())
