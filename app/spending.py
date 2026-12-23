"""What a trip actually cost: who paid, who shares it, and who owes whom.

Sums are done in whole cents (or whole yen), so shares always add up to the bill and balances to zero.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from . import ai, db, trips
from .i18n import tr
from .models import ExpenseIn, PersonIn

NO_CENTS = {"JPY", "KRW", "VND", "ISK", "CLP", "PYG", "UGX", "XAF", "XOF", "XPF"}


MAX_PHOTO = 3_500_000  # bytes; the page shrinks photos well below this before sending them


def _scale(currency: str) -> int:
    return 1 if currency in NO_CENTS else 100


def _units(amount: float, rate: float, scale: int) -> int:
    return int((Decimal(str(amount)) * Decimal(str(rate)) * scale).quantize(Decimal(1), ROUND_HALF_UP))


def split(total: int, weights: list[float], turn: int = 0) -> list[int]:
    """Divide whole units by weight. Leftover units go to the largest remainders; `turn` rotates who wins ties."""
    parts = [Decimal(str(w)) for w in weights]
    whole = sum(parts)
    exact = [total * p / whole for p in parts]
    out = [int(x) for x in exact]
    order = sorted((i for i in range(len(parts)) if parts[i]),
                   key=lambda i: (out[i] - exact[i], (i + turn) % len(parts)))
    for i in order[:total - sum(out)]:
        out[i] += 1
    return out


def settle(balances: dict[int, int]) -> list[tuple[int, int, int]]:
    """Payments (from, to, units) that bring everyone to zero: at most one fewer than there are people."""
    owes = {p: -b for p, b in balances.items() if b < 0}
    owed = {p: b for p, b in balances.items() if b > 0}
    out = []
    while owes and owed:
        a, b = max(owes, key=owes.get), max(owed, key=owed.get)
        pay = min(owes[a], owed[b])
        out.append((a, b, pay))
        for side, who in ((owes, a), (owed, b)):
            side[who] -= pay
            if not side[who]:
                del side[who]
    return out


# ---------- travellers ----------

def people(trip: dict) -> list[dict]:
    """The travellers on a trip, starting with the user."""
    sql = "SELECT id,name,is_me FROM people WHERE trip_id=? ORDER BY is_me DESC, id"
    found = db.rows(sql, trip["id"])
    if not found:
        name = db.one("SELECT name FROM users WHERE id=?", trip["user_id"])["name"] or tr("Me")
        db.run("INSERT INTO people(trip_id,name,is_me) SELECT ?,?,1 WHERE NOT EXISTS"
               "(SELECT 1 FROM people WHERE trip_id=?)", trip["id"], name[:60], trip["id"])
        found = db.rows(sql, trip["id"])
    return found


def _owned_person(user_id: int, person_id: int) -> dict:
    p = db.one("SELECT p.* FROM people p JOIN trips t ON t.id=p.trip_id WHERE p.id=? AND t.user_id=?",
               person_id, user_id)
    if not p:
        raise trips.NotFound(tr("That traveller doesn't exist."))
    return p


def _free_name(trip: dict, name: str, but: int = 0) -> None:
    if any(p["name"].casefold() == name.casefold() and p["id"] != but for p in people(trip)):
        raise ValueError(tr("There is already a traveller with that name."))


def add_person(user_id: int, trip_id: int, data: PersonIn) -> int:
    trip = trips.owned_trip(user_id, trip_id)
    _free_name(trip, data.name)
    return db.insert("people", trip_id=trip_id, name=data.name, is_me=0)


def rename_person(user_id: int, person_id: int, data: PersonIn) -> None:
    p = _owned_person(user_id, person_id)
    _free_name(trips.owned_trip(user_id, p["trip_id"]), data.name, but=person_id)
    db.update("people", person_id, name=data.name)


def remove_person(user_id: int, person_id: int) -> None:
    p = _owned_person(user_id, person_id)
    if p["is_me"]:
        raise ValueError(tr("You can't remove yourself."))
    if db.one("SELECT 1 AS x FROM expenses WHERE payer_id=? OR to_id=?", person_id, person_id) or \
            db.one("SELECT 1 AS x FROM expense_shares WHERE person_id=?", person_id):
        raise ValueError(tr("{name} is part of an expense. Change or delete that expense first.", name=p["name"]))
    db.run("DELETE FROM people WHERE id=?", person_id)


# ---------- expenses ----------

def owned_expense(user_id: int, expense_id: int) -> dict:
    e = db.one("SELECT e.* FROM expenses e JOIN trips t ON t.id=e.trip_id WHERE e.id=? AND t.user_id=?",
               expense_id, user_id)
    if not e:
        raise trips.NotFound(tr("That expense doesn't exist."))
    return e


def _save(trip: dict, data: ExpenseIn, expense_id: int | None) -> int:
    values = data.model_dump(exclude={"shares", "receipt_id"})
    values["currency"] = values["currency"] or trip["currency"]
    if values["currency"] == trip["currency"]:
        values["rate"] = 1
    elif not values["rate"]:
        raise ValueError(tr("Enter the exchange rate from {a} to {b}.", a=values["currency"], b=trip["currency"]))
    if not _units(data.amount, values["rate"], _scale(trip["currency"])):
        raise ValueError(tr("The amount is too small."))
    known = {p["id"] for p in people(trip)}
    if ({data.payer_id, *data.shares} | ({data.to_id} if data.to_id else set())) - known:
        raise trips.NotFound(tr("That traveller doesn't exist."))
    if data.item_id and not db.one("SELECT 1 AS x FROM items WHERE id=? AND trip_id=?", data.item_id, trip["id"]):
        raise trips.NotFound(tr("That plan item doesn't exist."))
    if data.receipt_id and not db.one(
            "SELECT 1 AS x FROM receipts WHERE id=? AND trip_id=? AND (expense_id IS NULL OR expense_id=?)",
            data.receipt_id, trip["id"], expense_id):
        raise trips.NotFound(tr("That photo doesn't exist."))
    cols = list(values)
    with db.connect() as c:  # the expense and its shares are saved together or not at all
        if expense_id is None:
            expense_id = c.execute(
                f"INSERT INTO expenses(trip_id,created_at,{','.join(cols)}) VALUES(?,?{',?' * len(cols)})",
                (trip["id"], db.now(), *values.values())).lastrowid
        else:
            c.execute(f"UPDATE expenses SET {','.join(f'{k}=?' for k in cols)} WHERE id=?",
                      (*values.values(), expense_id))
            c.execute("DELETE FROM expense_shares WHERE expense_id=?", (expense_id,))
        c.executemany("INSERT INTO expense_shares VALUES(?,?,?)",
                      [(expense_id, p, w) for p, w in data.shares.items() if w])
        c.execute("DELETE FROM receipts WHERE expense_id=? AND id IS NOT ?", (expense_id, data.receipt_id))
        c.execute("UPDATE receipts SET expense_id=? WHERE id=?", (expense_id, data.receipt_id))
    return expense_id


def add_expense(user_id: int, trip_id: int, data: ExpenseIn) -> int:
    return _save(trips.owned_trip(user_id, trip_id), data, None)


def change_expense(user_id: int, expense_id: int, data: ExpenseIn) -> None:
    e = owned_expense(user_id, expense_id)
    _save(trips.owned_trip(user_id, e["trip_id"]), data, expense_id)


def remove_expense(user_id: int, expense_id: int) -> None:
    owned_expense(user_id, expense_id)
    db.run("DELETE FROM expenses WHERE id=?", expense_id)


# ---------- receipt photos ----------

def add_receipt(user_id: int, trip_id: int, data: bytes) -> int:
    """Keep a photo until its expense is saved. Photos nobody saved within a day are cleared out."""
    trips.owned_trip(user_id, trip_id)
    media = ai.image_type(data)
    if not media:
        raise ValueError(tr("That isn't a photo this app can open. Use a JPEG, PNG or WebP image."))
    if len(data) > MAX_PHOTO:
        raise ValueError(tr("That photo is too large."))
    old = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
    db.run("DELETE FROM receipts WHERE expense_id IS NULL AND created_at<?", old)
    return db.insert("receipts", trip_id=trip_id, media=media, data=data, created_at=db.now())


def owned_receipt(user_id: int, receipt_id: int) -> dict:
    r = db.one("SELECT r.* FROM receipts r JOIN trips t ON t.id=r.trip_id WHERE r.id=? AND t.user_id=?",
               receipt_id, user_id)
    if not r:
        raise trips.NotFound(tr("That photo doesn't exist."))
    return r


def drop_unsaved_receipt(user_id: int, receipt_id: int) -> None:
    owned_receipt(user_id, receipt_id)
    db.run("DELETE FROM receipts WHERE id=? AND expense_id IS NULL", receipt_id)


async def read_receipt(user_id: int, receipt_id: int) -> dict:
    r = owned_receipt(user_id, receipt_id)
    return await ai.read_receipt(r["media"], r["data"], trips.owned_trip(user_id, r["trip_id"]))


def summary(user_id: int, trip_id: int) -> dict:
    """Everything the spending page shows, in the trip's currency."""
    trip = trips.owned_trip(user_id, trip_id)
    who = people(trip)
    me = next(p["id"] for p in who if p["is_me"])
    scale = _scale(trip["currency"])
    out = lambda units: units / scale if scale > 1 else units
    shares = defaultdict(dict)
    for s in db.rows("SELECT s.* FROM expense_shares s JOIN expenses e ON e.id=s.expense_id WHERE e.trip_id=? "
                     "ORDER BY s.person_id", trip_id):
        shares[s["expense_id"]][s["person_id"]] = s["weight"]
    expenses = db.rows("SELECT e.*, r.id AS receipt_id FROM expenses e LEFT JOIN receipts r ON r.expense_id=e.id "
                       "WHERE e.trip_id=? ORDER BY e.day DESC, e.id DESC", trip_id)

    paid, share, balance = defaultdict(int), defaultdict(int), defaultdict(int)
    by_category, by_day = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    rates: dict[str, float] = {}
    for e in expenses:
        if e["currency"] != trip["currency"]:
            rates.setdefault(e["currency"], e["rate"])
        value = _units(e["amount"], e["rate"], scale)
        e["value"], e["shares"] = out(value), shares[e["id"]]
        if e["kind"] == "transfer":
            balance[e["payer_id"]] += value
            balance[e["to_id"]] -= value
            continue
        sign = -1 if e["kind"] == "income" else 1  # a refund lowers what everyone who shares it spent
        ids = list(e["shares"])
        parts = dict(zip(ids, split(value, list(e["shares"].values()), e["id"])))
        e["parts"] = {p: out(v) for p, v in parts.items()}
        paid[e["payer_id"]] += sign * value
        balance[e["payer_id"]] += sign * value
        for p, v in parts.items():
            share[p] += sign * v
            balance[p] -= sign * v
        for group in (by_category[e["category"]], by_day[e["day"]]):
            group[0] += sign * value
            group[1] += sign * parts.get(me, 0)

    total = sum(share.values())
    rows = lambda groups: [{"key": k, "total": out(t), "mine": out(m)} for k, (t, m) in groups]
    return {
        "trip": {k: trip[k] for k in ("id", "title", "destination", "start_date", "end_date", "currency", "budget")},
        "people": [p | {"paid": out(paid[p["id"]]), "share": out(share[p["id"]]), "balance": out(balance[p["id"]])}
                   for p in who],
        "expenses": expenses, "total": out(total), "mine": out(share[me]),
        "settle": [{"from_id": a, "to_id": b, "amount": out(v)} for a, b, v in settle(balance)],
        "categories": rows(sorted(by_category.items(), key=lambda x: -x[1][0])),
        "days": rows(sorted(by_day.items())), "rates": rates,
        # Booked in the plan, but not recorded as paid yet.
        "unrecorded": db.rows("SELECT id,kind,title,day,cost,currency FROM items i WHERE trip_id=? AND booked=1 AND "
                              "cost>0 AND NOT EXISTS(SELECT 1 FROM expenses WHERE item_id=i.id) ORDER BY day, id",
                              trip_id),
    }
