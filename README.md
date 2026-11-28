# PO Desk: PEP Brands purchase-order tool

**Admission number:** 23JE0786 · **Name:** Ramesh Saini

A small internal web app that replaces the "PDF in email → retype into a spreadsheet → WhatsApp Finance" process. Creators upload a PO PDF, the app reads and checks it, and a Finance approver (never the creator) approves it or rejects it with a reason. Every step is recorded.

## Live app and test logins

**URL:** https://two3je0786-mcaffeine-fde.onrender.com (Render free tier: the first request after idle can take 30–60 s.)

**Repo:** https://github.com/RuLeBreaker-786/23je0786_mCaffeine_FDE · **Health:** [/health](https://two3je0786-mcaffeine-fde.onrender.com/health)

| User | Role | Password |
|---|---|---|
| `creator1` | Creator | `<DEMO_PASSWORD>` |
| `creator2` | Creator | `<DEMO_PASSWORD>` |
| `approver1` | Approver | `<DEMO_PASSWORD>` |
| `lead1` | Creator + Approver | `<DEMO_PASSWORD>` |

The API can be called directly too. `POST /api/auth/login` returns a token, which you send as `Authorization: Bearer <token>`. Interactive API docs are at `/api/docs`.

## What works

| Part | Status |
|---|---|
| Core A: login, roles, approval workflow, action history | Done. Every rule is enforced on the server and covered by tests. |
| Core B: public URL, hosted Postgres, private object storage, `/health`, friendly errors, logs, env secrets | Done |
| Part 1 L1: digital PDF → PO number, date, vendor, total, checks, editable form, extraction method shown | Done |
| Part 1 L2: line items (SKU, description, qty, unit price, line total) in an editable table | Done, including descriptions that wrap onto a second line |
| Optional OCR challenge (`sample_4_garbled.pdf`) | Done. Sample 4 is read by OCR, passes every check, and is labelled "Read by OCR — verify" |

Results on the provided samples (all covered by `tests/test_parsing_and_checks.py`):

| File | Result |
|---|---|
| sample_1 | Text layer. PO-2026-001, 15-11-2026, ABC Industries, 5 lines (one wrapped), ₹2,54,200.00. All checks pass. |
| sample_2 | Text layer (`P.O. #` label, `20.11.2026` date, `INR` amounts). Lines add up to ₹1,24,500.00 but the printed total is ₹1,42,500.00, so the PO total field is highlighted and submit is blocked. |
| sample_3 | Same PO number as sample 1. The upload is refused with *"PO number PO-2026-001 already exists"*, without saying whose PO it is or what it contains. |
| sample_4 | The text layer is garbage (`×¸÷ ¿«°×¦¶…`), so the app falls back to OCR. PO-2026-005, 22-11-2026, Green Leaf Naturals, 4 lines, ₹1,91,400.00. Checks pass. With `OCR_ENABLED=false` it shows "can't be read automatically" and an empty form instead. |

No sample data is seeded. Only the four users are created on first boot. To try the app, log in as `creator1` and upload the sample PDFs.

**Live check.** `scripts/live_check.py` runs 41 checks against the deployed app through its public API: every permission rule, the full reject → fix → resubmit → approve flow, duplicates, wrong totals, and uploads of a generated digital PDF and a generated image-only scan (OCR). It also checks that each PDF opens through a signed link from the private bucket. It uses its own `LIVECHECK-…` PO numbers, so the sample numbers PO-2026-001/003/005 stay free for reviewers.

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env        # set DEMO_PASSWORD; leave DATABASE_URL empty to use a local SQLite file
.venv/bin/uvicorn app.main:app --reload      # http://localhost:8000
.venv/bin/python -m pytest -q                # 53 tests: parsing, checks, every permission rule
.venv/bin/python scripts/live_check.py https://two3je0786-mcaffeine-fde.onrender.com   # 41 checks on the live app (asks for the password)
```

OCR needs no system packages. `tesserocr` ships Tesseract inside its wheel, and the English model is in `tessdata/`.

## Architecture

```mermaid
flowchart LR
  B[Browser<br/>static/app.js] -- HTTPS, cookie or Bearer token --> R[Render web service<br/>FastAPI + Uvicorn]
  R -- SQL over TLS --> D[(Supabase Postgres<br/>users, purchase_orders,<br/>po_line_items, po_actions)]
  R -- service key, REST --> S[(Supabase Storage<br/>private bucket po-pdfs)]
  B -. 5-minute signed link .-> S
  R -- stdout --> L[Render log viewer]
