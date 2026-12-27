"""The live screen during a game: what to build, and what about the two teams led to it."""

from __future__ import annotations

from collections import Counter

from .builds import Build, Item, Situation, icon_name
from .data import Lane
from .gui import C
from .sheet import Button, Drawing, Frame, Label, Node, paints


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

    def _label(self, parent, text, font="body", fg="text", **kw) -> Node:
        return Label(parent, text=text, font=self.f[font], fg=C[fg], bg=parent.cget("bg"), **kw)

    def _line(self, parent, **pack) -> Node:
        line = Frame(parent, bg=parent.cget("bg"))
        line.pack(**{"anchor": "w", **pack})
        return line

    def like_button(self, head, champ: dict) -> None:
        """"Build like" in the corner of a card: all pros, or one player."""
        _key, name = self.s.like_for(champ["key"])
        status = self.s.status_of(champ["key"])
        mark = self.app.icons.badge(status, self.px(16))

        def menu() -> None:
            b = button.widget
            self.screen.like_menu(b, champ).tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())
        button = Button(head, f"  {name}  ▾" if mark else f"Like: {name or 'all pros'}  ▾", menu, font=self.f["body"],
                        padx=self.px(10), pady=self.px(4), **({"image": mark, "compound": "left"} if mark else {}))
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

    @paints("teams")
    def paint_teams(self, situation: Situation) -> None:
        px, screen = self.px, self.screen
        ours, theirs = screen._team_cards()
        for card, title, color, fighters in ((ours, "Your team", "teal", [situation.me, *situation.allies]),
                                             (theirs, "Enemy team", "red", situation.enemies)):
            screen._team_head(card, title, color)
            strip = screen._team_strip(card)
            lanes = list(Lane)
            if all(f.lane in lanes for f in fighters):  # the same place in both teams is the same lane
                fighters = sorted(fighters, key=lambda f: lanes.index(f.lane))
            for n, fighter in enumerate(fighters[:5]):
                me = fighter is situation.me
                name = fighter.champ["name"]
                cell = screen._player(strip, n, name, "gold" if me else "panel", name, "gold" if me else "text")
                who, status = fighter.known_as
                line = self._line(cell, anchor="center")
                mark = self.app.icons.badge(status, px(14)) if who else None
                if mark:  # you're playing with a pro or streamer
                    Label(line, image=mark, bg=C["panel"], bd=0).pack(side="left", padx=(0, px(4)))
                self._label(line, "you" if me else who if len(who) <= 11 else who[:10] + "…", "small", "gold" if me else "muted").pack(side="left")

    # ---- left: the build

    @paints("left")
    def paint_build(self, state, situation: Situation) -> None:
        px, s, box = self.px, self.s, self.screen.left
        name = situation.me.champ["name"]
        if isinstance(state, Build):
            runes = s.builds.runes
            with_ = f" with {runes.by_id[state.keystone].name}" if state.keystone and runes else ""
            source = " and ".join(([f"{state.pro_games} pro games{with_}"] if state.pro_games else []) + ["u.gg"])
            if state.like:
                source = f"{state.like} first, then {source}"
            head = self.screen._card_head(box, "What to build", source, name,
                                   help_key="build", border="gold")
        else:
            head = self.screen._card_head(box, "What to build", "from pro games and u.gg, fitted to both teams", name,
                                          border="gold")
            self.like_button(head, situation.me.champ)
            text = (f"Loading builds for {name}…" if state == "loading" else
                    f"Couldn't load any builds for {name}. The app tries again by itself in two minutes.")
            self._label(box, text, fg="muted" if state == "loading" else "yellow").pack(anchor="w", padx=px(14), pady=px(8))
            return
        self.like_button(head, situation.me.champ)
        if not s.build_asked:  # one question at a time
            self.screen.ask(box, "This is a build suggestion.", self.screen.keep_builds)
        elif state.behind and not s.behind_asked and state.usual != [r.item for r in state.rows if not r.owned]:
            self.screen.ask(box, "Safer items, as you're behind.", self.screen.keep_behind)
        if state.behind:
            self._behind(box, state)
        if state.next:
            self._next(box, state, next(row for row in state.rows if row.item.id == state.next.id))
        self._then(box, state)

    def _next(self, box, state: Build, row) -> None:
        """What to buy now, bigger than the rest: that's what you look for between two fights."""
        px = self.px
        card = Frame(box, bg=C["card"])
        card.pack(fill="x", padx=px(12), pady=(px(2), px(8)))
        tile = Frame(card, bg=C["gold"], padx=px(2), pady=px(2))
        tile.pack(side="left", padx=(px(10), px(12)), pady=px(10), anchor="n")
        self._picture(tile, row.item, 44)
        text = Frame(card, bg=C["card"])
        text.pack(side="left", fill="x", expand=True, pady=px(8))
        line = self._line(text, fill="x")
        if state.missing_gold is not None and not state.start:
            done = not state.missing_gold
            self._label(line, "you can buy it" if done else f"{state.missing_gold:,} gold to go", "h2", "green" if done else "text").pack(
                side="right", padx=px(12))
        self._label(line, row.item.name, "h1", "gold").pack(side="left")
        self._why(text, row)
        line = self._line(text, pady=(px(6), 0))
        if state.start:
            self._label(line, "Start with", "small", "muted").pack(side="left", padx=(0, px(8)))
            self._items(line, state.start, 22)
        elif state.missing_gold:
            self._label(line, "Buy now", "small", "muted").pack(side="left", padx=(0, px(8)))
            self._items(line, state.buy_now, 22)
            if not state.buy_now:
                self._label(line, "nothing yet, keep farming", "small", "muted").pack(side="left")

    def _then(self, box, state: Build) -> None:
        """The items after that, and what you already have."""
        px = self.px
        grid = Frame(box, bg=C["panel"])
        grid.pack(fill="x", padx=px(8), pady=(0, px(6)))
        grid.grid_columnconfigure(2, weight=1)
        later = [(n, row) for n, row in enumerate(state.rows, start=1) if not row.owned and (not state.next or row.item.id != state.next.id)]
        if later:
            self._label(grid, "Then", "small", "muted").grid(row=0, column=0, columnspan=2, sticky="w", padx=px(6))
            if state.pro_games:
                self._label(grid, f"in {state.like}'s games" if state.own_shares else "pros who build it", "small", "muted").grid(
                    row=0, column=2, columnspan=2, sticky="e", padx=px(8))
        for n, row in later:
            self._label(grid, str(n), "h2", "muted").grid(row=n, column=0, sticky="e", padx=(px(8), px(4)))
            tile = Frame(grid, bg=C["panel"])
            tile.grid(row=n, column=1, pady=px(4), padx=px(4))
            self._picture(tile, row.item, 32)
            cell = Frame(grid, bg=C["panel"])
            cell.grid(row=n, column=2, sticky="we", padx=px(6))
            self._label(cell, row.item.name, "h2").pack(anchor="w")
            self._why(cell, row)
            share = "" if not state.pro_games else "–" if row.pro_share is None else f"{100 * row.pro_share:.0f}%"
            self._label(grid, share, "body", "muted").grid(row=n, column=3, sticky="e", padx=px(8))
        owned = [row.item for row in state.rows if row.owned]
        if owned:
            line = self._line(box, padx=px(14), pady=(0, px(8)))
            self._label(line, "✓ Done", "small", "green").pack(side="left", padx=(0, px(8)))
            for item in owned:
                tile = Frame(line, bg=C["panel"])
                tile.pack(side="left", padx=(0, px(6)))
                self._picture(tile, item, 26)

    def _picture(self, tile, item: Item, size: int) -> None:
        photo = self.item_picture(item, size)
        if photo:
            Label(tile, image=photo, bg=C["card"], bd=0).pack()
        else:
            Frame(tile, bg=C["line"], width=self.px(size), height=self.px(size)).pack()

    def _why(self, cell, row) -> None:
        if not row.core_of and not row.why:
            return
        line = self._line(cell)
        if row.core_of:
            self._label(line, f"{row.core_of}'s core item" + ("  ·  " if row.why else ""), "small", "teal").pack(side="left")
        if row.why:  # the first reason is the important one
            why = "  ·  ".join(row.why) if not row.core_of and sum(map(len, row.why)) < 52 else row.why[0]
            self._label(line, why, "small", "yellow", anchor="w").pack(side="left")

    def _behind(self, box, state: Build) -> None:
        """Your lane opponent is ahead: say so, and what that changes."""
        px, b = self.px, state.behind
        todo = [r.item for r in state.rows if not r.owned]
        if not todo:
            return
        changed = todo != state.usual
        text = (f"{todo[0].name} comes before {state.usual[0].name} now." if todo[0] != state.usual[0] else
                f"After {todo[0].name} come safer or cheaper items." if changed else
                "Your usual items are still the best ones.")
        gap = " and ".join(([f"{b.gold:,} gold"] if b.gold else []) + ([f"{b.levels} level{'s' if b.levels > 1 else ''}"] if b.levels else []))
        line = self._line(box, padx=px(14))
        self._label(line, f"{b.champ['name']} is about {gap} ahead.", "cell", "red").pack(side="left")
        self.screen.help_mark(line, "behind").pack(side="left", padx=px(6))
        self._label(box, text, "small", "muted").pack(anchor="w", padx=px(14), pady=(0, px(8)))

    def _items(self, line, items: list[Item], size: int) -> None:
        for item, count in Counter(items).items():
            photo = self.item_picture(item, size)
            if photo:
                Label(line, image=photo, bg=line.cget("bg"), bd=0).pack(side="left")
            self._label(line, (f"{count}× " if count > 1 else "") + item.name).pack(side="left", padx=(self.px(4), self.px(12)))

    # ---- right: why

    @paints("right")
    def paint_why(self, state, situation: Situation) -> None:
        px, box = self.px, self.screen.right
        self.screen._card_head(box, "What decides it", "what they play and what they buy")
        if not isinstance(state, Build):
            return
        t = state.teams
        physical = round(20 * t.physical) * 5
        line = self._line(box, padx=px(14), pady=(px(2), px(4)))
        self._label(line, "Their damage", "small", "muted").pack(side="left")
        self.screen.help_mark(line, "damage").pack(side="left", padx=px(6))

        def draw(bar, physical: int) -> None:
            width, height = bar.winfo_width(), bar.winfo_height()
            bar.delete("all")
            edge = width * physical / 100
            bar.create_rectangle(0, 0, edge, height, fill="#b5562f", outline="")
            bar.create_rectangle(edge, 0, width, height, fill="#3f6fc4", outline="")
            for share, x, anchor, word in ((physical, px(8), "w", "physical"), (100 - physical, width - px(8), "e", "magic")):
                if share >= 25:
                    bar.create_text(x, height / 2, text=f"{share}% {word}", anchor=anchor, fill="#ffffff", font=self.f["small"])

        Drawing(box, draw, physical, height=px(22), bg=C["card"]).pack(fill="x", padx=px(14))
        grid = Frame(box, bg=C["panel"])
        grid.pack(fill="x", padx=px(9), pady=(px(10), 0))
        grid.grid_columnconfigure(1, weight=1)
        cutter = f"{t.we_have_wounds} already cuts it" if t.we_have_wounds else "nobody on your team cuts it yet"
        lines = [(f"Going {kind}", who, "") for kind, who in t.going.items()]
        lines += [("Hard to kill", list(dict.fromkeys(t.armored + t.resistant + t.healthy)), ""), ("Squishy", t.squishy, ""),
                  ("Healing", t.healers, cutter), ("Shields", t.shielders, ""), ("Stuns", t.stunners, ""), ("Crit", t.crit, "")]
        r = 0
        for what, who, note in lines:
            if not who:
                continue
            self._label(grid, what, "body", "muted").grid(row=r, column=0, sticky="w", padx=px(5), pady=px(5))
            cell = Frame(grid, bg=C["panel"])
            cell.grid(row=r, column=1, sticky="we", padx=px(8), pady=px(5))
            for name in who:  # the names are right above, under the portraits
                photo = self.app.icons.get(name, px(26))
                (Label(cell, image=photo, bg=C["panel"], bd=0) if photo else self._label(cell, name)).pack(side="left", padx=(0, px(5)))
            if note:
                self._label(cell, note, "small", "yellow").pack(side="left", padx=px(6))
            r += 1
        yours = "has a tank" if t.we_have_tank else "has no tank besides you" if self._i_am_tank(situation) else "has no tank"
        self._label(grid, "Your team", "body", "muted").grid(row=r, column=0, sticky="w", padx=px(5), pady=px(5))
        self._label(grid, yours + (f", hardly any {t.we_lack} damage" if t.we_lack else "")).grid(row=r, column=1, sticky="w", padx=px(8), pady=px(5))
        self.failures(box, situation.me.champ)

    @staticmethod
    def _i_am_tank(situation: Situation) -> bool:
        return "Tank" in situation.me.champ.get("tags", ())
