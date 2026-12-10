"""Server-rendered HTML & WCAG 2.2 AA accessibility tests across every page."""

from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient


class _PageInspector(HTMLParser):
    """Parses rendered HTML to verify landmarks, headings, labels, inputs, and alt text."""

    def __init__(self) -> None:
        super().__init__()
        self.lang: str | None = None
        self.tags: set[str] = set()
        self.headings: list[int] = []
        self.labels_for: set[str] = set()
        self.inputs: list[tuple[str, str | None, str | None]] = []
        self.input_names: set[str] = set()
        self.imgs: list[str | None] = []
        self.has_skip_link: bool = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        self.tags.add(tag)
        if tag == "html":
            self.lang = attr_map.get("lang")
        if tag == "a" and attr_map.get("href") == "#main-content":
            self.has_skip_link = True
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.headings.append(int(tag[1]))
        if tag == "label" and "for" in attr_map and attr_map["for"]:
            self.labels_for.add(attr_map["for"])
        if tag in {"input", "select", "textarea"}:
            name = attr_map.get("name")
            if name:
                self.input_names.add(name)
            if attr_map.get("type") != "hidden":
                self.inputs.append((tag, attr_map.get("id"), attr_map.get("aria-label")))
        if tag == "img":
            self.imgs.append(attr_map.get("alt"))


def _assert_accessible(html: str, expected_heading: str) -> _PageInspector:
    parser = _PageInspector()
    parser.feed(html)
    assert parser.lang == "en"
    assert parser.has_skip_link is True
    for landmark in ("header", "nav", "main", "footer"):
        assert landmark in parser.tags
    assert parser.headings and parser.headings[0] == 1
    for prev, curr in zip(parser.headings, parser.headings[1:], strict=False):
        assert curr <= prev + 1
    for tag, eid, aria_label in parser.inputs:
        assert (eid in parser.labels_for) or bool(aria_label), f"Unlabeled {tag} id={eid}"
    for alt in parser.imgs:
        assert alt is not None and alt.strip()
    assert expected_heading in html
    return parser


@pytest.mark.parametrize(
    ("path", "expected_heading", "expected_fields"),
    [
        ("/", "The Lost &amp; Found Detective", []),
        ("/browse", "Browse Found Items", ["category", "location", "date_from"]),
        (
            "/report/lost",
            "Report a Lost Belonging",
            [
                "category",
                "location",
                "event_timestamp",
                "description",
                "contact_name",
                "contact_email",
            ],
        ),
        (
            "/report/found",
            "Report a Found Belonging",
            [
                "category",
                "location",
                "event_timestamp",
                "description",
                "photo",
                "contact_name",
                "contact_email",
            ],
        ),
        ("/desk", "Campus Security Desk", ["pickup_code", "staff_passcode"]),
    ],
)
def test_public_pages_render_full_html_and_accessibility(
    client: TestClient,
    path: str,
    expected_heading: str,
    expected_fields: list[str],
) -> None:
    """Public pages return 200 with expected headings, form fields, landmarks, and labels."""
    resp = client.get(path)
    assert resp.status_code == 200
    inspector = _assert_accessible(resp.text, expected_heading)
    for field_name in expected_fields:
        assert field_name in inspector.input_names


def test_authenticated_journey_pages_render_full_html(client: TestClient) -> None:
    """Report created, detail, claim, notifications, and pickup pages render server-side HTML."""
    demo_resp = client.post("/api/demo/start")
    assert demo_resp.status_code == 200
    demo_data = demo_resp.json()
    lost_id = demo_data["lost_item_id"]
    match_id = demo_data["match_id"]

    created_page = client.get(f"/reports/{lost_id}/created")
    assert created_page.status_code == 200
    _assert_accessible(created_page.text, "Report Submitted")

    detail_page = client.get(f"/reports/{lost_id}")
    assert detail_page.status_code == 200
    _assert_accessible(detail_page.text, "Wallet / Purse at Library")
    assert "Agent Activity Log Timeline" in detail_page.text

    claim_page = client.get(f"/reports/{lost_id}/claim/{match_id}")
    assert claim_page.status_code == 200
    claim_insp = _assert_accessible(claim_page.text, "Verify Ownership of Wallet / Purse")
    for idx in (1, 2, 3):
        assert f"answer_{idx}" in claim_insp.input_names

    notif_page = client.get(f"/reports/{lost_id}/notifications")
    assert notif_page.status_code == 200
    _assert_accessible(notif_page.text, "Notifications for Wallet / Purse")

    pickup_page = client.get(f"/reports/{lost_id}/pickup")
    assert pickup_page.status_code == 200
    _assert_accessible(pickup_page.text, "Pickup Plan for Wallet / Purse")
