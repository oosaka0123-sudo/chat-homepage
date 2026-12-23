"""Static Kyushu Surfer KS social links shared by all HTML publishers."""
from __future__ import annotations

import re

LINKS = (
    ("Instagram", "https://www.instagram.com/kyushusurfer.ks/", '<rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><circle cx="17.5" cy="6.5" r=".8" fill="currentColor"/>'),
    ("Facebook", "https://www.facebook.com/profile.php?id=61598028444039", '<path fill="currentColor" stroke="none" d="M14 22v-9h3l.5-3H14V8c0-1 .3-2 2-2h2V3.3c-.4-.2-1.4-.3-2.5-.3C12.8 3 11 4.7 11 7.8V10H8v3h3v9z"/>'),
    ("Threads", "https://www.threads.com/@kyushusurfer.ks", '<path stroke-linecap="round" d="M19.5 8.2C18.7 4.3 16 2.4 12 2.4c-5.1 0-8.3 3.2-8.3 9.6 0 6.1 3 9.6 8.4 9.6 4.2 0 7-2.2 7-5.6 0-3.3-2.6-5.2-6-5.2-2.6 0-4.4 1.2-4.4 3.1 0 1.7 1.4 2.7 3.1 2.7 2.5 0 4-2 4-5.2 0-3.3-1.5-5.1-4.1-5.1-1.3 0-2.4.5-3.1 1.5"/>'),
    ("X", "https://x.com/minami20001ks", '<path fill="currentColor" stroke="none" d="M18.9 2.2h3.1l-6.8 7.8 8 11.8h-6.3l-4.9-6.9-5.9 6.9H3l7.3-8.4L2.6 2.2H9l4.4 6.2zm-1.1 17.7h1.7L8.2 4H6.4z"/>'),
    ("YouTube", "https://www.youtube.com/@kyusyusurfer", '<rect x="2.5" y="5" width="19" height="14" rx="4"/><path fill="currentColor" stroke="none" d="M10 9l5.5 3L10 15z"/>'),
)


def _render_nav(location: str, items: tuple[tuple[str, str, str], ...]) -> str:
    footer = location == "footer"
    layout = ("display:flex;flex-wrap:wrap;justify-content:center;gap:12px;margin:12px 0"
              if footer else "display:flex;align-items:center;gap:0;flex-shrink:0")
    return (f'<nav data-ks-social="{location}" aria-label="九州サーファーKS公式SNS" style="{layout}">'
            + "".join(f'<a href="{url}" target="_blank" rel="noopener noreferrer" aria-label="{name}" title="{name}" '
                      'style="display:inline-flex;align-items:center;justify-content:center;width:44px;height:44px;'
                      'color:inherit;text-decoration:none">'
                      '<svg aria-hidden="true" focusable="false" width="21" height="21" viewBox="0 0 24 24" '
                      f'fill="none" stroke="currentColor" stroke-width="1.8">{icon}</svg></a>'
                      for name, url, icon in items) + "</nav>")


def navigation(location: str) -> str:
    items = LINKS if location == "footer" else LINKS[:2]
    return _render_nav(location, items)


LEGACY_FOOTER_3 = _render_nav("footer", LINKS[:3]).encode()


def add_social(raw: bytes, home: bool = False) -> bytes:
    footer = re.findall(rb"<footer\b[^>]*>[\s\S]*?</footer>", raw)
    if len(footer) != 1:
        raise ValueError("Expected exactly one footer")
    foot = footer[0]
    nav = navigation("footer").encode()
    if raw.count(b'data-ks-social="footer"') > 1:
        raise ValueError("Duplicate social footer")
    if nav in foot:
        if foot.count(nav) != 1:
            raise ValueError("Duplicate social footer")
    elif LEGACY_FOOTER_3 in foot:
        if foot.count(LEGACY_FOOTER_3) != 1:
            raise ValueError("Duplicate legacy social footer")
        foot_out = foot.replace(LEGACY_FOOTER_3, nav, 1)
        raw = raw.replace(foot, foot_out, 1)
    elif b'data-ks-social="footer"' in raw:
        raise ValueError("Unexpected existing social footer")
    else:
        foot_out = foot.replace(b"</footer>", nav + b"</footer>", 1)
        raw = raw.replace(foot, foot_out, 1)
    if home:
        header = re.findall(rb"<header\b[^>]*>[\s\S]*?</header>", raw)
        if len(header) != 1:
            raise ValueError("Expected one homepage header")
        h = header[0]
        h_nav = navigation("header").encode()
        if h_nav not in h:
            if b'data-ks-social="header"' in raw:
                raise ValueError("Unexpected existing social header")
            anchor = re.search(rb'<div class="ks-header-actions"(?:\s|>)', h)
            if anchor is None:
                raise ValueError("Homepage header actions not found")
            i = anchor.start()
            raw = raw.replace(h, h[:i] + h_nav + h[i:], 1)
    return raw
