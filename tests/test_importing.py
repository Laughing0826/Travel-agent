import io

import pytest

from app import ai
from helpers import day


def test_import_drops_bad_fields_not_rows(user):
    row = dict(kind="activity", title="參觀凡爾賽宮", day="2027-02-30", start_time="9am", end_day=None, end_time=None,
               tz=None, end_tz=None, location=None, details=None, cost=None, currency=None, confirmation=None,
               booked=False)
    plan = ai.ReadPlan(title="巴黎", destination=None, start_date=None, end_date=None, timezone="Nowhere", currency=None,
                       budget=None, notes=None, items=[ai.ReadItem(**row)], watches=[], checklist=[], questions=["?"])
    draft, notes = ai.to_draft(plan)
    assert draft.items[0].title == "參觀凡爾賽宮" and draft.items[0].day is None and draft.trip.timezone is None
    assert len(notes) == 4


def test_reimport_skips_duplicates(web):
    draft = {"trip": {"title": "Rome"}, "items": [{"title": "Forum", "day": day(5)}]}
    first = web.post("/api/import/save", json={"draft": draft}).json()
    again = web.post("/api/import/save", json={"draft": draft, "trip_id": first["trip_id"]}).json()
    assert (first["added"], again["added"], again["skipped"]) == (1, 0, 1)


def test_reads_word_and_excel_files():
    from docx import Document
    from openpyxl import Workbook
    d, buf = Document(), io.BytesIO()
    d.add_paragraph("Day 1 第一天")
    d.add_table(1, 2).rows[0].cells[1].text = "Louvre"
    d.save(buf)
    text = ai.document("a.docx", buf.getvalue())["text"]
    assert "第一天" in text and "Louvre" in text
    w, buf = Workbook(), io.BytesIO()
    w.active.append(["Hotel", 22280])
    w.save(buf)
    assert "Hotel,22280" in ai.document("a.xlsx", buf.getvalue())["text"]
    assert ai.document("x.pdf", b"%PDF-1.7 ...")["type"] == "document"
    with pytest.raises(ai.AIError):
        ai.document("a.docx", b"not a zip")


def test_big_agency_pdf_is_read_as_text(monkeypatch):
    from pypdf import PdfWriter
    import io
    monkeypatch.setattr(ai, "DIRECT", 100)
    out = io.BytesIO()
    w = PdfWriter()
    w.add_blank_page(200, 200)
    w.write(out)
    with pytest.raises(ai.AIError, match="pictures"):
        ai.document("a.pdf", out.getvalue())
    with pytest.raises(ai.AIError, match="damaged"):
        ai.document("a.pdf", b"%PDF-1.7 junk" * 20)
    with pytest.raises(ai.AIError, match="20 MB"):
        ai.document("a.png", b"\x89PNG" + b"0" * 200)
