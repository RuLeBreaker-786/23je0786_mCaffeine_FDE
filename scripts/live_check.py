"""End-to-end check of a deployed PO Desk, through the public API only.

    .venv/bin/pip install reportlab   # only needed to generate the test PDFs
    .venv/bin/python scripts/live_check.py https://<your-app>.onrender.com

It asks for the test users' password (DEMO_PASSWORD) and never stores it.

It does NOT upload the four sample PDFs, so PO-2026-001/003/005 stay free
for reviewers. Instead it creates POs numbered LIVECHECK-<timestamp>-..., and
it generates its own PDFs (one digital, one image-only "scan") with unique
numbers to exercise upload, the text layer, OCR and the private bucket.
"""
import getpass
import io
import os
import sys
import time

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "").rstrip("/")
if not BASE.startswith("http"):
    sys.exit("usage: live_check.py https://<your-app>.onrender.com")

RUN = time.strftime("%m%d%H%M%S")
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""))


c = httpx.Client(base_url=BASE, timeout=120, follow_redirects=False)


def login(user, pw):
    r = c.post("/api/auth/login", json={"username": user, "password": pw})
    check(f"login {user}", r.status_code == 200, r.text[:120])
    return {"Authorization": f"Bearer {r.json().get('token', '')}"}


def po_body(number, total="1500.00", lines=None):
    return {"po_number": number, "po_date": "28-11-2026", "vendor_name": "Live check vendor (automated test)",
            "document_total": total,
            "lines": lines or [{"sku": "LC-001", "description": "Test item", "quantity": "10",
                                "unit_price": "100.00", "line_total": "1000.00"},
                               {"sku": "LC-002", "description": "Second test item", "quantity": "5",
                                "unit_price": "100.00", "line_total": "500.00"}]}


def make_pdf(number, scanned=False):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    cv = canvas.Canvas(buf, pagesize=A4)
    y = 780
    for line in ["PEP BRANDS PVT. LTD.", "PURCHASE ORDER", f"PO Number : {number}      PO Date : 28/11/2026",
                 "Vendor : Live Check Supplies", "",
                 "SKU      Description                 Qty     Unit Price     Amount",
                 "LC-101   Carton box 5 ply            200     Rs. 12.50      Rs. 2,500.00",
                 "LC-102   Shrink label 50ml           1,000   Rs. 1.20       Rs. 1,200.00",
                 "", "PO TOTAL :                                          Rs. 3,700.00"]:
        cv.setFont("Courier", 11)
        cv.drawString(50, y, line)
        y -= 22
    cv.save()
    data = buf.getvalue()
    if not scanned:
        return data
    import pypdfium2 as pdfium

    img = pdfium.PdfDocument(data)[0].render(scale=200 / 72).to_pil().convert("RGB")
    out = io.BytesIO()
    img.save(out, format="PDF", resolution=200)
    return out.getvalue()


