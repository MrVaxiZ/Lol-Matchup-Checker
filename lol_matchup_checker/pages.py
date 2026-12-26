"""Reading web pages as a plain list of what's on them, in order."""

from __future__ import annotations

import re
from html.parser import HTMLParser


class Tokens(HTMLParser):
    """Texts, picture descriptions, item picture ids ("#item 3078") and links ("#link /streamer/x").
    Doesn't look at a page's layout, so a redesign of the site doesn't break reading it as easily."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._text = ""  # collected until the next tag: comments can split a text ("17<!-- -->h ago")
        self._skip = 0

    def _flush(self) -> None:
        if text := clean(self._text):
            self.out.append(text)
        self._text = ""

    def handle_starttag(self, tag, attrs):
        self._flush()
        if tag in ("script", "style"):
            self._skip += 1
        for name, value in attrs:
            if not value:
                continue
            if name in ("alt", "title"):
                self.out.append(clean(value))
            elif name in ("src", "data-src") and (m := re.search(r"/item/(\d{4})\D", value)):
                self.out.append(f"#item {m[1]}")
            elif name == "href" and tag == "a":
                self.out.append(f"#link {value}")

    def handle_endtag(self, tag):
        self._flush()
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self._text += data


def clean(text: str) -> str:
    return " ".join(text.replace("\u2019", "'").split())


def read_tokens(page: str) -> list[str]:
    parser = Tokens()
    parser.feed(page)
    parser.close()
    parser._flush()
    return parser.out
