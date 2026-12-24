// Trips and their plans.
import { commas, sentences, T } from "./language.js";
import { act, api, cash, confirmBox, F, form, h, me, money, nice, render, route, safe, span, toast } from "./core.js";
import { watchForm } from "./fares.js";
import { mapOnTrip } from "./map.js";

export async function tripsPage() {
  const list = await api("GET", "/api/trips");
  const today = new Date().toLocaleDateString("en-CA");
  return [h("div", { class: "head" }, h("h1", {}, T("Trips")), h("div", { class: "row" },
    h("a", { class: "button main", href: "#/import" }, T("Import a plan")),
    act(T("New trip"), () => form(T("New trip"), F.trip, { currency: me.currency }, T("Create trip"), async v => {
      location.hash = `#/trips/${(await api("POST", "/api/trips", v)).id}`; })))),
  list.length ? h("ul", { class: "trips" }, list.map(t => h("li", {},
    h("a", { href: `#/trips/${t.id}`, class: t.end_date && t.end_date < today ? "past" : "" },
      h("span", { class: "soft" }, t.start_date ? nice(t.start_date) : T("No dates yet")),
      h("h2", {}, t.title), h("span", { class: "soft" }, T(t.item_count === 1 ? T("1 plan item") : "{n} plan items", { n: t.item_count }))))))
    : h("div", { class: "sheet stack" }, h("h2", {}, T("No trips yet")),
      h("p", {}, T("Import a plan you already have, such as an agency quote, a spreadsheet or a booking email. Or start one from scratch."))),
    !me.demo && !me.features.drive_save && h("p", { class: "sheet note below" }, T("Want a copy in your Google Drive?"), " ", h("a", { href: "/auth/connect/drive_save" }, T("Turn on saving to Drive"))),
    me.drive.error && me.features.drive_save && h("p", { class: "sheet note warning below" }, T("The copy in Google Drive isn't up to date."), " ", h("a", { href: "#/settings" }, T("See Settings")))];
}

export function tripTabs(id, on) {
  return h("nav", { class: "tabs noprint", "aria-label": T("Trip") }, [["plan", "", T("Plan")], ["map", "/map", T("Map")], ["spending", "/spending", T("Spending")]].map(([k, path, name]) =>
    h("a", { href: `#/trips/${id}${path}`, "aria-current": k === on ? "page" : null }, name)));
}

export function itemForm(tripId, i, done) {
  return form(i.id ? T("Edit plan item") : T("Add to the plan"), F.item, i, T("Save"), async v => {
    await (i.id ? api("PUT", `/api/items/${i.id}`, v) : api("POST", `/api/trips/${tripId}/items`, { ...v, lat: i.lat ?? null, lon: i.lon ?? null })); done(); },
    i.id && (d => act(T("Delete"), () => { d.close(); confirmBox(T("Delete “{x}”?", { x: i.title }), T("Delete"), async () => { await api("DELETE", `/api/items/${i.id}`); done(); }); }, { class: "quiet bad" })));
}

