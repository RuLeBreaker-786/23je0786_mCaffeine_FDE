from datetime import date
from decimal import Decimal as D

import pytest

from app.checks import LineData, POData, run_checks
from app.normalize import format_inr, parse_amount, parse_date
from app.pdf.extract import assess_text, extract
from app.pdf.parse import parse_po_text
from tests.conftest import pdf


@pytest.mark.parametrize("raw", ["₹1,24,500.00", "Rs. 124500", "INR 1,24,500", "124,500", "Rs.1,24,500", "124500/-"])
def test_money_formats_parse_to_same_value(raw):
    assert parse_amount(raw) == D("124500")


@pytest.mark.parametrize("raw", ["", "abc", "1.2.3", "12,34,5", None])
def test_bad_money_is_none_not_a_guess(raw):
    assert parse_amount(raw) is None


@pytest.mark.parametrize("raw", ["15-11-2026", "15/11/2026", "15.11.2026", "15 Nov 2026", "15-Nov-2026", "2026-11-15"])
def test_date_formats_day_first(raw):
    assert parse_date(raw) == date(2026, 11, 15)


def test_invalid_date():
    assert parse_date("31-02-2026") is None


def test_indian_grouping():
    assert format_inr(D("124500")) == "₹1,24,500.00"
    assert format_inr(D("12345678.9")) == "₹1,23,45,678.90"


def test_sample1_digital_full_read():
    ex = extract(pdf("sample_1_digital.pdf"))
    d = ex.parsed.data
    assert ex.method == "text_layer"
    assert (d.po_number, d.po_date, d.vendor_name, d.document_total) == (
        "PO-2026-001", date(2026, 11, 15), "ABC Industries", D("254200.00"))
    assert [l.sku for l in d.lines] == ["MC-001", "MC-014", "HY-203", "MC-027", "HY-118"]
    # wrapped description joined back together
    assert d.lines[3].description == "Coffee Body Scrub with Arabica Extract and Walnut Shell 250g"
    assert d.lines[4].unit_price == D("245.50")
    r = run_checks(d)
    assert r["ok"] and r["totals_match"] and r["calculated_total"] == "254200.00"


def test_sample2_total_mismatch_flagged():
    d = extract(pdf("sample_2_mismatch.pdf")).parsed.data
    assert d.po_number == "PO-2026-003"  # label was "P.O. #"
    assert d.po_date == date(2026, 11, 20)  # 20.11.2026
    assert d.document_total == D("142500.00")
    r = run_checks(d)
    assert not r["ok"] and r["totals_match"] is False
    assert r["calculated_total"] == "124500.00"
    assert any(e["code"] == "po_math" and e["field"] == "document_total" for e in r["errors"])


def test_sample3_same_number_as_sample1():
    d = extract(pdf("sample_3_resent.pdf")).parsed.data
    assert d.po_number == "PO-2026-001" and d.po_date == date(2026, 11, 15)  # "15 Nov 2026"


def test_sample4_garbled_layer_is_detected():
    from app.pdf.extract import text_layer

    q = assess_text(text_layer(pdf("sample_4_garbled.pdf")))
    assert q.chars > 100  # plenty of text...
    assert not q.readable  # ...but it is garbage


def test_sample4_ocr_reads_other_template():
    ex = extract(pdf("sample_4_garbled.pdf"))
    if ex.method != "ocr":
        pytest.skip("OCR not available in this environment")
    d = ex.parsed.data
    assert (d.po_number, d.po_date, d.vendor_name, d.document_total) == (
        "PO-2026-005", date(2026, 11, 22), "Green Leaf Naturals", D("191400.00"))
    assert [l.quantity for l in d.lines] == [D("600"), D("450"), D("1200"), D("1000")]
    assert run_checks(d)["ok"]


def test_sample4_without_ocr_is_manual(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "ocr_enabled", False)
    ex = extract(pdf("sample_4_garbled.pdf"))
    assert ex.method == "manual" and ex.parsed is None
    assert "could not be read automatically" in ex.note


def test_line_math_and_missing_fields():
    d = POData(po_number="X1", po_date=None, vendor_name="", document_total=D("100"),
               lines=[LineData("A-1", "thing", D("2"), D("30"), D("70")), LineData(None, "x", D("-1"), D("5"), D("0"))])
    r = run_checks(d)
    codes = {(e["field"], e["code"]) for e in r["errors"]}
    assert ("po_date", "required") in codes and ("vendor_name", "required") in codes
    assert ("lines.0.line_total", "line_math") in codes
    assert ("lines.1.quantity", "not_positive") in codes


def test_line_math_tolerance_one_rupee():
    d = POData("X", date.today(), "V", D("60.99"), [LineData("A-1", "a", D("3"), D("20.33"), D("60.99"))])
    assert run_checks(d)["ok"]
    d.lines[0].line_total = D("62.00")
    d.document_total = D("62.00")
    assert not run_checks(d)["ok"]  # off by ₹1.01


def test_no_lines_warns_instead_of_passing_silently():
    r = run_checks(POData("X", date.today(), "V", D("100"), []))
    assert r["ok"] and r["lines_checked"] is False and r["totals_match"] is None
    assert r["warnings"][0]["code"] == "lines_not_checked"


def test_label_variants_and_grid_layout():
    text = """
        Order No.: ORD/26/778        Date: 3 Dec 2026
        Supplier : Acme Labels Pvt Ltd
        Sr  Code   Item                 Quantity   Rate      Total
        1   LB-9   Label roll 100m      10         Rs. 50    Rs. 500
        Grand Total                                          Rs. 500/-
    """
    d = parse_po_text(text).data
    assert d.po_number == "ORD/26/778" and d.po_date == date(2026, 12, 3)
    assert d.vendor_name == "Acme Labels Pvt Ltd" and d.document_total == D("500")
    assert d.lines[0].sku == "LB-9" and d.lines[0].line_total == D("500")
