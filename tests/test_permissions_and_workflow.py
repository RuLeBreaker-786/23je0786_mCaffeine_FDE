"""The access-control rules of section 3, exercised through the HTTP API
exactly as curl/Postman would call it (no UI involved)."""
from tests.conftest import pdf, token


def upload(client, who, name="sample_1_digital.pdf"):
    return client.post("/api/pos/upload", headers=who, files={"file": (name, pdf(name), "application/pdf")})


def make_submitted(client, who, name="sample_1_digital.pdf"):
    r = upload(client, who, name)
    assert r.status_code == 201, r.text
    po_id = r.json()["id"]
    r = client.post(f"/api/pos/{po_id}/submit", headers=who)
    assert r.status_code == 200, r.text
    return po_id


# Rule 1: no login -> 401
def test_no_login_is_401(client):
    assert client.get("/api/pos").status_code == 401
    assert client.post("/api/pos/1/approve").status_code == 401
    assert client.get("/api/pos/1", headers={"Authorization": "Bearer forged.token.value"}).status_code == 401


def test_wrong_password_is_401(client):
    r = client.post("/api/auth/login", json={"username": "creator1", "password": "nope"})
    assert r.status_code == 401


# Rule 2: only approvers approve/reject -> 403
def test_creator_cannot_approve(client):
    c1, c2 = token(client, "creator1"), token(client, "creator2")
    po_id = make_submitted(client, c1)
    assert client.post(f"/api/pos/{po_id}/approve", headers=c2).status_code == 403
    assert client.post(f"/api/pos/{po_id}/approve", headers=c1).status_code == 403
    assert client.post(f"/api/pos/{po_id}/reject", headers=c1, json={"reason": "x"}).status_code == 403


# Rule 3: nobody decides their own PO, even with both roles
def test_lead_cannot_approve_own_po(client):
    lead = token(client, "lead1")
    po_id = make_submitted(client, lead)
    r = client.post(f"/api/pos/{po_id}/approve", headers=lead)
    assert r.status_code == 403 and r.json()["error"]["code"] == "own_po"
    assert client.post(f"/api/pos/{po_id}/reject", headers=lead, json={"reason": "x"}).status_code == 403
    # another approver can decide lead1's PO
    assert client.post(f"/api/pos/{po_id}/approve", headers=token(client, "approver1")).status_code == 200


def test_lead_can_approve_others(client):
    po_id = make_submitted(client, token(client, "creator1"))
    assert client.post(f"/api/pos/{po_id}/approve", headers=token(client, "lead1")).status_code == 200


# Rule 4: creators only see/edit their own POs (404 for others)
def test_creator_cannot_see_or_touch_others(client):
    c1, c2 = token(client, "creator1"), token(client, "creator2")
    po_id = upload(client, c1).json()["id"]
    assert client.get(f"/api/pos/{po_id}", headers=c2).status_code == 404
    assert client.put(f"/api/pos/{po_id}", headers=c2, json={"po_number": "HACK-1"}).status_code == 404
    assert client.post(f"/api/pos/{po_id}/submit", headers=c2).status_code == 404
    assert client.get(f"/api/pos/{po_id}/pdf", headers=c2).status_code == 404
    assert client.get("/api/pos?scope=mine", headers=c2).json()["items"] == []
    assert client.get("/api/pos", headers=c2).json()["items"] == []
    # a non-existent id gives the same answer, so ids cannot be probed
    assert client.get("/api/pos/99999", headers=c2).status_code == 404


def test_approver_cannot_see_drafts(client):
    po_id = upload(client, token(client, "creator1")).json()["id"]
    assert client.get(f"/api/pos/{po_id}", headers=token(client, "approver1")).status_code == 404


