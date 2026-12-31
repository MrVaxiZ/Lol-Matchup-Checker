"""Drawing a part of the window again without it flashing.

A Sheet stands for a frame. Painters describe everything that should be in it, every time from scratch, with
the Frame, Label, ... below, which are used like tkinter's. Sheet.show() then compares that with what's on the
screen and only touches what's different: when your gold changes, one text changes and nothing else is redrawn.
"""

from __future__ import annotations

import functools
import tkinter as tk
from collections.abc import Callable

from .gui import FlatButton

DEFAULTS = {  # what tkinter uses for an option that isn't given
    "pack": {"side": "top", "fill": "none", "expand": False, "anchor": "center", "padx": 0, "pady": 0},
    "grid": {"row": 0, "column": 0, "rowspan": 1, "columnspan": 1, "sticky": "", "padx": 0, "pady": 0},
    "place": {"relx": 0.0, "rely": 0.0, "x": 0, "y": 0, "anchor": "nw"},
}


class Node:
    """One widget as it should be. `widget` is the real one while it's on the screen."""

    def __init__(self, parent: Node | Sheet, make: Callable[[tk.Misc, Node], tk.Widget], key=None, **cfg):
        self.make, self.key, self.cfg = make, (type(self), make if key is None else key), cfg
        self.children: list[Node] = []
        self._shape: tuple | None = None
        self.manager, self.where = "", {}
        self.columns: dict[int, dict] = {}
        self.behind = False  # lies under everything else in the same place
        self.events: dict[str, Callable] = {}
        self.widget: tk.Widget | None = None
        self.now = [self]  # shared with the widget's event handlers: whoever describes the widget now
        self.bound: set[str] = set()
        parent.children.append(self)

    # ---- used like a widget

    def _put(self, manager: str, options: dict) -> None:
        self.manager, self.where = manager, {**DEFAULTS[manager], **options}

    def pack(self, **options) -> None:
        self._put("pack", options)

    def grid(self, **options) -> None:
        self._put("grid", options)

    def place(self, **options) -> None:
        self._put("place", options)

    def grid_columnconfigure(self, column: int, weight: int, uniform: str = "") -> None:
        self.columns[column] = {"weight": weight, "uniform": uniform}

    def bind(self, event: str, handler: Callable) -> None:
        self.events[event] = handler

    def cget(self, option: str):
        return self.cfg[option]

    def everything(self) -> list[Node]:
        return [self, *(n for child in self.children for n in child.everything())]

    def configure(self, **cfg) -> None:
        changed = {k: v for k, v in cfg.items() if k not in self.cfg or self.cfg[k] != v}
        self.cfg.update(changed)
        if self.widget and changed:
            self.widget.configure(**changed)

    # ---- on the screen

    def same(self, other: Node) -> bool:
        """Could the other one's widget show this?"""
        return (self.key == other.key and self.manager == other.manager and self.inside() == other.inside()
                and (self.manager != "grid" or all(self.where[k] == other.where[k] for k in ("row", "column"))))

    def inside(self) -> str:
        """Is there a list or a table in it? One frame can't have both, and an emptied one would keep its size."""
        return next((c.manager for c in self.children if c.manager != "place"), "")

    def shape(self) -> tuple:
        """Compared often, but it doesn't change any more once it's described: worked out only once."""
        if self._shape is None:
            cell = (self.where["row"], self.where["column"]) if self.manager == "grid" else ()
            self._shape = self.key, self.manager, cell, tuple(c.shape() for c in self.children)
        return self._shape

    def create(self, parent: tk.Misc, before: Node | None) -> None:
        self.widget = self.make(parent, self)
        self._bind()
        for column, options in self.columns.items():
            self.widget.grid_columnconfigure(column, **options)
        update(self.widget, [], self.children)
        self._show({"before": before.widget} if before and self.manager == "pack" else {})

    def _show(self, extra: dict) -> None:
        if self.manager:
            getattr(self.widget, self.manager)(**self.where, **extra)

    def _bind(self) -> None:
        for event in self.events.keys() - self.bound:
            self.bound.add(event)
            self.widget.bind(event, lambda e, name=event, now=self.now: now[0].events.get(name, lambda _e: None)(e))

    def take_over(self, old: Node) -> None:
        """Show this in the widget that showed `old` until now."""
        self.widget, self.now, self.bound = old.widget, old.now, old.bound
        old.widget, self.now[0] = None, self
        changed = {k: v for k, v in self.cfg.items() if k not in old.cfg or old.cfg[k] != v}
        for option in old.cfg.keys() - self.cfg.keys():
            changed[option] = self.widget.configure(option)[3]
        if changed:
            self.widget.configure(**changed)
        self._bind()
        for column in self.columns.keys() | old.columns.keys():
            if self.columns.get(column) != old.columns.get(column):
                self.widget.grid_columnconfigure(column, **self.columns.get(column, {"weight": 0, "uniform": ""}))
        update(self.widget, old.children, self.children)
        if self.where != old.where:
            for option in old.where.keys() - self.where.keys():
                self.where[option] = DEFAULTS[self.manager].get(option, 0)
            self._show({})