```

The code is laid out by job:

- `app/security.py`: login, password hashing, tokens.
- `app/permissions.py`: **every authorization rule**.
- `app/routes/pos.py`: the API and workflow.
- `app/pdf/extract.py` and `app/pdf/parse.py`: PDF reading.
- `app/checks.py`: the checks.
- `app/storage.py`: file storage.
- `app/main.py`: logging, error handling and `/health`.

### Request journey: the user clicks "Upload"

1. **Browser.** The page checks the file is 5 MB or less and POSTs it as `multipart/form-data` to `/api/pos/upload`. The HttpOnly session cookie goes with it.
2. **Backend: auth.** `current_user` verifies the signed token (**401** if it is missing, forged or expired). `require_creator` refuses approver-only users (**403**).
3. **Backend: validate.** The server reads at most 5 MB + 1 byte (**413** if larger) and checks for the `%PDF-` header (**400** if absent).
4. **Backend: read.** `extract()` tries the text layer with pdfplumber, judges whether that text is readable, falls back to OCR if not, and falls back to manual entry if OCR also fails. `parse_po_text()` then fills the header fields and line items.
5. **Database: duplicate check.** The server first queries for a friendly message. The real guard is the `UNIQUE(po_number)` constraint, which fires on `flush()` even if two uploads race (**409**).
6. **Database: write.** The `purchase_orders` row, its line items and a `CREATED` history entry are written in one transaction, which is not committed yet.
7. **Storage.** The PDF is uploaded to the private bucket as `po/<uuid>.pdf`. If that fails, the transaction is rolled back so no PO exists without its file, and the user gets a friendly **503**.
8. **Commit and response.** The server commits, re-runs the checks against what was stored, and returns the PO with the checks, the field errors to highlight, and the extraction method. The browser opens the review form.

## How readable PDFs are told apart from unreadable ones

The check looks at what the text says, not just how much of it there is (`assess_text` in `app/pdf/extract.py`). A text layer counts as readable only if **all** of these hold:

- it has at least 40 non-space characters;
- at least 90% of those characters are ordinary letters, digits, punctuation or ₹;
- at least half of the alphabetic tokens look like words;
- it contains at least one PO keyword (total, qty, amount, vendor, order…).

Sample 4 has 328 characters in its layer, but only 11% are ordinary characters and none of its tokens look like words, so it counts as garbled.

**OCR.** Each page is rendered at 300 dpi (pypdfium2) and cleaned up first:

- dark banners are inverted so their text is dark on white;
- long horizontal and vertical lines (table borders) are erased, because otherwise they swallowed a quantity on sample 4.

Tesseract then reads the page in single-block mode with inter-word spacing kept. The *same* parser and the *same* checks run on the result, and the PO is labelled "Read by OCR — verify".

**Where OCR fails.**

- It confuses look-alike characters: O/0, I/1, S/5, and `,` vs `.` in amounts. The line-maths and PO-maths checks catch most numeric misreads.
- It can drop a cell entirely. The row is then not parsed, so the totals no longer match.
- Phone photos that are skewed or blurred are not deskewed.
- Handwriting is not supported.
- An OCR'd PO number can be misread and still look valid. No arithmetic check can catch that, which is why OCR POs carry the "verify" label.

## 401 / 403 / 404 / 409 choices and where each check lives

| Code | When | Where |
|---|---|---|
| 401 | No token, forged token, expired token, wrong password | `security.py: current_user`, `routes/auth.py: login` |
| 403 | Wrong role: a non-approver tries to approve or reject, a non-creator tries to upload | `permissions.py: require_approver`, `require_creator` |
| 403 | A visible PO that is not yours to change: an approver tries to edit it, or anyone tries to **decide their own PO** (lead1 included) | `permissions.py: ensure_can_edit`, `ensure_can_decide` |
| **404** | Opening, editing, submitting or downloading the PDF of **someone else's PO you are not allowed to see** | `permissions.py: get_po_for` / `can_view` |
| 409 | Wrong status: editing a SUBMITTED or APPROVED PO, approving twice, deciding a non-SUBMITTED PO; also a duplicate PO number | `permissions.py`, plus the conditional `UPDATE … WHERE status IN (…)` in `routes/pos.py: _transition` |
| 400 / 422 | Empty rejection reason (400); unreadable numbers or dates, or failed checks on submit (422, with the field list) | `routes/pos.py`, `schemas.py: coerce_po_input` |

**Why 404 for other people's POs.** A 403 would confirm that PO #17 exists and belongs to someone else, which lets anyone enumerate IDs. 404 reveals nothing, and a PO that does not exist gives the same answer.

**Visibility.** Creators see only their own POs, in any status. Approvers see every creator's POs once they are submitted; drafts stay private. Listing uses the same rule in SQL (`visible_pos_query`).

**Approvals are atomic.** `UPDATE purchase_orders SET status='APPROVED' WHERE id=? AND status='SUBMITTED'` runs in the same transaction as the history insert. If two clicks arrive at once, the second updates 0 rows and gets 409.

**History is append-only.** The API has no endpoint to edit or delete history. On Postgres, a trigger refuses `UPDATE` and `DELETE` on `po_actions` (tested). Timestamps come from the database clock.

## Key decisions and libraries

- **Python 3.12, FastAPI, SQLAlchemy 2.** Server-side validation is simple and the code is small enough to explain line by line. The UI is plain HTML and JS with no build step and no framework. **No starter template** was used.
- **Supabase** provides the database (Postgres, through the session pooler) and the storage (private bucket, signed links that expire after 5 minutes). **Render** free tier hosts the app, deployed from `render.yaml`.
- **Money** is stored as `NUMERIC(14,2)` and handled as Python `Decimal` throughout. It travels as strings in JSON, so it is never a float. **Dates** are stored as `DATE` (ISO) and shown as DD-MM-YYYY.
- **Auth.**
  - Passwords are hashed with bcrypt (cost 12). A missing username takes the same time as a wrong password.
  - Sessions are signed tokens (itsdangerous) that expire after 12 h, sent in an HttpOnly, `SameSite=Lax`, `Secure` cookie, or as a Bearer token for API clients.
- **PDF reading** uses pdfplumber (text layer, layout mode), pypdfium2 (page rendering) and tesserocr (Tesseract 5). Everything runs on our own server, so **no supplier document goes to a third-party AI**. PyMuPDF was avoided because of its AGPL licence.
- **Checks** run on every save and again on submit, using what is stored in the database rather than what the browser sent.
  - Required fields must be present.
  - Quantity and unit price must be positive.
  - qty × price must equal the line total, within ₹1.
  - The sum of the line totals must equal the PO total, within ₹1. With no line items the app shows "Line items not checked".
  - The PO number must not already exist (UNIQUE constraint).
- **Logs.** One line per request, with time, user, status, duration and request ID. Unexpected errors log the full traceback, and the user sees only "Something went wrong… quote reference `abc123`".
- **Secrets.** All secrets live in env vars, and `.env.example` lists the names only. `DEMO_PASSWORD` seeds the four users on first boot, because Render's free tier has no shell.

## Monday morning: "Approve is failing, 12 POs due by noon"

1. Open `/health`. A 503 with `database: unreachable` means a Supabase project that has paused or a wrong `DATABASE_URL`: restore the project in the Supabase dashboard. `/health?deep=1` also checks the storage bucket.
2. Look at the Render logs, filtered on `approve`. Every request logs its status and user.
   - **401**: the session expired, or `SECRET_KEY` changed.
   - **403 `own_po`**: the approver created those POs. lead1 cannot approve their own, so approver1 must.
   - **409**: the PO has already been decided.
   - **500**: search the logs for the reference ID the user quoted to find the traceback.
3. Check config: the env vars on Render and the last deploy. Roll back to the previous deploy if a release broke it.

## Known limitations and next steps

- **Parsing**
  - The parser is rule-based and has been tested on two templates.
  - Multi-page tables work only if each row stays on one page.
  - A description that wraps *above* its numbers is not joined.
  - Quantities with units ("500 pcs") are not parsed.
  - **Next:** per-vendor templates, and an optional LLM fallback whose output still goes through the same checks.
- **OCR**
  - There is no deskewing.
  - OCR runs inside the request (about 1 s per page on a laptop, a few seconds on Render's free CPU).
  - **Next:** a background job queue for multi-page scans, and per-field confidence highlighting.
- **Accounts and security**
  - There is no login rate limiting and no password reset.
  - Users are created by script.
  - **Next:** an SSO such as Google Workspace, and rate limiting on login.
- **Drafts and duplicates**
  - Drafts cannot be deleted. This is deliberate for audit; an admin "void" action would be the next step.
  - Duplicate detection is by PO number only. **Next:** also flag the same file hash, or vendor + total + date.
- **Free tier**
  - Render sleeps when idle.
  - Supabase pauses after a week of inactivity. Resume it from the Supabase dashboard ("Restore project").

## AI usage

The whole project was built in one Claude Code session (Claude Opus 5.5). The unedited export is in [`ai-session/`](ai-session/). No inline autocomplete was used.