def test_edit_only_in_draft_or_rejected(client):
    c1 = token(client, "creator1")
    po_id = make_submitted(client, c1)
    body = client.get(f"/api/pos/{po_id}", headers=c1).json()
    r = client.put(f"/api/pos/{po_id}", headers=c1, json={"po_number": body["po_number"], "vendor_name": "Changed"})
    assert r.status_code == 409
    client.post(f"/api/pos/{po_id}/approve", headers=token(client, "approver1"))
    assert client.put(f"/api/pos/{po_id}", headers=c1, json={"vendor_name": "Changed"}).status_code == 409


# Rule 7: approvers see submitted POs but never edit contents
def test_approver_cannot_edit(client):
    po_id = make_submitted(client, token(client, "creator1"))
    a1 = token(client, "approver1")
    assert client.get(f"/api/pos/{po_id}", headers=a1).status_code == 200
    assert client.put(f"/api/pos/{po_id}", headers=a1, json={"vendor_name": "x"}).status_code == 403
    queue = client.get("/api/pos?scope=queue", headers=a1).json()["items"]
    assert [p["id"] for p in queue] == [po_id]


# Rule 5: only SUBMITTED can be decided; second approve refused
def test_double_approve_refused(client):
    a1 = token(client, "approver1")
    po_id = make_submitted(client, token(client, "creator1"))
    assert client.post(f"/api/pos/{po_id}/approve", headers=a1).status_code == 200
    assert client.post(f"/api/pos/{po_id}/approve", headers=a1).status_code == 409
    assert client.post(f"/api/pos/{po_id}/reject", headers=a1, json={"reason": "late"}).status_code == 409


def test_cannot_decide_a_draft(client):
    lead = token(client, "lead1")
    po_id = upload(client, token(client, "creator1")).json()["id"]
    assert client.post(f"/api/pos/{po_id}/approve", headers=lead).status_code == 404  # drafts are invisible


# Rule 6: rejection needs a reason
def test_reject_requires_reason(client):
    a1 = token(client, "approver1")
    po_id = make_submitted(client, token(client, "creator1"))
    assert client.post(f"/api/pos/{po_id}/reject", headers=a1, json={"reason": "   "}).status_code == 400
    assert client.post(f"/api/pos/{po_id}/reject", headers=a1, json={}).status_code == 400


def test_full_reject_fix_resubmit_approve_flow_and_history(client):
    c1, a1 = token(client, "creator1"), token(client, "approver1")
    po_id = make_submitted(client, c1)
    r = client.post(f"/api/pos/{po_id}/reject", headers=a1, json={"reason": "Rate for HY-118 is wrong"})
    assert r.json()["status"] == "REJECTED"
    po = client.get(f"/api/pos/{po_id}", headers=c1).json()
    assert po["can"]["edit"] and po["rejection_reason"] == "Rate for HY-118 is wrong"
    lines = po["lines"]
    lines[4]["unit_price"], lines[4]["line_total"] = "240.00", "96000.00"
    r = client.put(f"/api/pos/{po_id}", headers=c1, json={
        "po_number": po["po_number"], "po_date": po["po_date_display"], "vendor_name": po["vendor_name"],
        "document_total": "252000.00", "lines": lines})
    assert r.status_code == 200 and r.json()["checks"]["ok"], r.text
    assert client.post(f"/api/pos/{po_id}/submit", headers=c1).json()["status"] == "SUBMITTED"
    assert client.post(f"/api/pos/{po_id}/approve", headers=a1).json()["status"] == "APPROVED"
    hist = client.get(f"/api/pos/{po_id}", headers=c1).json()["history"]
    assert [h["action"] for h in hist] == ["CREATED", "SUBMITTED", "REJECTED", "EDITED", "RESUBMITTED", "APPROVED"]
    assert hist[2]["by_username"] == "approver1" and hist[2]["remark"] == "Rate for HY-118 is wrong"
    assert all(h["at"] for h in hist)


def test_history_is_append_only_in_api(client):
    c1 = token(client, "creator1")
    po_id = upload(client, c1).json()["id"]
    for method in ("put", "delete", "patch"):
        r = getattr(client, method)(f"/api/pos/{po_id}/history", headers=c1)
        assert r.status_code in (404, 405)