def update(parent: tk.Misc, old: list[Node], new: list[Node]) -> None:
    """Make the widgets of `old` show `new`."""
    kept = _pairs(old, new)
    following = None
    for node, before in zip(reversed(new), reversed(kept)):  # from the end, so there's always a next one to go before
        if before:
            node.take_over(before)
        else:
            node.create(parent, following)
        if node.manager == "pack":
            following = node
    for node in old:
        if node.widget:
            node.widget.destroy()
            _gone(node)
    if None in kept:
        for node in new:
            if node.manager == "place":
                node.widget.lift()  # it lies on top of the others
            elif node.behind:
                node.widget.lower()


def _gone(node: Node) -> None:
    node.widget = None
    for child in node.children:
        _gone(child)


def _pairs(old: list[Node], new: list[Node]) -> list[Node | None]:
    """For each new one the old one whose widget it takes over, in the same order, so nothing has to move.
    What's alike at the start and at the end belongs together; so a line that's added or gone in between
    doesn't change the ones below it."""
    a, b = [n.shape() for n in old], [n.shape() for n in new]
    start = 0
    while start < min(len(a), len(b)) and a[start] == b[start]:
        start += 1
    end = 0
    while end < min(len(a), len(b)) - start and a[-1 - end] == b[-1 - end]:
        end += 1
    middle, at = [], start
    for node in new[start:len(new) - end]:
        found = next((i for i in range(at, len(old) - end) if node.same(old[i])), None)
        middle.append(None if found is None else old[found])
        at = at if found is None else found + 1
    return old[:start] + middle + old[len(old) - end:]


class Sheet:
    """A frame of the window whose content is described anew each time it changes."""

    def __init__(self, widget: tk.Frame):
        self.widget = widget
        self.children: list[Node] = []
        self.shown: list[Node] = []

    def cget(self, option: str):
        return self.widget.cget(option)

    def begin(self) -> None:
        self.children = []

    def show(self) -> None:
        update(self.widget, self.shown, self.children)
        self.shown = self.children
        if not self.children:
            self.widget.configure(width=1, height=1)  # or it would keep its size


def paints(name: str):
    """For a method that describes the whole content of the live screen's sheet with this name."""
    def wrap(paint):
        @functools.wraps(paint)
        def run(self, *args, **kwargs) -> None:
            sheet = getattr(getattr(self, "screen", self), name)
            sheet.begin()
            paint(self, *args, **kwargs)
            sheet.show()
        return run
    return wrap


# ---- what a sheet can have in it

def _frame(parent, node) -> tk.Widget:
    return tk.Frame(parent, **node.cfg)


def _label(parent, node) -> tk.Widget:
    return tk.Label(parent, **node.cfg)


def Frame(parent, **cfg) -> Node:
    return Node(parent, _frame, **cfg)


def Label(parent, **cfg) -> Node:
    return Node(parent, _label, **cfg)


class Button(Node):
    """A FlatButton. Always does what the latest description says."""

    def __init__(self, parent, text: str, command: Callable[[], object], **look):
        super().__init__(parent, lambda p, node: FlatButton(p, text, lambda now=node.now: now[0].command(), **look),
                         key=(text, *sorted((k, str(v)) for k, v in look.items())))
        self.command = command


class Drawing(Node):
    """A canvas: draw(canvas, data) is called again when the data or its size changes."""

    def __init__(self, parent, draw: Callable[[tk.Canvas, object], None], data, **cfg):
        super().__init__(parent, lambda p, node: tk.Canvas(p, highlightthickness=0, **node.cfg), key="canvas", **cfg)
        self.draw, self.data = draw, data
        self.bind("<Configure>", lambda _e: self.draw(self.widget, self.data))

    def take_over(self, old: Drawing) -> None:
        super().take_over(old)
        if self.data != old.data:
            self.draw(self.widget, self.data)


def Other(parent, key, make: Callable[[tk.Misc], tk.Widget]) -> Node:
    """Any other widget. It stays as long as the key is the same."""
    return Node(parent, lambda p, _node: make(p), key=key)
