"""Shapes shared by the web API, the plan importer and the chat agent."""
import re
from datetime import date, time
from typing import Annotated, Literal, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from . import places
from .i18n import tr


def _date(v: str) -> str:
    return date.fromisoformat(v).isoformat()


def _time(v: str) -> str:
    return time.fromisoformat(v).strftime("%H:%M")


def _tz(v: str) -> str:
    found = places.zone(v)
    if not found:
        raise ValueError(tr("use a big city in that time zone, such as Tokyo or London"))
    return found


def _airports(v: str) -> str:
    parts = [p.strip() for p in re.split("[,，、]", v) if p.strip()]
    codes = list(dict.fromkeys(c for p in parts for c in (places.airports(p) or p.upper()).split(",")))
    if not 1 <= len(codes) <= 4 or any(len(c) != 3 or not c.isascii() or not c.isalpha() for c in codes):
        raise ValueError(tr("use a city such as Osaka, or up to four 3-letter airport codes such as NRT,HND"))
    return ",".join(codes)


def _currency(v: str) -> str:
    v = v.strip().upper()
    if len(v) != 3 or not v.isascii() or not v.isalpha():
        raise ValueError(tr("use a 3-letter currency code such as HKD"))
    return v


Day = Annotated[str, AfterValidator(_date), Field(description="YYYY-MM-DD")]
Clock = Annotated[str, AfterValidator(_time), Field(description="24-hour HH:MM, local time")]
Zone = Annotated[str, AfterValidator(_tz), Field(description="IANA time zone, e.g. Asia/Tokyo")]
Airports = Annotated[str, AfterValidator(_airports), Field(
    description="IATA airport code, or several separated by commas, e.g. NRT,HND")]
Currency = Annotated[str, AfterValidator(_currency), Field(description="ISO currency code, e.g. HKD")]
Money = Annotated[float, Field(ge=0, le=1e9)]
Kind = Literal["flight", "hotel", "transport", "activity", "food", "meeting", "other"]
Cabin = Literal["economy", "premium_economy", "business", "first"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TripIn(Strict):
    title: str = Field(min_length=1, max_length=200)
    destination: Optional[str] = Field(None, max_length=200)
    start_date: Optional[Day] = None
    end_date: Optional[Day] = None
    timezone: Optional[Zone] = None
    currency: Optional[Currency] = None
    budget: Optional[Money] = None
    notes: Optional[str] = Field(None, max_length=10000)

    @model_validator(mode="after")
    def _order(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError(tr("the trip ends before it starts"))
        return self


class ItemIn(Strict):
    kind: Kind = "other"
    title: str = Field(min_length=1, max_length=300)
    day: Optional[Day] = None
    start_time: Optional[Clock] = None
    end_day: Optional[Day] = Field(None, description="Hotel check-out date, or arrival date if not the same day")
    end_time: Optional[Clock] = None
    tz: Optional[Zone] = Field(None, description="Time zone of start_time, if not the trip's")
    end_tz: Optional[Zone] = Field(None, description="Time zone of end_time, if not the same as tz")
    location: Optional[str] = Field(None, max_length=300)
    details: Optional[str] = Field(None, max_length=5000)
    cost: Optional[Money] = None
    currency: Optional[Currency] = None
    confirmation: Optional[str] = Field(None, max_length=100)
    booked: bool = False

    @model_validator(mode="after")
    def _order(self):
        if self.end_day and not self.day:
            raise ValueError(tr("an item with an end date needs a start date"))
        if self.day and self.end_day and self.end_day < self.day:
            raise ValueError(tr("the item ends before it starts"))
        return self


class PlacedItem(ItemIn):
    """An imported item that already has its spot on a map."""
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lon: Optional[float] = Field(None, ge=-180, le=180)


KIND_NAMES = {"flight": "Flight", "hotel": "Hotel", "transport": "Transport", "food": "Food", "activity": "Activity",
              "shopping": "Shopping", "fees": "Tax and fees", "meeting": "Meeting", "other": "Other"}
Category = Literal["flight", "hotel", "transport", "food", "activity", "shopping", "fees", "other"]
Paid = Annotated[float, Field(gt=0, le=1e9)]
Rate = Annotated[float, Field(gt=0, le=1e6, description="How much one unit of `currency` is worth in the trip's currency")]


class PersonIn(Strict):
    name: str = Field(min_length=1, max_length=60)


class ExpenseIn(Strict):
    kind: Literal["expense", "income", "transfer"] = "expense"
    title: str = Field(min_length=1, max_length=200)
    category: Category = "other"
    day: Day
    amount: Paid
    currency: Optional[Currency] = None
    rate: Optional[Rate] = None
    payer_id: int
    to_id: Optional[int] = None
    split: Literal["equal", "shares", "amounts"] = "equal"
    shares: dict[int, Annotated[float, Field(ge=0, le=1e9)]] = Field(default_factory=dict, max_length=50)
    item_id: Optional[int] = None
    receipt_id: Optional[int] = None

    @model_validator(mode="after")
    def _shared(self):
        if self.kind == "transfer":
            if not self.to_id or self.to_id == self.payer_id:
                raise ValueError(tr("choose two different people for a transfer"))
            self.shares = {}
            return self
        self.to_id = None
        if self.split == "equal":
            self.shares = {p: 1 for p, w in self.shares.items() if w}
        if not any(self.shares.values()):
            raise ValueError(tr("choose who shares this"))
        if self.split == "amounts" and abs(sum(self.shares.values()) - self.amount) >= 0.005:
            raise ValueError(tr("the amounts add up to {a}, not {b}", a=f"{sum(self.shares.values()):,.2f}",
                                b=f"{self.amount:,.2f}"))
        return self


class WatchIn(Strict):
    trip_id: Optional[int] = None
    origin: Airports
    destination: Airports
    depart_date: Day
    return_date: Optional[Day] = None
    adults: int = Field(1, ge=1, le=9)
    cabin: Cabin = "economy"
    max_stops: Optional[int] = Field(None, ge=0, le=2, description="0 for direct only; leave out for any")
    currency: Optional[Currency] = None
    target_price: Optional[Money] = Field(None, description="Alert at or below this total for all adults")
    paid_price: Optional[Money] = Field(None, description="Total already paid, once booked")
    by_email: bool = Field(True, description="Send this watch's reminders to the user's Gmail as well as the app")

    @model_validator(mode="after")
    def _order(self):
        if self.return_date and self.return_date < self.depart_date:
            raise ValueError(tr("the return is before the departure"))
        return self


class WatchChange(Strict):
    target_price: Optional[Money] = None
    paid_price: Optional[Money] = None
    active: Optional[bool] = None
    by_email: Optional[bool] = Field(None, description="Reminders by Gmail as well as in the app, or only in the app")
    trip_id: Optional[int] = None


class Draft(Strict):
    """A plan read from a document, waiting for the user's yes."""
    trip: TripIn
    items: list[PlacedItem] = Field(default_factory=list, max_length=400)
    watches: list[WatchIn] = Field(default_factory=list, max_length=6)
    checklist: list[str] = Field(default_factory=list, max_length=60)
