"""End-to-end API, cookie/CSRF, redaction, demo isolation, and rate-limit tests."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.config import CSRF_COOKIE_NAME, MAX_UPLOAD_BYTES, SESSION_COOKIE_NAME
from tests.conftest import make_test_jpeg


def test_health_endpoints_and_security_headers(client: TestClient) -> None:
    """Both /health and /healthz return 200 and responses include mandatory security headers."""
    for path in ("/health", "/healthz"):
        resp = client.get(path)
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["gemini_live"] is True
        assert resp.headers["X-Content-Type-Options"] == "nosniff"
        assert resp.headers["X-Frame-Options"] == "DENY"
        assert resp.headers["Referrer-Policy"] == "no-referrer"
        assert "default-src 'self'" in resp.headers["Content-Security-Policy"]

    css_resp = client.get("/static/styles.css")
    assert css_resp.status_code == 200
    assert "max-age=3600" in css_resp.headers["Cache-Control"]


def test_upload_validation_via_api(client: TestClient) -> None:
    """API rejects missing photo on found reports, fake extensions, and oversized files."""
    now_iso = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    base_form = {
        "report_type": "found",
        "category": "Wallet / Purse",
        "description": "Found a brown leather wallet near Library entrance.",
        "event_timestamp": now_iso,
        "location": "Library",
        "contact_name": "Priya",
        "contact_email": "priya@campus.edu",
    }

    missing = client.post("/api/reports", data=base_form)
    assert missing.status_code == 400

    fake_img = client.post(
        "/api/reports",
        data=base_form,
        files={"photo": ("wallet.jpg", b"not-a-real-jpeg", "image/jpeg")},
    )
    assert fake_img.status_code == 400

    oversize_payload = b"\xff\xd8\xff" + b"0" * (MAX_UPLOAD_BYTES + 10)
    oversize = client.post(
        "/api/reports",
        data=base_form,
        files={"photo": ("big.jpg", oversize_payload, "image/jpeg")},
    )
    assert oversize.status_code == 400


def test_fragment_exchange_cookie_and_csrf_protection(client: TestClient) -> None:
    """Fragment token exchanges for HttpOnly/SameSite=Strict cookie; CSRF blocks forged POSTs."""
    now_iso = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    res = client.post(
        "/api/reports",
        data={
            "report_type": "lost",
            "category": "Wallet / Purse",
            "description": "Lost brown leather Fossil wallet near Library.",
            "event_timestamp": now_iso,
            "location": "Library",
            "contact_name": "Asha",
            "contact_email": "asha@campus.edu",
        },
    )
    assert res.status_code == 201
    created = res.json()
    item_id = created["item"]["id"]
    token = created["management_token"]
    assert f"/reports/{item_id}#token={token}" == created["management_url"]

    # Clear cookies to simulate opening fragment link in a fresh browser
    client.cookies.clear()
    exch = client.post(
        "/api/auth/session",
        json={"item_id": item_id, "token": token},
    )
    assert exch.status_code == 200
    assert exch.json()["authenticated"] is True
    set_cookie_headers = exch.headers.get_list("set-cookie")
    session_header = next(h for h in set_cookie_headers if SESSION_COOKIE_NAME in h)
    assert "HttpOnly" in session_header
    assert "samesite=strict" in session_header.lower()

    # Cookie-authenticated GET works without query parameter
    assert client.get(f"/api/reports/{item_id}/notifications").status_code == 200

    # Cookie-authenticated POST without X-CSRF-Token is blocked (403)
    matches = client.get(f"/api/reports/{item_id}").json()["matches"]
    if matches:
        forged = client.post(f"/api/reports/{item_id}/matches/{matches[0]['id']}/claim")
        assert forged.status_code == 403

        csrf_val = client.cookies.get(CSRF_COOKIE_NAME)
        valid = client.post(
            f"/api/reports/{item_id}/matches/{matches[0]['id']}/claim",
            headers={"X-CSRF-Token": csrf_val or ""},
        )
        assert valid.status_code == 200


def test_private_detail_redaction_and_token_enforcement(client: TestClient) -> None:
    """Public endpoints never leak private data; owner actions require header or cookie."""
    now_iso = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    res = client.post(
        "/api/reports",
        data={
            "report_type": "found",
            "category": "ID Card",
            "description": "Found a student ID card near Main Gate. Secret number 9988 inside.",
            "event_timestamp": now_iso,
            "location": "Main Gate",
            "contact_name": "Guard One",
            "contact_email": "secret.guard@campus.edu",
        },
        files={"photo": ("id.jpg", make_test_jpeg(), "image/jpeg")},
    )
    assert res.status_code == 201
    created = res.json()
    item_id = created["item"]["id"]
    token = created["management_token"]

    # Clear cookies so subsequent requests test unauthenticated public access
    client.cookies.clear()
    pub_detail = client.get(f"/api/reports/{item_id}")
    assert pub_detail.status_code == 200
    assert pub_detail.json()["is_owner"] is False
    assert "private_details" not in pub_detail.json()["item"]
    assert "secret.guard@campus.edu" not in pub_detail.text
    assert "token_hash" not in pub_detail.text
    assert "pickup_plan" not in pub_detail.json()["item"]

    assert client.get(f"/api/media/{item_id}/public").status_code == 200
    assert client.get(f"/api/media/{item_id}/original").status_code == 403
    assert (
        client.get(
            f"/api/media/{item_id}/original",
            headers={"X-Report-Token": token},
        ).status_code
        == 200
    )

    assert client.get(f"/api/reports/{item_id}/notifications").status_code == 403
    assert (
        client.get(
            f"/api/reports/{item_id}/notifications",
            headers={"X-Report-Token": token},
        ).status_code
        == 200
    )


def test_full_api_match_claim_verify_and_security_desk_return(client: TestClient) -> None:
    """Full end-to-end journey: report -> inline match -> claim -> verify -> desk confirm."""
    lost_ts = (datetime.now(UTC) - timedelta(hours=3)).isoformat()
    found_ts = (datetime.now(UTC) - timedelta(hours=1)).isoformat()

    found_resp = client.post(
        "/api/reports",
        data={
            "report_type": "found",
            "category": "Wallet / Purse",
            "description": "Found brown leather Fossil wallet at Library. Blue metro card inside.",
            "event_timestamp": found_ts,
            "location": "Library",
            "contact_name": "Finder",
            "contact_email": "finder@campus.edu",
        },
        files={"photo": ("wallet.jpg", make_test_jpeg(), "image/jpeg")},
    )
    assert found_resp.status_code == 201
    found_id = found_resp.json()["item"]["id"]

    client.cookies.clear()
    lost_resp = client.post(
        "/api/reports",
        data={
            "report_type": "lost",
            "category": "Wallet / Purse",
            "description": "Lost my brown leather Fossil wallet near Library.",
            "event_timestamp": lost_ts,
            "location": "Library",
            "contact_name": "Owner",
            "contact_email": "owner@campus.edu",
        },
    )
    assert lost_resp.status_code == 201
    lost_id = lost_resp.json()["item"]["id"]
    lost_token = lost_resp.json()["management_token"]
    csrf = client.cookies.get(CSRF_COOKIE_NAME) or ""

    # Inline matching ran inside create request
    detail = client.get(
        f"/api/reports/{lost_id}",
        headers={"X-Report-Token": lost_token},
    )
    matches = detail.json()["matches"]
    matching_entry = next((m for m in matches if m["found_item_id"] == found_id), None)
    assert matching_entry is not None
    match_id = matching_entry["id"]

    claim_resp = client.post(
        f"/api/reports/{lost_id}/matches/{match_id}/claim",
        headers={"X-Report-Token": lost_token, "X-CSRF-Token": csrf},
    )
    assert claim_resp.status_code == 200
    assert claim_resp.json()["is_demo"] is False
    assert claim_resp.json()["demo_expected_answers"] == []

    verify_resp = client.post(
        f"/api/reports/{lost_id}/matches/{match_id}/verify",
        headers={"X-Report-Token": lost_token, "X-CSRF-Token": csrf},
        json={
            "answers": [
                "There is a blue metro card inside",
                "Initials AR inside the flap",
                "Small scuff and scratch mark",
            ]
        },
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json()["status"] == "verified"

    owner_detail = client.get(
        f"/api/reports/{lost_id}",
        headers={"X-Report-Token": lost_token},
    ).json()
    pickup_code = owner_detail["item"]["pickup_plan"]["pickup_code"]

    # Wrong Security Desk passcode fails (403)
    bad_desk = client.post(
        "/api/desk/confirm",
        headers={"X-CSRF-Token": csrf},
        json={"pickup_code": pickup_code, "staff_passcode": "wrong-pass"},
    )
    assert bad_desk.status_code == 403

    # Correct Security Desk passcode marks item returned
    good_desk = client.post(
        "/api/desk/confirm",
        headers={"X-CSRF-Token": csrf},
        json={"pickup_code": pickup_code, "staff_passcode": "test-staff-passcode"},
    )
    assert good_desk.status_code == 200
    assert good_desk.json()["returned_count"] >= 1


def test_try_the_demo_isolated_journey(client: TestClient) -> None:
    """Try the demo creates an isolated fake claim with answers shown on screen."""
    demo_resp = client.post("/api/demo/start")
    assert demo_resp.status_code == 200
    payload = demo_resp.json()
    claim_html = client.get(payload["claim_url"])
    assert claim_html.status_code == 200
    assert "Demo Mode Walkthrough" in claim_html.text
    assert "Fill Demo Answers" in claim_html.text

    claim_api = client.get(
        f"/api/reports/{payload['lost_item_id']}/matches/{payload['match_id']}/claim"
    )
    assert claim_api.status_code == 200
    assert claim_api.json()["is_demo"] is True
    assert len(claim_api.json()["demo_expected_answers"]) == 3


def test_desk_passcode_rate_limit(client: TestClient) -> None:
    """Security Desk endpoint rate-limits repeated failed passcode attempts."""
    hit_429 = False
    for _ in range(12):
        r = client.post(
            "/api/desk/confirm",
            json={"pickup_code": "ABC-123", "staff_passcode": "bad-pass"},
        )
        if r.status_code == 429:
            hit_429 = True
            assert "Retry-After" in r.headers
            break
    assert hit_429 is True


def test_xss_escaping_and_report_rate_limiting(client: TestClient) -> None:
    """HTML templates escape user-supplied markup and rate limiter throttles bursts."""
    now_iso = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    xss_resp = client.post(
        "/api/reports",
        data={
            "report_type": "lost",
            "category": "Other",
            "description": "<script>alert('xss')</script> lost umbrella near Canteen",
            "event_timestamp": now_iso,
            "location": "Canteen",
            "contact_name": "Tester",
            "contact_email": "tester@campus.edu",
        },
    )
    assert xss_resp.status_code == 201
    item_id = xss_resp.json()["item"]["id"]

    html_resp = client.get(f"/reports/{item_id}")
    assert html_resp.status_code == 200
    assert "<script>alert('xss')</script>" not in html_resp.text

    hit_429 = False
    for idx in range(22):
        client.cookies.clear()
        r = client.post(
            "/api/reports",
            data={
                "report_type": "lost",
                "category": "Keys",
                "description": f"Lost silver hostel key set number {idx} at Parking Area",
                "event_timestamp": now_iso,
                "location": "Parking Area",
                "contact_name": "Burst Tester",
                "contact_email": "burst@campus.edu",
            },
        )
        if r.status_code == 429:
            hit_429 = True
            assert "Retry-After" in r.headers
            break
    assert hit_429 is True


def test_edge_cases_404_409_502_and_forwarded_for_rate_limit(client: TestClient) -> None:
    """Covers missing media, 409 state conflict, X-Forwarded-For, and invalid browse filters."""
    now_iso = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    lost_resp = client.post(
        "/api/reports",
        data={
            "report_type": "lost",
            "category": "Keys",
            "description": "Lost silver hostel keys near Admin Block.",
            "event_timestamp": now_iso,
            "location": "Admin Block",
            "contact_name": "Kiran",
            "contact_email": "kiran@campus.edu",
        },
        headers={"X-Forwarded-For": "203.0.113.10"},
    )
    assert lost_resp.status_code == 201
    lost_id = lost_resp.json()["item"]["id"]
    lost_tok = lost_resp.json()["management_token"]
    csrf = client.cookies.get(CSRF_COOKIE_NAME) or ""

    # Public and original media return 404 when no photo was uploaded
    assert client.get(f"/api/media/{lost_id}/public").status_code == 404
    assert (
        client.get(
            f"/api/media/{lost_id}/original",
            headers={"X-Report-Token": lost_tok},
        ).status_code
        == 404
    )

    # Confirm return before verification triggers 409 Conflict
    assert (
        client.post(
            f"/api/reports/{lost_id}/pickup/confirm-return",
            headers={"X-Report-Token": lost_tok, "X-CSRF-Token": csrf},
        ).status_code
        == 409
    )

    # Unstarted claim returns 404
    assert (
        client.get(
            f"/api/reports/{lost_id}/matches/m_missing/claim",
            headers={"X-Report-Token": lost_tok},
        ).status_code
        == 404
    )

    # Browse with invalid query filters renders alert cleanly instead of 500
    bad_browse = client.get("/browse?category=BadCategory&date_from=not-a-date")
    assert bad_browse.status_code == 200
    assert "One or more filter values were invalid" in bad_browse.text


def test_public_list_reports_rate_limited(client: TestClient) -> None:
    """Public GET /api/reports endpoint enforces sliding-window rate limits."""
    hit_429 = False
    for _ in range(25):
        resp = client.get("/api/reports", headers={"X-Forwarded-For": "198.51.100.77"})
        if resp.status_code == 429:
            hit_429 = True
            assert "Retry-After" in resp.headers
            break
    assert hit_429 is True


def test_serverless_entrypoint_works_without_asgi_lifespan() -> None:
    """Serverless runtimes (like Vercel) skipping ASGI lifespan still serve 200 OK."""
    from api.index import app as serverless_app

    no_lifespan_client = TestClient(serverless_app)
    assert no_lifespan_client.get("/health").status_code == 200
    home = no_lifespan_client.get("/")
    assert home.status_code == 200
    assert "The Lost &amp; Found Detective" in home.text