# Checks block submit; duplicates are stopped
def test_mismatch_blocks_submit(client):
    c1 = token(client, "creator1")
    po = upload(client, c1, "sample_2_mismatch.pdf").json()
    assert po["totals_match"] is False and po["calculated_total"] == "124500.00"
    r = client.post(f"/api/pos/{po['id']}/submit", headers=c1)
    assert r.status_code == 422
    assert any(f["field"] == "document_total" for f in r.json()["error"]["fields"])


def test_duplicate_po_number_rejected_without_leaking(client):
    upload(client, token(client, "creator1"), "sample_1_digital.pdf")
    r = upload(client, token(client, "creator2"), "sample_3_resent.pdf")
    assert r.status_code == 409
    msg = r.json()["error"]["message"]
    assert "PO-2026-001 already exists" in msg and "creator1" not in msg.lower() and "ABC" not in msg


def test_duplicate_via_edit_hits_unique_constraint(client):
    c1 = token(client, "creator1")
    upload(client, c1, "sample_1_digital.pdf")
    other = upload(client, c1, "sample_2_mismatch.pdf").json()
    r = client.put(f"/api/pos/{other['id']}", headers=c1, json={"po_number": " po-2026-001 "})
    assert r.status_code == 409 and r.json()["error"]["fields"][0]["field"] == "po_number"


def test_bad_input_is_422_with_fields(client):
    c1 = token(client, "creator1")
    po_id = upload(client, c1).json()["id"]
    r = client.put(f"/api/pos/{po_id}", headers=c1, json={"po_date": "32-13-2026", "document_total": "lots"})
    assert r.status_code == 422
    assert {f["field"] for f in r.json()["error"]["fields"]} == {"po_date", "document_total"}


def test_upload_rejects_non_pdf_and_big_files(client):
    c1 = token(client, "creator1")
    r = client.post("/api/pos/upload", headers=c1, files={"file": ("x.pdf", b"hello", "application/pdf")})
    assert r.status_code == 400
    big = b"%PDF-1.4\n" + b"0" * (5 * 1024 * 1024 + 10)
    r = client.post("/api/pos/upload", headers=c1, files={"file": ("big.pdf", big, "application/pdf")})
    assert r.status_code == 413


def test_approver_only_cannot_upload(client):
    r = upload(client, token(client, "approver1"))
    assert r.status_code == 403


def test_original_pdf_opens_again(client):
    c1 = token(client, "creator1")
    po_id = upload(client, c1).json()["id"]
    r = client.get(f"/api/pos/{po_id}/pdf", headers=c1)
    assert r.status_code == 200 and r.content == pdf("sample_1_digital.pdf")


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["database"] == "ok"


def test_health_reports_db_down(client, monkeypatch):
    import app.main as main

    class Broken:
        def connect(self):
            raise OSError("db down")

    monkeypatch.setattr(main, "engine", Broken())
    r = client.get("/health")
    assert r.status_code == 503 and r.json()["database"] == "unreachable"


def test_unexpected_errors_are_friendly(client, monkeypatch):
    import app.routes.pos as pos_routes

    def boom(*a, **k):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(pos_routes, "po_summary", boom)
    upload(client, token(client, "creator1"))
    r = client.get("/api/pos", headers=token(client, "creator1"))
    assert r.status_code == 500
    body = r.text
    assert "secret internal detail" not in body and "Traceback" not in body and "reference" in body


def test_deep_health_fails_if_production_uses_local_disk(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "env", "production")
    r = client.get("/health", params={"deep": 1})
    assert r.status_code == 503 and r.json()["storage"] == "unreachable"
    assert r.json()["storage_backend"] == "local"


def test_no_known_fallback_secret_key(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    from app.config import Settings

    a, b = Settings(), Settings()
    assert a.secret_key_generated and a.secret_key != b.secret_key and len(a.secret_key) > 40
