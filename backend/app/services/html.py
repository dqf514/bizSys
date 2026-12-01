from html import escape
from html.parser import HTMLParser
from urllib.parse import urlparse

_ALLOWED_TAGS = {
    "h1", "h2", "h3", "h4", "p", "br", "strong", "b", "em", "i", "u",
    "ul", "ol", "li", "table", "thead", "tbody", "tfoot", "tr", "th", "td",
    "span", "div", "blockquote", "hr", "a",
}
_DROP_CONTENT = {"script", "style", "iframe", "object", "embed", "svg", "math", "template"}
_ATTRIBUTES = {"colspan", "rowspan", "scope", "align", "valign"}


class _Sanitizer(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.drop_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _DROP_CONTENT:
            self.drop_depth += 1
            return
        if self.drop_depth or tag not in _ALLOWED_TAGS:
            return
        kept = []
        for key, value in _attributes_for(tag, attrs):
            kept.append(f' {key}="{escape(value, quote=True)}"')
        self.parts.append(f"<{tag}{''.join(kept)}>")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _DROP_CONTENT:
            return
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in _DROP_CONTENT:
            self.drop_depth = max(0, self.drop_depth - 1)
            return
        if not self.drop_depth and tag in _ALLOWED_TAGS and tag != "br":
            self.parts.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if not self.drop_depth:
            self.parts.append(escape(data))

    def handle_entityref(self, name: str) -> None:
        if not self.drop_depth:
            self.parts.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if not self.drop_depth:
            self.parts.append(f"&#{name};")


def _attributes_for(tag: str, attrs: list[tuple[str, str | None]]):
    for key, value in attrs:
        if key in _ATTRIBUTES and value and value.isdigit():
            yield key, value
        elif key == "align" and value in {"left", "right", "center", "justify"}:
            yield key, value
        elif tag == "a" and key == "href" and value:
            parsed = urlparse(value)
            if parsed.scheme in {"http", "https", "mailto"}:
                yield key, value
        elif tag == "a" and key == "target" and value == "_blank":
            yield key, value
        elif tag == "a" and key == "rel":
            yield key, "noopener noreferrer nofollow"


def sanitize_html(value: str) -> str:
    parser = _Sanitizer()
    parser.feed(value or "")
    parser.close()
    return "".join(parser.parts)