export async function tripPage(id) {
  const [t, watches] = await Promise.all([api("GET", `/api/trips/${id}`), api("GET", "/api/watches")]);
  const base = `/api/trips/${id}`;
  const editItem = i => itemForm(id, i, render);
  const days = new Map();
  for (const i of t.items) days.set(i.day, [...(days.get(i.day) || []), i]);
  const n = d => t.start_date && d ? Math.round((new Date(d) - new Date(t.start_date)) / 864e5) + 1 : 0;
  const s = t.spend;
  const map = t.items.length || t.my_map ? mapOnTrip(id, t.my_map, render) : null;

  return [h("div", { class: "head" }, h("div", {}, h("h1", {}, t.title),
    h("p", { class: "soft" }, commas([t.destination, span(t)])), tripTabs(id, "plan")),
    h("div", { class: "row noprint" }, act(T("Add to the plan"), () => editItem({ day: t.start_date, kind: "activity" }), { class: "main" }),
      h("a", { class: "button", href: `#/import/${id}` }, T("Import into this trip")),
      act(T("Edit trip"), () => form(T("Edit trip"), F.trip, t, T("Save"), async v => { await api("PUT", base, v); render(); },
        d => act(T("Delete trip"), () => { d.close(); confirmBox(sentences([T("Delete “{x}” and everything in it? This can't be undone.", { x: t.title }), t.drive_url && T("The copy in your Google Drive stays.")]), T("Delete trip"),
          async () => { await api("DELETE", base); location.hash = "#/trips"; }); }, { class: "quiet bad" }))))),
  map,
  h("div", { class: "two" },
    h("section", { class: "sheet stack", "aria-label": T("Plan") }, h("p", { class: "key small soft" },
      h("span", {}, h("i", { class: "full" }), T("Booked")), h("span", {}, h("i"), T("Not booked"))),
      t.items.length ? h("div", { class: "route" }, [...days].map(([d, items]) => h("div", { class: "day" },
        h("h3", {}, d ? nice(d, { weekday: "short", day: "numeric", month: "short" }) : T("No date yet"),
          n(d) > 0 && h("span", { class: "soft small" }, T("Day {n}", { n: n(d) }))),
        items.map(i => h("div", { class: "stop" + (i.booked ? " booked" : "") },
          h("time", {}, i.kind === "hotel" ? T("Stay") : i.start_time ? (i.end_time ? T("{a} to {b}", { a: i.start_time, b: i.end_time }) : i.start_time) : T("Any time")),
          h("div", {}, h("p", {}, h("strong", {}, i.title), h("span", { class: "vh" }, " " + (i.booked ? T("(booked)") : T("(not booked)")))),
            i.location && h("p", { class: "soft" }, h("a", { href: `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(i.location)}`, target: "_blank", rel: "noopener noreferrer", "aria-label": T("Map of {x}", { x: i.location }) }, i.location)),
            h("p", { class: "soft small" }, commas([i.end_day && T("Until {x}", { x: nice(i.end_day, { day: "numeric", month: "short" }) }),
              i.cost && money(i.cost, i.currency || t.currency), i.confirmation && T("Ref {x}", { x: i.confirmation })])),
            i.details && h("details", { class: "small" }, h("summary", {}, T("Details")), h("p", { class: "soft" }, i.details))),
          act(T("Edit"), () => editItem(i), { class: "quiet", "aria-label": T("Edit {x}", { x: i.title }) }))))))
        : h("p", {}, T("The plan is empty. Add the first item, or import a document."))),

    h("div", { class: "stack" },
      t.checks.length > 0 && t.items.length > 0 && h("section", { class: "sheet stack" }, h("h2", {}, T("Worth a look")),
        h("ul", { class: "stack" }, t.checks.map(c => h("li", { class: `note ${c.level}` }, c.text)))),
      h("section", { class: "sheet stack" }, h("h2", {}, T("Costs")), h("dl", { class: "money" },
        h("dt", {}, T("Planned")), h("dd", {}, money(s.planned, s.currency)), h("dt", {}, T("Already booked")), h("dd", {}, money(s.booked, s.currency)),
        s.budget && [h("dt", {}, T("Budget")), h("dd", {}, money(s.budget, s.currency)),
          h("dt", {}, h("strong", {}, s.budget >= s.planned ? T("Left") : T("Over by"))), h("dd", {}, h("strong", {}, money(Math.abs(s.budget - s.planned), s.currency)))],
        t.spent !== 0 && [h("dt", {}, T("Actually spent")), h("dd", {}, cash(t.spent, t.currency)), h("dt", {}, T("My share")), h("dd", {}, cash(t.my_spent, t.currency))]),
        h("p", {}, h("a", { href: `#/trips/${id}/spending` }, T("See spending")))),
      h("section", { class: "sheet stack" }, h("h2", {}, T("Fares for this trip")),
        watches.filter(w => w.trip_id === t.id).map(w => h("p", {}, h("a", { href: "#/fares" }, route(w)), ": ",
          w.stats ? money(w.stats.current, w.currency) + (w.stats.simulated ? " " + T("(simulated)") : "") : T("not checked yet"))),
        h("div", {}, act(T("Watch a fare"), () => watchForm({ trip_id: t.id, destination: t.airports, depart_date: t.start_date, return_date: t.end_date })))),
      h("section", { class: "sheet stack" }, h("h2", {}, T("Checklist")), h("ul", {}, t.checklist.map(c => h("li", { class: "todo" },
        h("label", { class: "check" }, h("input", { type: "checkbox", checked: !!c.done, onchange: e =>
          api("PUT", `/api/checklist/${c.id}`, { done: e.target.checked }).catch(x => { toast(x.message); e.target.checked = !e.target.checked; }) }),
          h("span", {}, c.text)),
        act(T("Remove"), async () => { await api("DELETE", `/api/checklist/${c.id}`); render(); }, { class: "quiet small", "aria-label": T("Remove {x}", { x: c.text }) })))),
        h("form", { class: "row", onsubmit: async e => { e.preventDefault(); const f = e.target.text;
          try { await api("POST", `${base}/checklist`, { text: f.value }); render(); } catch (x) { toast(x.message); } } },
          h("input", { name: "text", required: true, "aria-label": T("New checklist line"), placeholder: T("Add a line") }), h("button", {}, T("Add")))),
      h("section", { class: "sheet stack noprint" }, h("h2", {}, T("Take it with you")), h("div", { class: "row" },
        me.features.calendar && act(T("Add to Google Calendar"), async () => { const r = await api("POST", `${base}/calendar`);
          toast(sentences([T("Calendar: {a} added, {b} updated.", { a: r.created, b: r.updated }), r.skipped && T("{n} without a date left out.", { n: r.skipped })])); }, { busy: T("Adding…") }),
        safe(t.drive_url) && h("a", { class: "button", href: t.drive_url, target: "_blank", rel: "noopener noreferrer" }, T("Open in Google Drive")),
        h("a", { class: "button", href: `${base}/trip.xlsx`, download: true }, T("Download as Excel")), h("a", { class: "button", href: `${base}/trip.ics`, download: true }, T("Download calendar file")), act(T("Print"), () => window.print())),
        !me.features.calendar && !me.demo && h("p", { class: "small soft" }, h("a", { href: "#/settings" }, T("Connect Google Calendar")), " ", T("to add the plan in one press.")))))];
}
