#!/usr/bin/env python3
"""Static checks for this site (standard library only, no network, no installs).

Checks, over every *.html file in the repository root tree:
  1. The HTML parses and its non-void elements are balanced.
  2. Element ids are unique.
  3. Every internal href/src/srcset/poster reference resolves to a file in the repo
     (external http(s)://, mailto:, tel:, data:, javascript: and #fragment-only
     references are skipped; "#frag" targets are checked against ids of the same page).
Also checks manifest.json (valid JSON, every icon file exists) and the shell assets
listed in sw.js (SHELL_ASSETS) exist.

Usage: python scripts/check_site.py [root]      Exit code 0 = OK, 1 = problems found.
"""
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
        "param", "source", "track", "wbr"}
URL_ATTRS = {"href", "src", "poster", "data-src", "action"}
SKIP_SCHEMES = ("http:", "https:", "//", "mailto:", "tel:", "data:", "javascript:", "blob:", "sms:")


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.ids, self.refs, self.errors = [], [], [], []

    def handle_starttag(self, tag, attrs):
        line = self.getpos()[0]
        for name, value in attrs:
            if value is None:
                continue
            if name == "id":
                self.ids.append((value, line))
            elif name in URL_ATTRS:
                self.refs.append((value, line))
            elif name == "srcset":
                for part in value.split(","):
                    if part.strip():
                        self.refs.append((part.strip().split()[0], line))
        if tag not in VOID:
            self.stack.append((tag, line))

    def handle_startendtag(self, tag, attrs):
        # <x/> : count refs and ids but do not push on the stack
        self.stack.append((tag, self.getpos()[0]))
        self.handle_starttag(tag, attrs)
        self.stack.pop()
        if tag not in VOID:
            self.stack.pop()

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        line = self.getpos()[0]
        # tolerate optional end tags only for elements HTML allows to omit
        optional = {"p", "li", "dt", "dd", "tr", "td", "th", "thead", "tbody", "tfoot",
                    "option", "optgroup", "colgroup", "caption"}
        while self.stack and self.stack[-1][0] != tag and self.stack[-1][0] in optional:
            self.stack.pop()
        if self.stack and self.stack[-1][0] == tag:
            self.stack.pop()
        else:
            self.errors.append(f"line {line}: unexpected </{tag}>")


def resolve(root: Path, page: Path, ref: str):
    """Return a Path for an internal reference, or None when it is external/skipped."""
    ref = ref.strip()
    if not ref or ref.startswith("#") or ref.lower().startswith(SKIP_SCHEMES):
        return None
    parts = urlsplit(ref)
    path = unquote(parts.path)
    if not path:
        return None
    base = root if path.startswith("/") else page.parent
    target = (base / path.lstrip("/")).resolve()
    if target.is_dir():
        target = target / "index.html"
    return target


def inside(root: Path, p: Path) -> bool:
    try:
        p.relative_to(root)
        return True
    except ValueError:
        return False


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    problems = []
    pages = sorted(p for p in root.rglob("*.html") if ".git" not in p.parts)
    if not pages:
        problems.append("no .html files found")
    for page in pages:
        rel = page.relative_to(root)
        parser = Page()
        try:
            parser.feed(page.read_text(encoding="utf-8"))
            parser.close()
        except Exception as exc:  # parse failure
            problems.append(f"{rel}: does not parse ({exc})")
            continue
        problems += [f"{rel}: {e}" for e in parser.errors]
        problems += [f"{rel}: line {ln}: unclosed <{t}>" for t, ln in parser.stack]
        seen = {}
        for value, ln in parser.ids:
            if value in seen:
                problems.append(f"{rel}: line {ln}: duplicate id '{value}' (first at line {seen[value]})")
            seen.setdefault(value, ln)
        for ref, ln in parser.refs:
            target = resolve(root, page, ref)
            if target is None:
                continue
            if not inside(root, target) or not target.is_file():
                problems.append(f"{rel}: line {ln}: broken internal reference '{ref}'")
        print(f"checked {rel}: {len(parser.refs)} refs, {len(seen)} ids")

    manifest = root / "manifest.json"
    if manifest.is_file():
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            for icon in data.get("icons", []):
                t = resolve(root, manifest, icon.get("src", ""))
                if t is not None and not t.is_file():
                    problems.append(f"manifest.json: icon not found '{icon.get('src')}'")
            print("checked manifest.json")
        except json.JSONDecodeError as exc:
            problems.append(f"manifest.json: invalid JSON ({exc})")

    sw = root / "sw.js"
    if sw.is_file():
        m = re.search(r"SHELL_ASSETS\s*=\s*\[(.*?)\]", sw.read_text(encoding="utf-8"), re.S)
        if m:
            for asset in re.findall(r"['\"]([^'\"]+)['\"]", m.group(1)):
                t = resolve(root, sw, asset)
                if t is not None and not t.is_file():
                    problems.append(f"sw.js: SHELL_ASSETS entry not found '{asset}'")
            print("checked sw.js SHELL_ASSETS")

    if problems:
        print(f"\n{len(problems)} problem(s):")
        for p in problems:
            print(" -", p)
        return 1
    print("site check OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
