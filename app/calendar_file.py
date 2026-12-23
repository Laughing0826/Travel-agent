"""An .ics file of a trip, for any calendar app. Needs no Google permission."""
from datetime import timedelta, timezone

from . import google, trips


def _text(v: str) -> str:
    return v.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Lines are limited to 75 bytes, without cutting a character in half."""
    out, size = [], 0
    for ch in line:
        n = len(ch.encode())
        if size + n > 73:
            out.append("\r\n ")
            size = 1
        out.append(ch)
        size += n
    return "".join(out)


def build(trip: dict, items: list[dict], stamp: str) -> str:
    stamp = stamp.replace("-", "").replace(":", "")[:15] + "Z"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Travel agent//EN", f"X-WR-CALNAME:{_text(trip['title'])}"]
    for item in items:
        event = google.event_body(item, trip)
        if not event:
            continue
        lines += ["BEGIN:VEVENT", f"UID:item-{item['id']}@travel-agent", f"DTSTAMP:{stamp}"]
        start, end = trips.moments(item, trip)
        if start and item["kind"] != "hotel":
            utc = lambda t: t.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            lines += [f"DTSTART:{utc(start)}", f"DTEND:{utc(end or start + timedelta(hours=1))}"]
        else:
            lines += [f"DTSTART;VALUE=DATE:{event['start']['date'].replace('-', '')}",
                      f"DTEND;VALUE=DATE:{event['end']['date'].replace('-', '')}"]
        lines.append(f"SUMMARY:{_text(event['summary'])}")
        if event["location"]:
            lines.append(f"LOCATION:{_text(event['location'])}")
        lines += [f"DESCRIPTION:{_text(event['description'])}", "END:VEVENT"]
    return "\r\n".join(_fold(x) for x in lines + ["END:VCALENDAR"]) + "\r\n"
