"""A trip as a spreadsheet: for downloading, and for the copy kept in Google Drive."""
import io
from datetime import date

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from . import db, maps, monitor, spending, trips
from .i18n import tr
from .models import KIND_NAMES

KIND = {"expense": "Expense", "income": "Income", "transfer": "Transfer"}


def tabs(user_id: int, trip_id: int) -> list[tuple[str, list[list]]]:
    """Every tab as (name, rows). The first row of each is its heading. Dates stay as YYYY-MM-DD text here."""
    t = trips.get_trip(user_id, trip_id)
    s = spending.summary(user_id, trip_id)
    cur, names = t["currency"], {p["id"]: p["name"] for p in s["people"]}
    yes = lambda v: tr("Yes") if v else tr("No")

    about = [[tr("Trip"), t["title"]], [tr("Destination"), t["destination"]], [tr("Starts"), t["start_date"]],
             [tr("Ends"), t["end_date"]], [tr("Time zone"), t["timezone"]], [tr("Currency"), cur],
             [tr("Budget"), t["budget"]], [tr("Planned costs in {cur}", cur=cur), t["spend"]["planned"]],
             [tr("Total spent"), s["total"]], [tr("My share"), s["mine"]], [tr("Notes"), t["notes"]], [],
             [tr("The travel app replaces this sheet when the trip changes. Make changes in the app, not here.")]]
    at = {p["item_id"]: (p["lat"], p["lon"]) for p in reversed(maps.of_trip(user_id, trip_id)["pins"])}
    plan = [[tr(x) for x in ("Date", "Starts", "Ends on", "Ends", "Type", "What", "Place", "Cost", "Currency", "Booked",
                             "Booking reference", "Details", "Latitude", "Longitude")]]
    plan += [[i["day"], i["start_time"], i["end_day"], i["end_time"], tr(KIND_NAMES[i["kind"]]), i["title"], i["location"],
              i["cost"], (i["currency"] or cur) if i["cost"] else None, yes(i["booked"]), i["confirmation"], i["details"],
              *at.get(i["id"], (None, None))]
             for i in t["items"]]
    paid = [[tr(x) for x in ("Date", "Type", "What", "Category", "Amount", "Currency", "Exchange rate")]
            + [tr("Value in {cur}", cur=cur), tr("Paid by"), tr("Paid to"), tr("Receipt photo")]
            + [tr("{name}'s share", name=n) for n in names.values()]]
    paid += [[e["day"], tr(KIND[e["kind"]]), e["title"], None if e["kind"] == "transfer" else tr(KIND_NAMES[e["category"]]),
              e["amount"], e["currency"], e["rate"], e["value"], names[e["payer_id"]], names.get(e["to_id"]),
              yes(e["receipt_id"])] + [None if e["kind"] == "transfer" else e["parts"].get(p, 0) for p in names]
             for e in reversed(s["expenses"])]
    owes = [[tr("Traveller"), tr("Paid"), tr("Share"), tr("Balance")]]
    owes += [[p["name"], p["paid"], p["share"], p["balance"]] for p in s["people"]]
    if s["settle"]:
        owes += [[], [tr("To settle up"), tr("Pays"), tr("Amount in {cur}", cur=cur)]]
        owes += [[names[x["from_id"]], names[x["to_id"]], x["amount"]] for x in s["settle"]]
    todo = [[tr("Checklist"), tr("Done")]] + [[c["text"], yes(c["done"])] for c in t["checklist"]]
    out = [(tr("Trip"), about), (tr("Plan"), plan), (tr("Spending"), paid), (tr("Who owes whom"), owes),
           (tr("Checklist"), todo)]
    watches = [monitor.view(w) for w in db.rows("SELECT * FROM watches WHERE trip_id=? ORDER BY id", trip_id)]
    if watches:
        fares = [[tr(x) for x in ("From", "To", "Depart", "Return", "Adults", "Fare now", "Lowest seen", "My target",
                                  "Paid", "Currency")]]
        fares += [[w["origin"], w["destination"], w["depart_date"], w["return_date"], w["adults"],
                   (w["stats"] or {}).get("current"), (w["stats"] or {}).get("low"), w["target_price"], w["paid_price"],
                   w["currency"]] for w in watches]
        out.append((tr("Fares"), fares))
    return out


def _day(v) -> date | None:
    try:
        return date.fromisoformat(v) if isinstance(v, str) and len(v) == 10 else None
    except ValueError:
        return None


def build(content: list[tuple[str, list[list]]]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    for name, rows in content:
        sheet = book.create_sheet(name)
        about = sheet is book.worksheets[0]
        for r, row in enumerate(rows, 1):
            for c, v in enumerate(row, 1):
                cell = sheet.cell(r, c)
                if day := _day(v):
                    cell.value, cell.number_format = day, "yyyy-mm-dd"
                elif isinstance(v, str):
                    # Typed as text, so words that start with "=" never run as a formula.
                    cell.value, cell.data_type = ILLEGAL_CHARACTERS_RE.sub("", v), "s"
                else:
                    cell.value = v
                    if v is not None:
                        cell.number_format = "#,##0.######" if v % 1 else "#,##0"
                if (c == 1 and len(row) > 1) if about else r == 1:
                    cell.font = Font(bold=True)
        if not about:
            sheet.freeze_panes = "A2"
        for c in range(1, sheet.max_column + 1):
            longest = max((sum(2 if ord(ch) > 0x2e80 else 1 for ch in str(row[c - 1])) for row in rows
                           if len(row) >= c and len(row) > 1 and row[c - 1] is not None), default=0)
            sheet.column_dimensions[get_column_letter(c)].width = min(max(longest + 2, 9), 50)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
