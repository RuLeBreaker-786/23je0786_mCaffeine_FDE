"""Builds docs/PO_Desk_Workflow.pdf: the assignment workflow, end to end.

    .venv/bin/pip install reportlab
    .venv/bin/python docs/make_workflow_pdf.py
"""
from pathlib import Path

from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

OUT = Path(__file__).resolve().parent / "PO_Desk_Workflow.pdf"

pdfmetrics.registerFont(TTFont("Body", "/System/Library/Fonts/Supplemental/Arial.ttf"))
# Arial has no ₹ glyph; the system UI font does. Used only for the rupee sign.
pdfmetrics.registerFont(TTFont("Rupee", "/System/Library/Fonts/SFNS.ttf"))
pdfmetrics.registerFont(TTFont("Bold", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"))
pdfmetrics.registerFontFamily("Body", normal="Body", bold="Bold", italic="Body", boldItalic="Bold")

INK = colors.HexColor("#1d2330")
MUTED = colors.HexColor("#667085")
BRAND = colors.HexColor("#6b3e26")
BLUE = colors.HexColor("#2f5bea")
LINE = colors.HexColor("#d5d9e0")
C_GREY = colors.HexColor("#eef0f3")
C_BLUE = colors.HexColor("#e6edff")
C_GREEN = colors.HexColor("#e2f4e9")
C_RED = colors.HexColor("#fde6e3")
C_AMBER = colors.HexColor("#fff3d6")

S = {
    "title": ParagraphStyle("t", fontName="Bold", fontSize=22, leading=27, textColor=BRAND, spaceAfter=4),
    "sub": ParagraphStyle("s", fontName="Body", fontSize=10.5, leading=14, textColor=MUTED, spaceAfter=10),
    "h1": ParagraphStyle("h1", fontName="Bold", fontSize=14, leading=18, textColor=INK, spaceBefore=12, spaceAfter=6),
    "h2": ParagraphStyle("h2", fontName="Bold", fontSize=11, leading=14, textColor=INK, spaceBefore=8, spaceAfter=4),
    "p": ParagraphStyle("p", fontName="Body", fontSize=9.5, leading=13.5, textColor=INK, spaceAfter=5, alignment=TA_LEFT),
    "cell": ParagraphStyle("c", fontName="Body", fontSize=8.6, leading=11.2, textColor=INK),
    "cellb": ParagraphStyle("cb", fontName="Bold", fontSize=8.6, leading=11.2, textColor=INK),
    "cap": ParagraphStyle("cap", fontName="Body", fontSize=8.5, leading=11, textColor=MUTED, spaceAfter=8),
}
W = A4[0] - 36 * mm  # usable width


def P(t, st="p"):
    return Paragraph(t.replace("₹", '<font name="Rupee">₹</font>'), S[st])


def table(rows, widths, head=True, zebra=True):
    data = [[P(c, "cellb" if (head and i == 0) else "cell") if isinstance(c, str) else c for c in r]
            for i, r in enumerate(rows)]
    t = Table(data, colWidths=widths, repeatRows=1 if head else 0)
    st = [("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
          ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5)]
    if head:
        st.append(("BACKGROUND", (0, 0), (-1, 0), C_GREY))
    if zebra:
        for i in range(2 if head else 1, len(rows), 2):
            st.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#fafbfc")))
    t.setStyle(TableStyle(st))
    return t


# ---------------- diagram helpers ----------------

def box(d, x, y, w, h, text, fill=C_BLUE, bold=False, size=8):
    d.add(Rect(x, y, w, h, rx=5, ry=5, fillColor=fill, strokeColor=colors.HexColor("#9aa3b2"), strokeWidth=0.7))
    lines = text.split("\n")
    lh = size + 2
    top = y + h / 2 + (len(lines) - 1) * lh / 2 - size / 3
    for i, ln in enumerate(lines):
        d.add(String(x + w / 2, top - i * lh, ln, fontName="Bold" if (bold and i == 0) else "Body",
                     fontSize=size, fillColor=INK, textAnchor="middle"))


def arrow(d, x1, y1, x2, y2, label=None, color=MUTED, lx=0, ly=0):
    d.add(Line(x1, y1, x2, y2, strokeColor=color, strokeWidth=1))
    import math
    a = math.atan2(y2 - y1, x2 - x1)
    s = 5
    d.add(Polygon([x2, y2, x2 - s * math.cos(a - 0.4), y2 - s * math.sin(a - 0.4),
                   x2 - s * math.cos(a + 0.4), y2 - s * math.sin(a + 0.4)], fillColor=color, strokeColor=color))
    if label:
        d.add(String((x1 + x2) / 2 + lx, (y1 + y2) / 2 + ly, label, fontName="Body", fontSize=7,
                     fillColor=MUTED, textAnchor="middle"))


def poly(d, pts, color=MUTED, label=None, lpos=None):
    """Elbow connector; arrowhead on the last segment."""
    for (x1, y1), (x2, y2) in zip(pts[:-2], pts[1:-1]):
        d.add(Line(x1, y1, x2, y2, strokeColor=color, strokeWidth=1))
    arrow(d, *pts[-2], *pts[-1], color=color)
    if label and lpos:
        d.add(String(lpos[0], lpos[1], label, fontName="Body", fontSize=7, fillColor=color, textAnchor="middle"))


def diagram_end_to_end():
    d = Drawing(W, 290)
    bw, bh = 108, 38
    # row 1 (creator)
    y1 = 190
    xs = [0, 128, 256, 384]
    box(d, xs[0], y1, bw, bh, "1. Creator logs in\nuploads PO PDF", C_GREY, True)
    box(d, xs[1], y1, bw, bh, "2. Server reads PDF\ntext layer / OCR", C_BLUE, True)
    box(d, xs[2], y1, bw, bh, "3. Checks run\nmaths, required, dup", C_BLUE, True)
    box(d, xs[3], y1, bw, bh, "4. DRAFT saved\nreview form shown", C_GREY, True)
    for a, b in zip(xs, xs[1:]):
        arrow(d, a + bw, y1 + bh / 2, b, y1 + bh / 2)
    # duplicate stop
    box(d, xs[2], y1 + bh + 22, bw, 30, "Duplicate PO number\n409: upload refused", C_RED, size=7.5)
    arrow(d, xs[2] + bw / 2, y1 + bh, xs[2] + bw / 2, y1 + bh + 22, color=colors.HexColor("#b42318"))
    # row 2
    y2 = 90
    box(d, xs[3], y2, bw, bh, "5. Creator fixes\nhighlighted fields", C_AMBER, True)
    box(d, xs[2], y2, bw, bh, "6. Submit\nchecks re-run on server", C_BLUE, True)
    box(d, xs[1], y2, bw, bh, "7. SUBMITTED (locked)\nin approver queue", C_BLUE, True)
    box(d, xs[0], y2, bw, bh, "8. Approver decides\n(never own PO)", C_GREY, True)
    arrow(d, xs[3] + bw / 2, y1, xs[3] + bw / 2, y2 + bh)
    arrow(d, xs[3], y2 + bh / 2, xs[2] + bw, y2 + bh / 2)
    arrow(d, xs[2], y2 + bh / 2, xs[1] + bw, y2 + bh / 2)
    arrow(d, xs[1], y2 + bh / 2, xs[0] + bw, y2 + bh / 2)
    # checks fail loop
    poly(d, [(xs[2] + bw / 2, y2 + bh), (xs[2] + bw / 2, y2 + bh + 14), (xs[3] + 20, y2 + bh + 14), (xs[3] + 20, y2 + bh)],
         color=colors.HexColor("#b42318"), label="checks fail: 422", lpos=(xs[2] + bw + 10, y2 + bh + 17))
    # outcomes
    y3 = 8
    box(d, 0, y3, 150, 36, "APPROVED (final)\nhistory: who + when", C_GREEN, True)
    box(d, 175, y3, 160, 36, "REJECTED + reason\ncreator edits same PO", C_RED, True)
    arrow(d, 40, y2, 40, y3 + 36, "approve", lx=-20)
    arrow(d, 80, y2, 230, y3 + 36, "reject", lx=8, ly=6)
    poly(d, [(335, y3 + 18), (xs[3] + bw / 2, y3 + 18), (xs[3] + bw / 2, y2)],
         label="fix + resubmit", lpos=(xs[3] + bw / 2 + 32, y3 + 40))
    return d


def diagram_status():
    d = Drawing(W, 120)
    bw, bh = 100, 32
    y = 70
    box(d, 0, y, bw, bh, "DRAFT", C_GREY, True, 9)
    box(d, 175, y, bw, bh, "SUBMITTED", C_BLUE, True, 9)
    box(d, 360, y, bw + 20, bh, "APPROVED (final)", C_GREEN, True, 9)
    box(d, 175, 5, bw, bh, "REJECTED", C_RED, True, 9)
    arrow(d, bw, y + bh / 2, 175, y + bh / 2, "submit (creator)", ly=5)
    arrow(d, 275, y + bh / 2, 360, y + bh / 2, "approve (other approver)", ly=5)
    arrow(d, 210, y, 210, 5 + bh, "reject + reason", lx=-38)
    arrow(d, 240, 5 + bh, 240, y, "edit + resubmit", lx=40)
    d.add(String(0, 30, "Editable only in DRAFT / REJECTED.", fontName="Body", fontSize=7.5, fillColor=MUTED))
    d.add(String(0, 19, "SUBMITTED and APPROVED are locked.", fontName="Body", fontSize=7.5, fillColor=MUTED))
    return d


def diagram_pdf_pipeline():
    d = Drawing(W, 140)
    bw, bh = 96, 36
    y = 100
    box(d, 0, y, bw, bh, "PDF upload\n≤ 5 MB, %PDF- header", C_GREY, True, 7.5)
    box(d, 122, y, bw, bh, "Text layer\npdfplumber (layout)", C_BLUE, True, 7.5)
    box(d, 244, y, bw, bh, "Readable?\nchars, words, keywords", C_AMBER, True, 7.5)
    box(d, 380, y, 112, bh, "Parser\nheader + line items", C_BLUE, True, 7.5)
    arrow(d, bw, y + bh / 2, 122, y + bh / 2)
    arrow(d, 122 + bw, y + bh / 2, 244, y + bh / 2)
    arrow(d, 244 + bw, y + bh / 2, 380, y + bh / 2, "yes", ly=5)
    box(d, 244, 40, bw, bh, "OCR (Tesseract)\n300 dpi, rules erased", C_BLUE, True, 7.5)
    arrow(d, 292, y, 292, 40 + bh, "no", lx=8)
    arrow(d, 244 + bw, 58, 380, y, "ok", lx=-10, ly=4)
    box(d, 92, 40, 124, bh, "Manual (OCR also failed)\n'can't be read', user types", C_RED, False, 7)
    arrow(d, 244, 58, 216, 58)
    box(d, 380, 30, 112, bh, "Checks (server)\nsame for every method", C_GREEN, True, 7.5)
    arrow(d, 436, y, 436, 30 + bh)
    return d


def diagram_architecture():
    d = Drawing(W, 120)
    box(d, 0, 50, 110, 44, "Browser\nHTML + small JS", C_GREY, True)
    box(d, 175, 50, 140, 44, "Render web service\nPython: FastAPI + Uvicorn\nOCR runs here", C_BLUE, True, 7.5)
    box(d, 380, 80, 112, 36, "Supabase Postgres\nPOs, lines, history", C_GREEN, True, 7.5)
    box(d, 380, 22, 112, 36, "Supabase Storage\nprivate bucket", C_GREEN, True, 7.5)
    arrow(d, 110, 72, 175, 72, "HTTPS + cookie", ly=5)
    arrow(d, 315, 82, 380, 98, "SQL / TLS", ly=6)
    arrow(d, 315, 62, 380, 40, "REST + key", ly=-12)
    poly(d, [(55, 50), (55, 8), (436, 8), (436, 22)], label="signed link (5 min) to view PDF", lpos=(245, 11))
    d.add(String(245, 36, "stdout logs → Render log viewer", fontName="Body", fontSize=7, fillColor=MUTED, textAnchor="middle"))
    return d


# ---------------- content ----------------

def build():
    st = []
    st += [P("PO Desk: Assignment Workflow", "title"),
           P("PEP Brands FDE Technical Assignment · how the tool works and how the assignment was completed. "
             "Implementation language: Python (FastAPI). Deadline 28-11-2026, 10:00 PM IST.", "sub")]

    st += [P("1. The problem in one paragraph", "h1"),
           P("POs arrive as PDF email attachments. Today an Operations executive retypes each one into a shared "
             "sheet, Finance approves over WhatsApp, and anyone can type \"Approved\". That causes typing mistakes "
             "(₹1,20,000 becomes ₹12,000), duplicate POs, approvals by the creator themselves, no audit trail and "
             "lost files. PO Desk replaces it with a hosted tool that <b>reads the PDF</b>, <b>checks the numbers</b>, "
             "<b>stops duplicates</b>, enforces <b>who may approve</b> on the server, and <b>records every action</b>.")]

    st += [P("2. People and roles", "h1"),
           table([["User", "Role", "Can do", "Cannot do"],
                  ["creator1, creator2", "Creator (Operations)", "Upload / enter POs, fix them, submit, resubmit after rejection",
                   "See other creators' POs; approve anything; edit after submit"],
                  ["approver1", "Approver (Finance)", "See all submitted POs, approve, reject with a reason",
                   "Edit PO contents; see other people's drafts"],
                  ["lead1", "Creator + Approver", "Everything above", "Approve or reject a PO they created"]],
                 [28 * mm, 33 * mm, 58 * mm, W - 119 * mm])]

    st += [P("3. End-to-end workflow", "h1"), diagram_end_to_end(),
           P("Blue = done by the server automatically. Red arrows = the tool stops the user. The original PDF is kept in a private bucket and opens again from the PO page. "
             "Every submit, resubmit, approve and reject writes one history entry with the user and server time.", "cap")]

    st += [KeepTogether([P("4. Status flow (enforced by the server)", "h1"), diagram_status(), Spacer(1, 4),
           table([["From", "Action", "Who", "To", "If not allowed"],
                  ["DRAFT", "Submit", "The PO's creator (checks must pass)", "SUBMITTED", "403 / 404 / 422"],
                  ["SUBMITTED", "Approve", "An approver who did not create the PO", "APPROVED", "403 own PO, 409 twice"],
                  ["SUBMITTED", "Reject + reason", "An approver who did not create the PO", "REJECTED", "400 empty reason"],
                  ["REJECTED", "Edit + resubmit", "The PO's creator", "SUBMITTED", "409 if not REJECTED"]],
                 [22 * mm, 26 * mm, 58 * mm, 24 * mm, W - 130 * mm])])]

    st += [KeepTogether([P("5. Reading the PDF", "h1"), diagram_pdf_pipeline(), Spacer(1, 6)]),
           P("<b>Readable test:</b> at least 40 characters, at least 90% ordinary characters, at least half the words look like words, "
             "and at least one PO keyword (total, qty, amount, vendor…). Sample 4's hidden text layer has 328 characters "
             "but only 11% are ordinary, so it goes to OCR. The parser handles both templates: \"Label : value\" lines "
             "(samples 1–3) and the boxed grid with labels above values (sample 4), the Sr. column, ₹ / INR / Rs. amounts, "
             "and descriptions that wrap onto a second line.")]

    st += [P("6. Checks (run on save, and again on submit)", "h1"),
           table([["#", "Check", "Example of what it catches"],
                  ["1", "Required: PO number, date, vendor, total", "OCR missed the date: field is highlighted"],
                  ["2", "Valid numbers: qty and unit price positive; ₹1,24,500.00 = Rs. 124500 = INR 1,24,500 = 124,500", "Negative quantity typed by mistake"],
                  ["3", "Line maths: qty × unit price = line total (within ₹1)", "500 × ₹120 typed as ₹6,000"],
                  ["4", "PO maths: sum of line totals = PO total (within ₹1); no lines → \"Line items not checked\"", "Sample 2: lines ₹1,24,500 vs printed ₹1,42,500"],
                  ["5", "No duplicates: UNIQUE constraint on PO number in the database", "Sample 3: re-sent copy of PO-2026-001"]],
                 [8 * mm, 85 * mm, W - 93 * mm])]

    st += [KeepTogether([P("7. Results on the provided samples", "h1"),
           table([["File", "Read by", "Result"],
                  ["sample_1_digital", "Text layer", "PO-2026-001 · 15-11-2026 · ABC Industries · 5 lines · ₹2,54,200.00 · all checks pass"],
                  ["sample_2_mismatch", "Text layer", "PO-2026-003 · total highlighted: lines ₹1,24,500.00, printed ₹1,42,500.00 · submit blocked"],
                  ["sample_3_resent", "Text layer", "Refused: \"PO number PO-2026-001 already exists\" (no owner or contents revealed)"],
                  ["sample_4_garbled", "OCR", "PO-2026-005 · 22-11-2026 · Green Leaf Naturals · 4 lines · ₹1,91,400.00 · checks pass, marked \"verify\""]],
                 [32 * mm, 20 * mm, W - 52 * mm])])]

    st += [P("8. Access control: status codes and where they live", "h1"),
           table([["Code", "Meaning", "Code location"],
                  ["401", "No login, forged or expired token, wrong password", "app/security.py: current_user"],
                  ["403", "Wrong role (creator approving, approver uploading), approver editing, anyone deciding their own PO", "app/permissions.py: require_*, ensure_can_edit, ensure_can_decide"],
                  ["404", "Someone else's PO you may not see. Chosen over 403 so PO ids can't be probed", "app/permissions.py: get_po_for / can_view"],
                  ["409", "Wrong status (approve twice, edit when locked) or duplicate PO number", "permissions.py + conditional UPDATE in routes/pos.py: _transition"],
                  ["400 / 422", "Empty rejection reason; unreadable values; checks failed on submit", "routes/pos.py, schemas.py"]],
                 [18 * mm, 85 * mm, W - 103 * mm]), Spacer(1, 6),
           P("Approve is atomic: <i>UPDATE … WHERE id = ? AND status = 'SUBMITTED'</i>, in the same transaction as the "
             "history insert, so two clicks at once cannot both succeed. History is append-only: there is no edit or "
             "delete endpoint, and a Postgres trigger refuses UPDATE and DELETE on it.")]

    st += [P("9. Request journey: clicking \"Upload\"", "h1"),
           table([["Step", "What happens"],
                  ["1 Browser", "Checks size ≤ 5 MB, POSTs the file with the session cookie to /api/pos/upload"],
                  ["2 Auth", "Token verified (401), creator role required (403)"],
                  ["3 Validate", "At most 5 MB read (413), %PDF- header required (400)"],
                  ["4 Read", "Text layer → readability test → OCR → manual fallback; parser fills fields"],
                  ["5 Duplicate", "PO number looked up; UNIQUE constraint is the final guard (409)"],
                  ["6 Database", "PO + line items + CREATED history entry written in one transaction"],
                  ["7 Storage", "PDF uploaded to the private bucket; on failure everything rolls back (503)"],
                  ["8 Response", "Commit; checks returned with fields to highlight; browser opens the review form"]],
                 [26 * mm, W - 26 * mm]),
           Spacer(1, 6), KeepTogether([P("Deployment architecture", "h2"), diagram_architecture()])]

    st.append(PageBreak())
    st += [P("10. How the assignment was completed, step by step", "h1"),
           table([["#", "Step", "Output"],
                  ["1", "Read the brief and all four sample PDFs; rendered sample 4 and saw it is a picture with a garbage text layer", "Requirements and marks map"],
                  ["2", "Chose the stack: Python + FastAPI, Postgres (Supabase), private storage, Render free tier, Tesseract OCR bundled as a Python wheel", "Plan, no paid services"],
                  ["3", "Built config, models (money as Decimal, UNIQUE PO number), bcrypt login, and all permission rules in one file", "Core A foundation"],
                  ["4", "Built the parser and checks; tuned OCR (inverted banners, erased table lines, single-block mode) until sample 4 read fully", "Part 1 L1 + L2 + OCR"],
                  ["5", "Built the API: upload, edit, submit, approve, reject, PDF view, health, friendly errors, request logs", "Core A + Core B"],
                  ["6", "Built the review UI; tested the full flow in a browser and fixed two display bugs found there", "Working tool"],
                  ["7", "Wrote 53 tests; broke the own-PO rule on purpose to prove the tests catch it; ran everything on real Postgres; confirmed the history trigger blocks tampering", "Evidence"],
                  ["8", "Checked every dependency has a Linux wheel; wrote render.yaml, .env.example, README and DEPLOY.md", "Ready to deploy"],
                  ["9", "Pushed to GitHub, created the Supabase project, deployed on Render; checked /health (database and storage ok) and ran the live end-to-end check script", "Live tool"]],
                 [8 * mm, W - 46 * mm, 38 * mm])]

    st += [P("11. Submission checklist", "h1"),
           table([["Item", "Status"],
                  ["Public GitHub repo &lt;AdmissionNumber&gt;_mCaffeine_FDE with commit history, no secrets", "Pushed: github.com/RuLeBreaker-786/23je0786_mCaffeine_FDE"],
                  ["Live URL + four test logins", "Live: two3je0786-mcaffeine-fde.onrender.com"],
                  ["AI transcript: share link + /export in ai-session/", "Run /export at the end of the session"],
                  ["README: name, URL, logins, levels, run locally, architecture, readability, 401/403/404, decisions, limitations", "Written; fill in name, number, URL, password"],
                  ["Interview prep: OCR concepts, access control, Monday \"Approve failing\" runbook", "Covered in README"]],
                 [W - 62 * mm, 62 * mm])]

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Body", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(18 * mm, 10 * mm, "PO Desk · PEP Brands FDE assignment workflow")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=16 * mm, title="PO Desk: Assignment Workflow",
                            author="PO Desk")
    doc.build(st, onFirstPage=footer, onLaterPages=footer)
    print(OUT)


if __name__ == "__main__":
    build()
