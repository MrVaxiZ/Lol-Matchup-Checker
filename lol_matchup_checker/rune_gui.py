"""The live screen between locking in your champion and the loading screen: which runes to take."""

from __future__ import annotations

from dataclasses import dataclass

from .build_gui import CardView
from .gui import C
from .runes import SHARDS, Advice, Rune, Setup
from .sheet import Frame, Label, paints


@dataclass
class RuneState:
    champ: dict
    advice: Advice | str  # "loading" or "failed"


class RuneView(CardView):
    def key(self, state: RuneState, ans) -> tuple:
        s, advice = self.s, state.advice
        mine = self._matchup(ans)
        base = (state.champ["key"], s.rune_asked, s.like_for(state.champ["key"]), s.status_of(state.champ["key"]),
                (ans.enemy, mine.win_rate, mine.games) if mine else ans.enemy if ans else None, tuple(sorted(s.builds.failed)))
        if not isinstance(advice, Advice):
            return base + (advice,)
        pages = [advice.page, *(p for p, _note in advice.others)]
        shown = [r for tree in {s.builds.runes.by_id[i].tree for i in advice.page.runes} for row in s.builds.runes.rows[tree] for r in row]
        shown += [s.builds.runes.by_id[i] for p in pages[1:] for i in p.runes]
        return base + (str(advice), tuple(bool(self.picture(r, 30)) for r in shown),
                       tuple(bool(self.item_picture(i, 26)) for p in pages for i in self._items_of(p)))

    def picture(self, rune: Rune, size: int, grey: bool = False):
        photo = self.app.icons.get(f"rune {rune.id}", self.px(size), grey=grey)
        if photo is None:
            self.s.builds.rune_icon(rune, self.send_icon)
        return photo

    def _items_of(self, page: Setup) -> list:
        return [i for i in (self.s.builds.items.by_id.get(c) for c in page.items) if i]

    @staticmethod
    def _matchup(ans):
        return next((r for r in ans.picks if r.champion == ans.my_pick), None) if ans and ans.enemy else None

    # ---- left: the page to take

    @paints("left")
    def paint(self, state: RuneState) -> None:
        px, box, name = self.px, self.screen.left, state.champ["name"]
        advice = state.advice
        note = advice.note if isinstance(advice, Advice) else "from pros and u.gg"
        head = self.screen._card_head(box, f"Runes for {name}", note, name, help_key="runes", border="gold")
        self.like_button(head, state.champ)
        if not isinstance(advice, Advice):
            text = f"Loading runes for {name}…" if advice == "loading" else f"Couldn't load any runes for {name}."
            self._label(box, text, fg="muted" if advice == "loading" else "yellow").pack(anchor="w", padx=px(14), pady=px(8))
            return
        if not self.s.rune_asked:
            self._ask(box, "This is a rune suggestion. Keep it?", self.screen.keep_runes)
        runes, page = self.s.builds.runes, advice.page
        grid = Frame(box, bg=C["panel"])
        grid.pack(anchor="w", padx=px(12), pady=(px(2), 0))
        chosen = [runes.by_id[i] for i in page.runes]
        r = 0
        for tree in dict.fromkeys(rune.tree for rune in chosen):
            main = tree == chosen[0].tree
            self._label(grid, runes.trees[tree].upper(), "small", "gold").grid(row=r, column=0, sticky="w", pady=(px(4 if r else 0), px(2)))
            r += 1
            for options in runes.rows[tree] if main else runes.rows[tree][1:]:
                taken = next((o for o in options if o in chosen), None)
                if taken is None:
                    continue  # the row of the second tree nothing is taken from
                strip = Frame(grid, bg=C["panel"])
                strip.grid(row=r, column=0, sticky="w", pady=px(1))
                size = 34 if main and options is runes.rows[tree][0] else 26
                for option in options:  # the whole row as in League, so you find it at a glance
                    on = option is taken
                    tile = Frame(strip, bg=C["gold"] if on else C["panel"], padx=px(2), pady=px(2))
                    tile.pack(side="left", padx=(0, px(4)))
                    photo = self.picture(option, size, grey=not on)
                    if photo:
                        Label(tile, image=photo, bg=C["card"] if on else C["panel"], bd=0).pack()
                    else:
                        Frame(tile, bg=C["card"], width=px(size), height=px(size)).pack()
                self._label(grid, taken.name, "h2").grid(row=r, column=1, sticky="w", padx=(px(12), 0))
                r += 1
        if page.shards:
            line = self._line(box, padx=px(12), pady=(px(6), 0))
            self._label(line, "SHARDS", "small", "gold").pack(side="left", padx=(0, px(10)))
            self._label(line, "  ·  ".join(SHARDS.get(i, "?") for i in page.shards)).pack(side="left")
        self._goes_with(box, page, (px(6), px(6)), px(12))

    def _goes_with(self, box, page: Setup, pady, padx) -> None:
        items = self._items_of(page)
        if not items:
            return
        line = self._line(box, padx=padx, pady=pady)
        self._label(line, "GOES WITH", "small", "gold").pack(side="left", padx=(0, self.px(8)))
        for item in items[:4]:
            photo = self.item_picture(item, 22)
            if photo:
                Label(line, image=photo, bg=line.cget("bg"), bd=0).pack(side="left")
            self._label(line, item.name, "small").pack(side="left", padx=(self.px(4), self.px(10)))

    # ---- right: your matchup, other pages

    @paints("right")
    def paint_other(self, state: RuneState, ans) -> None:
        px, box = self.px, self.screen.right
        mine = self._matchup(ans)
        if mine:
            self.screen._card_head(box, f"You vs {ans.enemy}", "your champion's win rate in this matchup", ans.enemy)
            line = self._line(box, padx=px(14), pady=(px(2), px(6)))
            self._label(line, f"{mine.win_rate:.1f}%", "h1").pack(side="left")
            self.screen.badge(line, mine.rating).pack(side="left", padx=px(10))
            vs = "" if mine.vs_usual is None else f"{mine.vs_usual:+.1f} vs usual  ·  "
            self._label(line, f"{vs}{mine.games:,} games", fg="muted").pack(side="left")
        else:
            self.screen._card_head(box, "Your matchup", "shows up as soon as your lane opponent is known")
        advice = state.advice
        if not isinstance(advice, Advice):
            return
        runes = self.s.builds.runes
        if advice.others:
            self._label(box, "OTHER RUNE PAGES", "small", "gold").pack(anchor="w", padx=px(14), pady=(px(10), px(2)))
        for page, note in advice.others[:3]:
            card = Frame(box, bg=C["panel"])
            card.pack(anchor="w", fill="x", padx=px(14), pady=(px(4), px(6)))
            line = self._line(card)
            for n, rune in enumerate(runes.by_id[i] for i in page.runes):
                photo = self.picture(rune, 32 if n == 0 else 22)
                if photo:
                    Label(line, image=photo, bg=C["panel"], bd=0).pack(side="left", padx=(0, px(6)))
            names = [runes.by_id[i].name for i in page.runes]
            self._label(card, names[0], "h2").pack(anchor="w")
            self._label(card, ", ".join(names[1:]), "small", wraplength=px(480), justify="left").pack(anchor="w")
            self._label(card, note, "small", "muted", wraplength=px(480), justify="left").pack(anchor="w")
            self._goes_with(card, page, (px(3), 0), 0)
        self.failures(box, state.champ)