def main():
    t = time.time()
    r = c.get("/health")
    check("/health is 200 with database ok", r.status_code == 200 and r.json().get("database") == "ok", r.text)
    r = c.get("/health", params={"deep": 1})
    check("/health?deep=1 storage ok", r.json().get("storage") == "ok", r.text)
    check("no login -> 401", c.get("/api/pos").status_code == 401)
    check("wrong password -> 401",
          c.post("/api/auth/login", json={"username": "creator1", "password": "wrong-pw"}).status_code == 401)

    pw = os.getenv("LIVE_CHECK_PASSWORD") or getpass.getpass("Password for the test users (DEMO_PASSWORD): ")
    c1, c2, a1, lead = (login(u, pw) for u in ("creator1", "creator2", "approver1", "lead1"))

    # --- creator1 raises a PO ---
    n1 = f"LIVECHECK-{RUN}-A"
    r = c.post("/api/pos", headers=c1, json=po_body(n1))
    check("creator1 creates a DRAFT", r.status_code == 201 and r.json()["status"] == "DRAFT", r.text[:200])
    po1 = r.json()["id"]
    check("checks pass on a correct PO", r.json()["checks"]["ok"], r.text[:200])

    check("creator2 cannot open creator1's PO (404)", c.get(f"/api/pos/{po1}", headers=c2).status_code == 404)
    check("creator2 cannot edit it (404)", c.put(f"/api/pos/{po1}", headers=c2, json=po_body(n1)).status_code == 404)
    check("creator2's list hides it",
          po1 not in [p["id"] for p in c.get("/api/pos", headers=c2).json()["items"]])
    check("approver cannot see a DRAFT (404)", c.get(f"/api/pos/{po1}", headers=a1).status_code == 404)

    r = c.post(f"/api/pos/{po1}/submit", headers=c1)
    check("creator1 submits -> SUBMITTED", r.status_code == 200 and r.json()["status"] == "SUBMITTED", r.text[:200])
    check("creator cannot approve (403)", c.post(f"/api/pos/{po1}/approve", headers=c1).status_code == 403)
    check("SUBMITTED PO is locked (409)", c.put(f"/api/pos/{po1}", headers=c1, json=po_body(n1)).status_code == 409)
    check("approver cannot edit contents (403)",
          c.put(f"/api/pos/{po1}", headers=a1, json=po_body(n1)).status_code == 403)
    check("PO is in approver1's queue",
          po1 in [p["id"] for p in c.get("/api/pos", params={"scope": "queue"}, headers=a1).json()["items"]])
    check("reject without reason -> 400",
          c.post(f"/api/pos/{po1}/reject", headers=a1, json={"reason": " "}).status_code == 400)
    r = c.post(f"/api/pos/{po1}/reject", headers=a1, json={"reason": "Live check: please confirm rates"})
    check("approver1 rejects with reason -> REJECTED", r.status_code == 200 and r.json()["status"] == "REJECTED", r.text[:200])

    body = po_body(n1, total="1600.00", lines=po_body(n1)["lines"] + [
        {"sku": "LC-003", "description": "Added after rejection", "quantity": "1", "unit_price": "100.00",
         "line_total": "100.00"}])
    r = c.put(f"/api/pos/{po1}", headers=c1, json=body)
    check("creator1 edits the REJECTED PO", r.status_code == 200 and r.json()["checks"]["ok"], r.text[:200])
    r = c.post(f"/api/pos/{po1}/submit", headers=c1)
    check("creator1 resubmits the same PO", r.status_code == 200 and r.json()["status"] == "SUBMITTED", r.text[:200])
    r = c.post(f"/api/pos/{po1}/approve", headers=lead)
    check("lead1 approves someone else's PO", r.status_code == 200 and r.json()["status"] == "APPROVED", r.text[:200])
    check("second approve refused (409)", c.post(f"/api/pos/{po1}/approve", headers=a1).status_code == 409)
    check("APPROVED is final: edit refused (409)",
          c.put(f"/api/pos/{po1}", headers=c1, json=body).status_code == 409)
    hist = c.get(f"/api/pos/{po1}", headers=c1).json()["history"]
    acts = [h["action"] for h in hist]
    check("history: CREATED, SUBMITTED, REJECTED, EDITED, RESUBMITTED, APPROVED",
          acts == ["CREATED", "SUBMITTED", "REJECTED", "EDITED", "RESUBMITTED", "APPROVED"], acts)
    check("history records who and when",
          all(h["by_username"] and h["at"] for h in hist) and hist[2]["by_username"] == "approver1")

    # --- lead1 cannot approve own PO ---
    n2 = f"LIVECHECK-{RUN}-B"
    po2 = c.post("/api/pos", headers=lead, json=po_body(n2)).json()["id"]
    c.post(f"/api/pos/{po2}/submit", headers=lead)
    r = c.post(f"/api/pos/{po2}/approve", headers=lead)
    check("lead1 cannot approve own PO (403 own_po)", r.status_code == 403 and "own_po" in r.text, r.text[:200])
    check("lead1 cannot reject own PO (403)",
          c.post(f"/api/pos/{po2}/reject", headers=lead, json={"reason": "x"}).status_code == 403)
    check("approver1 approves lead1's PO", c.post(f"/api/pos/{po2}/approve", headers=a1).status_code == 200)

    # --- checks ---
    r = c.post("/api/pos", headers=c2, json=po_body(n1))
    check("duplicate PO number refused (409)", r.status_code == 409, r.text[:200])
    check("duplicate message hides owner and contents",
          "already exists" in r.text and "creator1" not in r.text and "Live check vendor" not in r.text)
    n3 = f"LIVECHECK-{RUN}-C"
    r = c.post("/api/pos", headers=c2, json=po_body(n3, total="2500.00"))
    po3 = r.json()["id"]
    check("wrong PO total flagged", any(e["code"] == "po_math" for e in r.json()["checks"]["errors"]), r.text[:300])
    check("submit blocked while checks fail (422)", c.post(f"/api/pos/{po3}/submit", headers=c2).status_code == 422)

    # --- PDF upload: digital (text layer) and image-only (OCR) ---
    try:
        digital, scan = make_pdf(f"LIVECHECK-{RUN}-D"), make_pdf(f"LIVECHECK-{RUN}-E", scanned=True)
    except ImportError:
        print("SKIP  PDF upload checks (pip install reportlab to run them)")
    else:
        r = c.post("/api/pos/upload", headers=c1, files={"file": ("livecheck.pdf", digital, "application/pdf")})
        d = r.json()
        check("digital PDF read from text layer",
              r.status_code == 201 and d["extraction_method"] == "text_layer", r.text[:200])
        check("header + line items extracted",
              d.get("po_number") == f"LIVECHECK-{RUN}-D" and d.get("document_total") == "3700.00"
              and len(d.get("lines", [])) == 2 and d.get("totals_match") is True, str(d)[:300])
        r = c.get(f"/api/pos/{d['id']}/pdf", headers=c1)
        loc = r.headers.get("location", "")
        check("PDF opens via a signed link to the private bucket",
              r.status_code == 302 and "/object/sign/" in loc, f"{r.status_code} {loc[:80]}")
        if loc:
            f = httpx.get(loc, timeout=60)
            check("signed link returns the original PDF", f.status_code == 200 and f.content == digital)
        check("creator2 cannot fetch that PDF (404)", c.get(f"/api/pos/{d['id']}/pdf", headers=c2).status_code == 404)

        r = c.post("/api/pos/upload", headers=c1, files={"file": ("livecheck-scan.pdf", scan, "application/pdf")})
        d = r.json()
        check("image-only PDF is not read as text", d.get("extraction_method") in ("ocr", "manual"), r.text[:200])
        check("OCR reads the scanned PO", d.get("extraction_method") == "ocr"
              and d.get("po_number") == f"LIVECHECK-{RUN}-E" and d.get("document_total") == "3700.00",
              f"{d.get('extraction_method')} {d.get('po_number')} {d.get('document_total')}")

    passed = sum(ok for _, ok in results)
    print(f"\n{passed}/{len(results)} checks passed against {BASE} in {time.time() - t:.0f}s")
    print(f"Test POs created: LIVECHECK-{RUN}-A..E (vendor 'Live check ...').")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
