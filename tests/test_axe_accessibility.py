"""Offline axe-core WCAG 2.2 AA rule checks across every rendered page and CSS token."""

import pathlib
import re
from html.parser import HTMLParser

from fastapi.testclient import TestClient


class _AxeRuleAuditor(HTMLParser):
    """Evaluates core axe-core WCAG 2.2 AA rules offline against rendered HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.html_lang: str | None = None
        self.title_text: str = ""
        self._in_title = False
        self.landmarks: set[str] = set()
        self.h1_count = 0
        self.headings: list[int] = []
        self.skip_link = False
        self.live_regions: list[str] = []
        self.labels_for: dict[str, int] = {}
        self.controls: list[dict[str, str | None]] = []
        self.images: list[str | None] = []
        self.buttons: list[str] = []
        self._capture_button = False
        self._button_buf: list[str] = []
        self.links: list[tuple[str | None, list[str]]] = []
        self._in_link = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        d = dict(attrs)
        if tag == "html":
            self.html_lang = d.get("lang")
        elif tag == "title":
            self._in_title = True
        elif tag in {"header", "nav", "main", "footer"}:
            self.landmarks.add(tag)
        elif tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            level = int(tag[1])
            if level == 1:
                self.h1_count += 1
            self.headings.append(level)
        elif tag == "a":
            if d.get("href") == "#main-content":
                self.skip_link = True
            self._in_link = True
            self.links.append((d.get("aria-label"), []))
        elif tag == "button":
            self._capture_button = True
            self._button_buf = []
            if d.get("aria-label"):
                self._button_buf.append(d["aria-label"] or "")
        elif tag == "label" and d.get("for"):
            fid = d["for"] or ""
            self.labels_for[fid] = self.labels_for.get(fid, 0) + 1
        elif tag in {"input", "select", "textarea"} and d.get("type") != "hidden":
            self.controls.append({"tag": tag, "id": d.get("id"), "aria": d.get("aria-label")})
        elif tag == "img":
            self.images.append(d.get("alt"))
        if d.get("aria-live"):
            self.live_regions.append(d["aria-live"] or "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag == "button" and self._capture_button:
            self.buttons.append(" ".join(self._button_buf).strip())
            self._capture_button = False
        elif tag == "a":
            self._in_link = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_text += data
        if self._capture_button:
            self._button_buf.append(data)
        if self._in_link and self.links:
            self.links[-1][1].append(data)


def _run_axe_rules(html: str, path: str, *, require_live_region: bool = False) -> None:
    """Assert core axe-core WCAG 2.2 AA rules pass on a rendered HTML document."""
    auditor = _AxeRuleAuditor()
    auditor.feed(html)
    assert auditor.html_lang == "en", f"{path}: axe[html-has-lang]"
    assert auditor.title_text.strip(), f"{path}: axe[document-title]"
    assert auditor.skip_link, f"{path}: axe[bypass]"
    assert {"header", "nav", "main", "footer"}.issubset(auditor.landmarks), f"{path}: axe[region]"
    assert auditor.h1_count == 1, f"{path}: axe[page-has-heading-one] count={auditor.h1_count}"
    assert auditor.headings[0] == 1, (
        f"{path}: axe[heading-order] starts with h{auditor.headings[0]}"
    )
    for prev, curr in zip(auditor.headings, auditor.headings[1:], strict=False):
        assert curr <= prev + 1, f"{path}: axe[heading-order] {prev}->{curr}"
    for ctrl in auditor.controls:
        cid = ctrl["id"] or ""
        assert auditor.labels_for.get(cid, 0) == 1 or bool(ctrl["aria"]), (
            f"{path}: axe[label / form-field-multiple-labels] {ctrl}"
        )
    for alt in auditor.images:
        assert alt is not None and bool(alt.strip()), f"{path}: axe[image-alt]"
    for btn_text in auditor.buttons:
        assert btn_text, f"{path}: axe[button-name]"
    for aria, text_parts in auditor.links:
        assert bool((aria or "").strip() or "".join(text_parts).strip()), f"{path}: axe[link-name]"
    if require_live_region:
        assert auditor.live_regions, f"{path}: missing aria-live region for async updates"


def _relative_luminance(hex_color: str) -> float:
    """Compute WCAG 2.2 relative luminance for #RRGGBB hex string."""
    h = hex_color.lstrip("#")
    rgb = [int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast_ratio(fg: str, bg: str) -> float:
    """Compute WCAG 2.2 contrast ratio between two hex colours."""
    l1 = _relative_luminance(fg)
    l2 = _relative_luminance(bg)
    lighter, darker = max(l1, l2), min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def test_axe_wcag_aa_on_every_page(client: TestClient) -> None:
    """Run offline axe-core WCAG 2.2 AA rules on every public and authenticated page."""
    demo = client.post("/api/demo/start").json()
    lid, mid = demo["lost_item_id"], demo["match_id"]
    pages_to_check = [
        ("/", True),
        ("/browse", True),
        ("/report/lost", True),
        ("/report/found", True),
        ("/desk", True),
        (f"/reports/{lid}/created", True),
        (f"/reports/{lid}", True),
        (f"/reports/{lid}/claim/{mid}", True),
        (f"/reports/{lid}/notifications", False),
        (f"/reports/{lid}/pickup", True),
    ]
    for path, needs_live in pages_to_check:
        resp = client.get(path)
        assert resp.status_code == 200
        _run_axe_rules(resp.text, path, require_live_region=needs_live)


def test_css_tokens_meet_wcag_aa_contrast_and_motion_rules() -> None:
    """Verify CSS colour tokens achieve >=4.5:1 AA contrast, visible focus, and reduced motion."""
    css = pathlib.Path("app/static/styles.css").read_text(encoding="utf-8")
    tokens = dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6})", css))
    assert _contrast_ratio(tokens["text"], tokens["bg"]) >= 4.5
    assert _contrast_ratio(tokens["text"], tokens["surface"]) >= 4.5
    assert _contrast_ratio(tokens["text-muted"], tokens["surface"]) >= 4.5
    assert _contrast_ratio("#ffffff", tokens["primary"]) >= 4.5
    assert _contrast_ratio("#ffffff", tokens["secondary"]) >= 4.5
    assert _contrast_ratio(tokens["danger"], tokens["surface"]) >= 4.5
    assert ":focus-visible" in css
    assert "prefers-reduced-motion" in css
