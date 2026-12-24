// All text goes in through textContent, never as HTML: plans, emails and web offers are other people's words.
import YUE from "/static/yue.js";

const LANGS = [["en", "English"], ["yue", "廣東話"]];
let lang = localStorage.getItem("lang") || (/^(zh|yue)/i.test(navigator.language) ? "yue" : "en");
const T = (text, v = {}) => (lang === "yue" && YUE[text] || text).replace(/{(\w+)}/g, (_, k) => v[k]);
const commas = parts => parts.filter(Boolean).join(lang === "yue" ? "，" : ", ");
const sentences = parts => parts.filter(Boolean).join(lang === "yue" ? "" : " ");
const locale = () => lang === "yue" ? "zh-HK" : "en-GB";
const route = w => T("{o} to {d}", { o: w.origin, d: w.destination });
const cap = x => (x[0].toUpperCase() + x.slice(1)).replace("_", " ");

const view = document.getElementById("view");
let me = null;

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "value" || k === "checked") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(3).filter(x => x !== null && x !== undefined && x !== false));
  return el;
}

async function api(method, path, body) {
  const opt = { method, headers: { "x-travel-agent": "1" } };
  if (body instanceof FormData) opt.body = body;
  else if (body !== undefined) { opt.body = JSON.stringify(body); opt.headers["content-type"] = "application/json"; }
  let r;
  try { r = await fetch(path, opt); } catch { throw new Error(T("Can't reach the app. Check your internet connection and try again.")); }
  const data = await r.json().catch(() => ({}));
  if (r.status === 401) { me = null; welcome(); throw new Error(T("Sign in first.")); }
  if (!r.ok) {
    const d = data.detail;
    throw new Error(Array.isArray(d)
      ? d.map(x => { const own = x.type === "value_error", field = Object.values(F).flat().find(f => f[0] === x.loc.at(-1));
        const why = own ? x.msg.replace("Value error, ", "") : lang === "yue" ? T("this isn't filled in correctly") : x.msg;
        return field ? `${T(field[1])}${lang === "yue" ? "：" : ": "}${why}` : why; }).join(". ")
      : d || T("Something went wrong ({n}).", { n: r.status }));
  }
  return data;
}

let toastTimer;
function toast(text) {
  const t = document.getElementById("toast");
  t.textContent = text; t.className = "on";
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.className = "", 5000);
}
const act = (label, fn, props = {}) => {
  const b = h("button", { type: "button", ...props, onclick: async () => {
    const was = b.textContent;
    b.disabled = true; if (props.busy) b.textContent = props.busy;
    try { await fn(); } catch (e) { toast(e.message); } finally { b.disabled = false; b.textContent = was; }
  } }, label);
  b.removeAttribute("busy");
  return b;
};

const money = (n, cur) => `${cur} ${Math.round(n).toLocaleString("en")}`;
const cash = (n, cur) => `${n < 0 ? "-" : ""}${cur && cur + " "}${Math.abs(n).toLocaleString("en", { minimumFractionDigits: Number.isInteger(n) ? 0 : 2, maximumFractionDigits: 2 })}`;
const nice = (d, opt = { day: "numeric", month: "short", year: "numeric" }) =>
  d ? new Date(d.length === 10 ? d + "T12:00" : d).toLocaleDateString(locale(), opt) : "";
const when = d => d ? new Date(d).toLocaleString(locale(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : T("never");
const span = t => t.start_date ? (t.end_date && t.end_date !== t.start_date ? T("{a} to {b}", { a: nice(t.start_date), b: nice(t.end_date) }) : nice(t.start_date)) : T("No dates yet");

// ---------- forms ----------

const F = {
  trip: [["title", "Trip name", "text", { required: true, wide: true }], ["destination", "Destination", "text"],
    ["start_date", "Starts", "date"], ["end_date", "Ends", "date"],
    ["timezone", "Time zone", "text", { placeholder: "Same as destination" }], ["budget", "Budget", "number"],
    ["currency", "Currency", "text", { maxlength: 3 }], ["notes", "Notes", "area", { wide: true }]],
  item: [["title", "What", "text", { required: true, wide: true }],
    ["kind", "Type", ["flight", "hotel", "transport", "activity", "food", "meeting", "other"]],
    ["day", "Date", "date"], ["start_time", "Starts", "time"], ["end_day", "Ends on (if later)", "date"], ["end_time", "Ends", "time"],
    ["location", "Place", "text"], ["cost", "Cost", "number"], ["currency", "Currency", "text", { maxlength: 3 }],
    ["confirmation", "Booking reference", "text"], ["tz", "Start time zone (if different)", "text"], ["end_tz", "End time zone (if different)", "text"],
    ["details", "Details", "area", { wide: true }], ["booked", "Booked", "check"]],
  watch: [["origin", "From (city or airport)", "text", { required: true, placeholder: "HKG" }],
    ["destination", "To (city or airport)", "text", { required: true, placeholder: "Osaka" }],
    ["depart_date", "Depart", "date", { required: true }], ["return_date", "Return (blank for one way)", "date"],
    ["adults", "Adults", "number", { min: 1, max: 9 }], ["cabin", "Cabin", ["economy", "premium_economy", "business", "first"]],
    ["max_stops", "Stops", [["", "Any"], ["0", "Direct only"], ["1", "Up to 1"], ["2", "Up to 2"]]],
    ["target_price", "Alert me at or below (total)", "number"], ["currency", "Currency", "text", { maxlength: 3 }],
    ["by_email", "Send reminders", [["1", "In the app and by Gmail"], ["0", "In the app only"]], { wide: true }]],
  // Labels only: the expense form is built by hand, below.
  expense: [["title", "What"], ["amount", "Amount"], ["currency", "Currency"], ["rate", "Exchange rate"], ["category", "Category"],
    ["payer_id", "Paid by"], ["to_id", "Paid to"], ["day", "Date"], ["shares", "Split"]],
  person: [["name", "Name", "text", { required: true, maxlength: 60 }]],
};

function form(title, fields, values, saveLabel, save, extra) {
  const problem = h("p", { class: "problem", role: "alert" });
  const inputs = {};
  const rows = fields.map(([name, label, type, opt = {}]) => {
    const v = values[name] ?? "";
    let input;
    if (Array.isArray(type)) {
      input = h("select", { name }, type.map(o => Array.isArray(o) ? h("option", { value: o[0] }, T(o[1]))
        : h("option", { value: o }, T(cap(o)))));
      input.value = String(v);
      if (input.selectedIndex < 0) input.selectedIndex = 0;
    } else if (type === "area") input = h("textarea", { name, rows: 3, value: v });
    else if (type === "check") input = h("input", { type: "checkbox", name, checked: !!v });
    else { const { wide, ...attrs } = opt; if (attrs.placeholder) attrs.placeholder = T(attrs.placeholder); input = h("input", { name, type, value: v, ...(type === "number" ? { min: 0, step: "any" } : {}), ...attrs }); }
    inputs[name] = [input, type];
    return type === "check" ? h("label", { class: "check wide" }, input, h("span", {}, T(label)))
      : h("label", { class: opt.wide ? "wide" : "" }, T(label), input);
  });
  const d = h("dialog", { "aria-label": title });
  const go = h("button", { class: "main" }, saveLabel);
  d.append(h("form", { onsubmit: async e => {
    e.preventDefault();
    const out = {};
    for (const [k, [el, type]] of Object.entries(inputs))
      out[k] = type === "check" ? el.checked : el.value === "" ? null
        : type === "number" || k === "max_stops" || k === "by_email" ? Number(el.value) : el.value;
    go.disabled = true;
    try { await save(out); d.close(); } catch (err) { problem.textContent = err.message; } finally { go.disabled = false; }
  } }, h("h2", {}, title), h("div", { class: "fields" }, rows), problem,
    h("div", { class: "row" }, go, h("button", { type: "button", onclick: () => d.close() }, T("Cancel")), extra && extra(d))));
  d.addEventListener("close", () => d.remove());
  document.body.append(d); d.showModal();
  return d;
}

function confirmBox(question, label, fn) {
  const d = h("dialog", { "aria-label": question }, h("div", { class: "stack" }, h("p", {}, question), h("div", { class: "row" },
    act(label, async () => { await fn(); d.close(); }, { class: "bad" }),
    h("button", { type: "button", onclick: () => d.close() }, T("Keep it")))));
  d.addEventListener("close", () => d.remove());
  document.body.append(d); d.showModal();
}

// ---------- pages ----------

function langPicker() {
  return h("div", { class: "langs", role: "group", "aria-label": "Language / 語言" }, LANGS.map(([code, name]) =>
    h("button", { type: "button", lang: code === "yue" ? "yue-Hant-HK" : "en", "aria-pressed": String(code === lang), onclick: () => setLang(code).catch(e => toast(e.message)) }, name)));
}

async function setLang(code) {
  if (me) await api("PUT", "/api/language", { lang: code });
  useLang(code);
  me ? render() : welcome();
}

function useLang(code) {
  lang = code; localStorage.setItem("lang", code);
  document.documentElement.lang = code === "yue" ? "yue-Hant-HK" : "en";
  document.title = T("Travel agent");
  for (const el of document.querySelectorAll("[data-t]")) el.textContent = T(el.dataset.t);
}

function welcome() {
  document.getElementById("bar").hidden = true;
  const notices = {
    cancelled: T("Sign-in was cancelled."), expired: T("That sign-in took too long. Try again."),
    google: T("Google didn't complete the sign-in. Try again."),
    not_allowed: T("That Google account isn't on this app's list. Add it to ALLOWED_EMAILS, or use another account."),
    other_account: T("Choose the same Google account you signed in with.") };
  const n = notices[new URLSearchParams(location.search).get("notice")];
  view.replaceChildren(h("div", { class: "welcome" }, langPicker(), h("h1", {}, T("Your trips, on one line")),
    n && h("p", { class: "problem", role: "alert" }, n),
    h("div", { class: "sheet route" }, h("div", { class: "day" },
      h("div", { class: "stop booked" }, h("p", {}, T("Bring in the plans you've already made"))),
      h("div", { class: "stop booked" }, h("p", {}, T("Watch fares from Hong Kong, day and night"))),
      h("div", { class: "stop" }, h("p", {}, T("Hear about it when the price is right"))))),
    h("div", {}, h("a", { class: "button main", href: "/auth/login" }, T("Sign in with Google")))));
}

async function tripsPage() {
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

function tripTabs(id, on) {
  return h("nav", { class: "tabs noprint", "aria-label": T("Trip") }, [["plan", "", T("Plan")], ["spending", "/spending", T("Spending")]].map(([k, path, name]) =>
    h("a", { href: `#/trips/${id}${path}`, "aria-current": k === on ? "page" : null }, name)));
}

async function tripPage(id) {
  const [t, watches] = await Promise.all([api("GET", `/api/trips/${id}`), api("GET", "/api/watches")]);
  const base = `/api/trips/${id}`;
  const editItem = i => form(i.id ? T("Edit plan item") : T("Add to the plan"), F.item, i, T("Save"), async v => {
    await (i.id ? api("PUT", `/api/items/${i.id}`, v) : api("POST", `${base}/items`, v)); render(); },
    i.id && (d => act(T("Delete"), () => { d.close(); confirmBox(T("Delete “{x}”?", { x: i.title }), T("Delete"), async () => { await api("DELETE", `/api/items/${i.id}`); render(); }); }, { class: "quiet bad" })));
  const days = new Map();
  for (const i of t.items) days.set(i.day, [...(days.get(i.day) || []), i]);
  const n = d => t.start_date && d ? Math.round((new Date(d) - new Date(t.start_date)) / 864e5) + 1 : 0;
  const s = t.spend;

  return [h("div", { class: "head" }, h("div", {}, h("h1", {}, t.title),
    h("p", { class: "soft" }, commas([t.destination, span(t)])), tripTabs(id, "plan")),
    h("div", { class: "row noprint" }, act(T("Add to the plan"), () => editItem({ day: t.start_date, kind: "activity" }), { class: "main" }),
      h("a", { class: "button", href: `#/import/${id}` }, T("Import into this trip")),
      act(T("Edit trip"), () => form(T("Edit trip"), F.trip, t, T("Save"), async v => { await api("PUT", base, v); render(); },
        d => act(T("Delete trip"), () => { d.close(); confirmBox(sentences([T("Delete “{x}” and everything in it? This can't be undone.", { x: t.title }), t.drive_url && T("The copy in your Google Drive stays.")]), T("Delete trip"),
          async () => { await api("DELETE", base); location.hash = "#/trips"; }); }, { class: "quiet bad" }))))),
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
        h("a", { class: "button", href: `${base}/trip.xlsx` }, T("Download as Excel")), h("a", { class: "button", href: `${base}/trip.ics` }, T("Download calendar file")), act(T("Print"), () => window.print())),
        !me.features.calendar && !me.demo && h("p", { class: "small soft" }, h("a", { href: "#/settings" }, T("Connect Google Calendar")), " ", T("to add the plan in one press.")))))];
}

// ---------- spending ----------

const CATS = { flight: ["✈️", "Flight"], hotel: ["🏨", "Hotel"], transport: ["🚆", "Transport"], food: ["🍜", "Food"],
  activity: ["🎟️", "Activity"], shopping: ["🛍️", "Shopping"], fees: ["🧾", "Tax and fees"], other: ["💴", "Other"] };
const SPLITS = [["equal", "Equally"], ["shares", "By shares"], ["amounts", "By amount"]];
const KINDS = [["expense", "Expense"], ["income", "Income"], ["transfer", "Transfer"]];
const cents = cur => { try { return new Intl.NumberFormat("en", { style: "currency", currency: cur }).resolvedOptions().maximumFractionDigits; } catch { return 2; } };
const todayIso = () => new Date().toLocaleDateString("en-CA");
let look = { by: "categories", who: "total" };

function seg(label, options, value, change) {
  return h("div", { class: "langs", role: "group", "aria-label": label }, options.map(([k, name]) =>
    h("button", { type: "button", "aria-pressed": String(k === value), onclick: () => change(k) }, name)));
}

// Shrinks the photo before it's sent. Redrawing it also drops hidden details such as where it was taken.
async function shrink(file) {
  let img;
  try { img = await createImageBitmap(file); } catch { throw new Error(T("This browser can't open that photo. Use a JPEG or PNG.")); }
  const k = Math.min(1, 2000 / Math.max(img.width, img.height)), c = h("canvas");
  c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
  const g = c.getContext("2d"); g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height); g.drawImage(img, 0, 0, c.width, c.height);
  return new Promise((ok, no) => c.toBlob(b => b ? ok(b) : no(new Error(T("This browser can't open that photo. Use a JPEG or PNG."))), "image/jpeg", .85));
}

function expenseForm(s, e, done, scan) {
  const cur = s.trip.currency, v = { ...e, shares: e.shares || Object.fromEntries(s.people.map(p => [p.id, 1])) };
  const pick = (options, value) => { const el = h("select", {}, options.map(([k, n]) => h("option", { value: k }, n))); el.value = String(value); return el; };
  const names = s.people.map(p => [p.id, p.name]), other = s.people.find(p => p.id !== v.payer_id);
  const title = h("input", { required: true, maxlength: 200, value: v.title || "" }), amount = h("input", { type: "number", required: true, min: 0, step: "any", inputmode: "decimal", value: v.amount ?? "" });
  const currency = h("input", { maxlength: 3, required: true, value: v.currency || cur }), rate = h("input", { type: "number", min: 0, step: "any", value: v.rate && v.currency !== cur ? v.rate : s.rates[v.currency] ?? "" });
  const category = pick(Object.entries(CATS).map(([k, [icon, n]]) => [k, `${icon} ${T(n)}`]), v.category), day = h("input", { type: "date", required: true, value: v.day });
  const payer = pick(names, v.payer_id), to = pick(names, v.to_id || (other || s.people[0]).id), split = pick(SPLITS.map(([k, n]) => [k, T(n)]), v.split || "equal");
  const rows = s.people.map(p => { const w = v.shares[p.id];
    const on = h("input", { type: "checkbox", checked: !!w }), part = h("input", { type: "number", min: 0, step: "any", value: split.value === "equal" ? "" : w ?? "", "aria-label": T("Share for {x}", { x: p.name }) }), gets = h("span", { class: "soft" });
    return { p, on, part, gets, el: h("li", {}, h("label", { class: "check" }, on, p.name), part, gets) }; });
  const label = (name, el, wide) => h("label", { class: wide ? "wide" : "" }, h("span", {}, T(F.expense.find(f => f[0] === name)[1])), el);
  const box = { rate: h("label", {}, h("span"), rate), category: label("category", category), to: label("to_id", to), payer: label("payer_id", payer),
    split: h("fieldset", { class: "wide" }, h("legend", {}, T("Split")), split, h("ul", { class: "splits" }, rows.map(r => r.el))) };
  const kinds = h("div"), sum = h("p", { class: "small soft" }), problem = h("p", { class: "problem", role: "alert" });
  const code = () => currency.value.trim().toUpperCase();
  const weights = () => Object.fromEntries(rows.map(r => [r.p.id, split.value === "equal" ? Number(r.on.checked) : Number(r.part.value) || 0]));
  const show = () => {
    const kind = v.kind, c = code(), n = Number(amount.value) || 0, w = weights(), all = Object.values(w).reduce((a, b) => a + b, 0);
    kinds.replaceChildren(seg(T("Type"), KINDS.map(([k, x]) => [k, T(x)]), kind, k => { v.kind = k; show(); }));
    box.rate.hidden = c.length !== 3 || c === cur; box.rate.firstChild.textContent = T("1 {a} in {b}", { a: c, b: cur });
    box.to.hidden = kind !== "transfer"; box.split.hidden = box.category.hidden = kind === "transfer";
    box.payer.firstChild.textContent = kind === "income" ? T("Received by") : T("Paid by");
    for (const r of rows) {
      r.on.hidden = split.value !== "equal"; r.part.hidden = split.value === "equal";
      r.gets.hidden = split.value === "amounts";
      r.gets.textContent = all && w[r.p.id] ? cash(Number((n * w[r.p.id] / all).toFixed(cents(c))), c) : "";
    }
    const left = Math.round((n - all) * 100) / 100;
    sum.textContent = kind !== "transfer" && split.value === "amounts" && left ? (left > 0 ? T("{x} still to divide", { x: cash(left, c) }) : T("{x} too much", { x: cash(-left, c) })) : "";
  };
  split.addEventListener("change", () => { const n = Number(amount.value) || 0, on = rows.filter(r => r.on.checked).length || 1;
    for (const r of rows) r.part.value = split.value === "shares" ? Number(r.on.checked) : r.on.checked ? Math.floor(n / on * 100) / 100 : 0; show(); });
  currency.addEventListener("change", () => { rate.value = s.rates[code()] ?? ""; show(); });
  let photo = e.receipt_id ?? null, saved = false, turn = 0;
  const typed = new Set(e.title ? [title] : []), said = h("p", { class: "small", role: "status" }), shown = h("div", { class: "row" });
  const unsaved = id => { if (id && id !== e.receipt_id) api("DELETE", `/api/receipts/${id}`).catch(() => {}); };
  const file = h("input", { type: "file", accept: "image/*", class: "vh", onchange: () => file.files[0] && attach(file.files[0]) });
  const frame = () => shown.replaceChildren(...[
    photo && h("a", { href: `/api/receipts/${photo}`, target: "_blank", rel: "noopener" }, h("img", { class: "thumb", src: `/api/receipts/${photo}`, alt: T("Receipt photo") })),
    h("label", { class: "button" }, photo ? T("Change photo") : T("Add receipt photo"), file),
    photo && act(T("Remove photo"), () => { unsaved(photo); photo = null; turn++; said.textContent = ""; frame(); }, { class: "quiet" })].filter(Boolean));
  async function attach(f) {
    const mine = ++turn; go.disabled = true; said.textContent = T("Adding the photo…");
    try {
      const body = new FormData(); body.append("file", await shrink(f), "receipt.jpg");
      const { id } = await api("POST", `/api/trips/${s.trip.id}/receipts`, body);
      if (mine !== turn || !d.open) return unsaved(id);
      unsaved(photo); photo = id; frame(); go.disabled = false;
      if (e.id) { said.textContent = T("Photo added. Save to keep it."); return; }  // never overwrite a saved expense
      if (!me.ai) { said.textContent = T("Photo added. Set ANTHROPIC_API_KEY and Claude can fill in the details for you."); return; }
      said.textContent = T("Claude is reading the receipt…");
      const r = await api("POST", `/api/receipts/${id}/read`);
      if (mine !== turn || !d.open) return;
      const fill = (el, value) => { if (value !== null && !typed.has(el)) { el.value = value; return true; } };
      fill(title, r.title); fill(amount, r.amount); fill(day, r.day); fill(category, r.category);
      if (r.currency !== code() && fill(currency, r.currency)) rate.value = s.rates[code()] ?? "";
      if (split.value === "amounts") { split.value = "equal"; }
      show(); said.textContent = sentences([T("Filled in from the photo. Check it before you save."), ...r.notes]);
      if (!box.rate.hidden && !rate.value) rate.focus();
    } catch (x) { if (mine === turn) said.textContent = x.message; } finally { if (mine === turn) { go.disabled = false; file.value = ""; } }
  }
  const go = h("button", { class: "main" }, T("Save")), heading = e.id ? T("Edit expense") : T("Add expense"), d = h("dialog", { "aria-label": heading });
  d.append(h("form", { oninput: ev => { typed.add(ev.target); show(); }, onsubmit: async ev => {
    ev.preventDefault(); go.disabled = true;
    const body = { kind: v.kind, title: title.value, category: category.value, day: day.value, amount: Number(amount.value), currency: currency.value, rate: box.rate.hidden ? null : Number(rate.value) || null,
      payer_id: Number(payer.value), to_id: v.kind === "transfer" ? Number(to.value) : null, split: split.value, shares: v.kind === "transfer" ? {} : weights(), item_id: v.item_id ?? null, receipt_id: photo };
    try { await (e.id ? api("PUT", `/api/expenses/${e.id}`, body) : api("POST", `/api/trips/${s.trip.id}/expenses`, body)); saved = true; d.close(); done(); }
    catch (x) { problem.textContent = x.message; } finally { go.disabled = false; }
  } }, h("h2", {}, heading), shown, said, kinds, h("div", { class: "fields" }, label("title", title, true), label("amount", amount), label("currency", currency), box.rate, box.category, box.payer, box.to, label("day", day), box.split), sum, problem,
    h("div", { class: "row" }, go, h("button", { type: "button", onclick: () => d.close() }, T("Cancel")),
      e.id && act(T("Delete"), () => { d.close(); confirmBox(T("Delete “{x}”?", { x: e.title }), T("Delete"), async () => { await api("DELETE", `/api/expenses/${e.id}`); done(); }); }, { class: "quiet bad" }))));
  d.addEventListener("close", () => { if (!saved) unsaved(photo); d.remove(); });
  document.body.append(d); frame(); show(); d.showModal();
  if (scan) file.click();
}

function breakdown(s) {
  const box = h("section", { class: "sheet stack" });
  const show = () => {
    const rows = s[look.by].filter(r => r.total || r.mine), total = look.who === "mine" ? s.mine : s.total, top = Math.max(...rows.map(r => r[look.who]), 0);
    box.replaceChildren(h("h2", {}, T("Where the money went")), h("div", { class: "row" },
      seg(T("Group by"), [["categories", T("Category")], ["days", T("Day")]], look.by, k => { look.by = k; show(); }),
      s.people.length > 1 ? seg(T("Whose spending"), [["total", T("Everyone")], ["mine", T("Just me")]], look.who, k => { look.who = k; show(); }) : ""),
    h("ul", { class: "bars" }, rows.map(r => {
      const n = r[look.who], fill = h("i"); fill.style.width = `${top > 0 ? Math.max(n, 0) / top * 100 : 0}%`;
      return h("li", {}, h("span", {}, look.by === "days" ? nice(r.key, { weekday: "short", day: "numeric", month: "short" }) : `${CATS[r.key][0]} ${T(CATS[r.key][1])}`),
        h("span", {}, cash(n, s.trip.currency), total > 0 && n > 0 && h("span", { class: "soft small" }, ` ${Math.round(n / total * 100)}%`)), h("div", { class: "track", "aria-hidden": "true" }, fill)); })));
  };
  show();
  return box;
}

async function spendingPage(id) {
  const s = await api("GET", `/api/trips/${id}/spending`), t = s.trip, cur = t.currency, me_ = s.people.find(p => p.is_me);
  const name = pid => s.people.find(p => p.id === pid).name, fresh = { kind: "expense", category: "food", day: t.end_date && t.end_date < todayIso() ? t.end_date : todayIso(), payer_id: me_.id };
  const add = (e, scan) => expenseForm(s, { ...fresh, ...e }, render, scan);
  const person = p => form(p ? T("Rename") : T("Add a traveller"), F.person, p || {}, T("Save"), async v => {
    await (p ? api("PUT", `/api/people/${p.id}`, v) : api("POST", `/api/trips/${id}/people`, v)); render(); },
    p && !p.is_me && (d => act(T("Remove"), async () => { await api("DELETE", `/api/people/${p.id}`); d.close(); render(); }, { class: "quiet bad" })));
  const says = { expense: "Paid by {x}", income: "Received by {x}", transfer: "{x} paid {y}" };
  const line = e => h("li", {}, h("button", { type: "button", class: "expense", onclick: () => add(e) },
    h("span", { class: "icon", "aria-hidden": "true" }, e.kind === "transfer" ? "🔁" : e.kind === "income" ? "💰" : CATS[e.category][0]),
    h("span", {}, h("strong", {}, e.title, e.receipt_id && h("span", { role: "img", "aria-label": T("Has a photo"), title: T("Has a photo") }, " 📷")), h("span", { class: "soft small" }, commas([T(says[e.kind], { x: name(e.payer_id), y: e.to_id && name(e.to_id) }),
      e.kind !== "transfer" && s.people.length > 1 && T("my share {x}", { x: cash((e.kind === "income" ? -1 : 1) * (e.parts[me_.id] || 0), cur) })]))),
    h("span", { class: "sum" }, h("strong", {}, cash(e.kind === "income" ? -e.value : e.value, cur)), e.currency !== cur && h("span", { class: "soft small" }, cash(e.amount, e.currency)))));
  const listing = h("div", { class: "stack" }), search = h("input", { type: "search", "aria-label": T("Search expenses"), placeholder: T("Search expenses"), oninput: () => fill() });
  const fill = () => {
    const q = search.value.trim().toLowerCase(), days = new Map();
    for (const e of s.expenses) if (`${e.title} ${name(e.payer_id)} ${T(CATS[e.category][1])}`.toLowerCase().includes(q)) days.set(e.day, [...(days.get(e.day) || []), e]);
    listing.replaceChildren(...[...days].map(([d, es]) => h("section", {}, h("h3", {}, nice(d)), h("ul", { class: "expenses" }, es.map(line)))));
    if (!days.size) listing.append(h("p", {}, s.expenses.length ? T("Nothing found.") : T("No expenses yet. Add what you've paid, and the app works out each person's share.")));
  };
  fill();
  return [h("div", { class: "head" }, h("div", {}, h("h1", {}, t.title), h("p", { class: "soft" }, commas([t.destination, span(t)])), tripTabs(id, "spending")),
    h("div", { class: "row" }, act(T("Scan a receipt"), () => add({}, true)), act(T("Add expense"), () => add({}), { class: "main" }))),
  h("dl", { class: "sheet totals" }, [[T("My share"), s.mine], [T("Total spent"), s.total],
    t.budget && [t.budget >= s.total ? T("Budget left") : T("Over budget by"), Math.abs(t.budget - s.total)]].filter(Boolean).map(([k, n]) => h("div", {}, h("dt", { class: "soft" }, k), h("dd", { class: "price" }, cash(n, cur))))),
  h("div", { class: "two" }, h("div", { class: "sheet stack" }, s.expenses.length > 5 && search, listing),
    h("div", { class: "stack" },
      h("section", { class: "sheet stack" }, h("h2", {}, T("Who owes whom")),
        s.people.length > 1 && (s.settle.length ? h("ul", { class: "stack" }, s.settle.map(x => h("li", { class: "todo" }, h("span", {}, T("{a} pays {b}", { a: name(x.from_id), b: name(x.to_id) }), " ", h("strong", { class: "nowrap" }, cash(x.amount, cur))),
          act(T("Mark as paid"), async () => { await api("POST", `/api/trips/${id}/expenses`, { kind: "transfer", title: T("Settled up"), day: todayIso(), amount: x.amount, payer_id: x.from_id, to_id: x.to_id }); render(); }, { class: "quiet" }))))
          : h("p", {}, T("All square. Nobody owes anything."))),
        s.people.length > 1 ? h("div", { class: "scroll" }, h("table", { class: "figures" }, h("thead", {}, h("tr", {}, [T("Traveller"), T("Paid"), T("Share"), T("Balance")].map(x => h("th", {}, x)))),
          h("tbody", {}, s.people.map(p => h("tr", {}, h("td", {}, h("button", { type: "button", class: "quiet", "aria-label": T("Edit {x}", { x: p.name }), onclick: () => person(p) }, p.name)), [p.paid, p.share, p.balance].map(n => h("td", {}, cash(n, "")))))))
          , h("p", { class: "small soft" }, T("In {x}. A minus balance means that person owes money.", { x: cur })))
          : h("p", { class: "soft" }, T("Travelling with others? Add them to split costs.")),
        h("div", {}, act(T("Add a traveller"), () => person()))),
      s.expenses.some(e => e.kind !== "transfer") && breakdown(s),
      s.unrecorded.length > 0 && h("section", { class: "sheet stack" }, h("h2", {}, T("Booked, not recorded yet")), h("ul", {}, s.unrecorded.map(i => h("li", { class: "todo" },
        h("span", {}, i.title, " ", h("span", { class: "soft" }, cash(i.cost, i.currency || cur))),
        act(T("Record"), () => add({ title: i.title, amount: i.cost, currency: i.currency || cur, category: CATS[i.kind] ? i.kind : "other", item_id: i.id, ...(i.day && { day: i.day }) }), { class: "quiet", "aria-label": T("Record {x}", { x: i.title }) })))))))];
}

function importPage(tripId) {
  const out = h("div", { class: "stack" });
  const into = tripId ? Number(tripId) : null;
  const review = ({ draft, questions }) => {
    const rows = draft.items.map(i => { const box = h("input", { type: "checkbox", checked: true, "aria-label": T("Keep {x}", { x: i.title }) });
      return [box, i, h("tr", {}, h("td", {}, box), h("td", {}, nice(i.day, { day: "numeric", month: "short" }) || T("No date")), h("td", {}, i.start_time || ""),
        h("td", {}, h("strong", {}, i.title), i.location && h("div", { class: "soft small" }, i.location)), h("td", {}, i.cost ? money(i.cost, i.currency || draft.trip.currency || me.currency) : ""))]; });
    const fares = draft.watches.map(w => { const box = h("input", { type: "checkbox", checked: true });
      return [box, w, h("label", { class: "check" }, box, commas([route(w), nice(w.depart_date), w.return_date ? T("back {x}", { x: nice(w.return_date) }) : T("one way")]))]; });
    const name = h("input", { value: draft.trip.title });
    out.replaceChildren(h("section", { class: "sheet stack" }, h("h2", {}, T("Check it before saving")),
      !into && h("label", {}, T("Trip name"), name), h("p", { class: "soft" }, span(draft.trip)),
      questions.length > 0 && h("ul", { class: "stack" }, questions.map(q => h("li", { class: "note warning" }, q))),
      rows.length ? h("div", { class: "scroll" }, h("table", {}, h("tbody", {}, rows.map(r => r[2])))) : h("p", {}, T("No plan items were found in this document.")),
      fares.length > 0 && [h("h3", {}, T("Flights still to buy: watch these fares?")), fares.map(f => f[2])],
      h("div", { class: "row" }, act(T("Save to my trips"), async () => {
        const r = await api("POST", "/api/import/save", { trip_id: into, draft: { ...draft, trip: { ...draft.trip, title: name.value || draft.trip.title },
          items: rows.filter(x => x[0].checked).map(x => x[1]), watches: fares.filter(x => x[0].checked).map(x => x[1]) } });
        toast(sentences([T("Saved {n} items.", { n: r.added }), r.skipped && T("{n} were already there.", { n: r.skipped })])); location.hash = `#/trips/${r.trip_id}`; }, { class: "main" }),
      act(T("Discard"), () => out.replaceChildren()))));
    out.scrollIntoView({ block: "start" });
  };
  const read = fn => async () => { out.replaceChildren(h("p", { class: "sheet" }, T("Reading the plan. A long PDF can take a minute or two.")));
    try { review(await fn()); } catch (e) { out.replaceChildren(h("p", { class: "sheet problem", role: "alert" }, e.message)); } };
  const pick = (kind, title, hint, search) => {
    const list = h("ul", { class: "deals" }), q = h("input", { "aria-label": T("Search Drive by file name"), placeholder: T("Search by file name") });
    const load = act(search ? T("Find files") : T("Find booking emails"), async () => {
      const found = await api("GET", `/api/import/${kind}` + (search ? `?q=${encodeURIComponent(q.value)}` : ""));
      list.replaceChildren(...found.map(f => h("li", {}, h("div", {}, h("strong", {}, f.name), h("p", { class: "small soft" }, f.note)),
        act(T("Read"), read(() => api("POST", `/api/import/${kind}`, { id: f.id }))))));
      if (!found.length) list.replaceChildren(h("li", {}, T("Nothing found."))); }, { busy: T("Looking…") });
    return h("section", { class: "sheet stack" }, h("h2", {}, title), me.features[kind]
      ? [h("div", { class: "row" }, search && q, load), list]
      : [h("p", { class: "soft" }, hint), me.demo ? h("p", { class: "small soft" }, T("Needs a Google sign-in.")) : h("div", {}, h("a", { class: "button", href: `/auth/connect/${kind}` }, T("Connect")))]);
  };
  const picked = h("span", { class: "soft" }, T("No file chosen"));
  const file = h("input", { class: "vh", onchange: () => picked.textContent = file.files[0]?.name || T("No file chosen"), type: "file", accept: ".pdf,.docx,.xlsx,.txt,.md,.csv,.ics,.html,.eml,image/*", "aria-label": T("Plan document") });
  const text = h("textarea", { rows: 6, "aria-label": T("Plan text"), placeholder: T("Paste an itinerary, a quote or a booking email") });
  return [h("div", { class: "head" }, h("div", {}, h("h1", {}, into ? T("Import into this trip") : T("Import a plan")),
    h("p", { class: "soft" }, T("Claude reads the document and shows you the result. Nothing is saved until you say so.")))),
  !me.ai && h("p", { class: "sheet note warning" }, T("Add ANTHROPIC_API_KEY to the app's settings (Environment on Render) to read documents.")),
  h("div", { class: "stack" }, out, h("section", { class: "sheet stack" }, h("h2", {}, T("A file or screenshot")), h("div", { class: "row" }, h("label", { class: "button" }, T("Choose file"), file), picked),
    h("p", { class: "small soft" }, T("PDF up to 80 MB. Word, Excel, text or an image up to 20 MB.")),
    h("div", {}, act(T("Read file"), () => { if (!file.files[0]) throw new Error(T("Choose a file first.")); const f = new FormData(); f.append("file", file.files[0]);
      return read(() => api("POST", "/api/import/file", f))(); }, { class: "main" }))),
    h("section", { class: "sheet stack" }, h("h2", {}, T("Pasted text")), text, h("div", {}, act(T("Read text"), read(() => api("POST", "/api/import/text", { text: text.value }))))),
    pick("drive", T("Google Drive"), T("Lets the app read your Drive files, so you can pick a plan from it."), true),
    pick("gmail", T("Booking emails in Gmail"), T("Lets the app read your Gmail, to list likely booking emails for you to pick from."), false))];
}

// ---------- fares ----------

function watchForm(values = {}) {
  form(T("Watch a fare"), F.watch, { origin: me.home, adults: 1, currency: me.currency, ...values }, T("Start watching"), async v => {
    await api("POST", "/api/watches", { ...v, trip_id: values.trip_id ?? null });
    toast(v.by_email && me.features.email_alerts ? T("Watching. Reminders will come to the app and your Gmail.") : T("Watching. Reminders will show in the app."));
    if (location.hash === "#/fares") render(); else location.hash = "#/fares"; });
}

const NS = "http://www.w3.org/2000/svg";
function sv(tag, attrs, text) { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (text) e.textContent = text; return e; }

function draw(box, w, pts, lo, hi, target, W) {
  const H = 190, L = 52, R = 10, TOP = 14, B = 26;
  const all = pts.map(p => p[1]).concat(lo ? [lo, hi] : [], target ? [target] : []);
  let y0 = Math.min(...all), y1 = Math.max(...all);
  const pad = (y1 - y0) * .1 || y1 * .05; y0 -= pad; y1 += pad;
  const x0 = pts[0][0], x1 = pts.at(-1)[0];
  const X = t => L + (t - x0) / (x1 - x0 || 1) * (W - L - R), Y = p => TOP + (y1 - p) / (y1 - y0) * (H - TOP - B);
  const svg = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img",
    "aria-label": T("Fare history: now {a}, lowest {b}, highest {c}", { a: money(w.stats.current, w.currency), b: money(w.stats.low, w.currency), c: money(w.stats.high, w.currency) }) });
  if (lo) svg.append(sv("rect", { x: L, y: Y(hi), width: W - L - R, height: Math.max(Y(lo) - Y(hi), 1), fill: "var(--band)" }));
  const { low, high } = w.stats;
  for (const v of Y(low) - Y(high) > 14 ? [low, high] : [high]) svg.append(sv("text", { x: 0, y: Y(v) + 4 }, Math.round(v).toLocaleString("en")));
  if (target) svg.append(sv("line", { x1: L, x2: W - R, y1: Y(target), y2: Y(target), stroke: "var(--ink)", "stroke-width": 1, "stroke-dasharray": "5 4" }));
  svg.append(sv("polyline", { points: pts.map(p => `${X(p[0])},${Y(p[1])}`).join(" "), fill: "none", stroke: "var(--line)", "stroke-width": 2, "stroke-linejoin": "round" }));
  const mark = { r: 5, fill: "var(--line)", stroke: "var(--sheet)", "stroke-width": 2 };
  svg.append(sv("circle", { ...mark, cx: X(x1), cy: Y(pts.at(-1)[1]) }));
  const short = { day: "numeric", month: "short" };
  svg.append(sv("text", { x: L, y: H - 6 }, nice(w.points[0][0], short)), sv("text", { x: W - R, y: H - 6, "text-anchor": "end" }, nice(w.points.at(-1)[0], short)));
  const hover = sv("g", { visibility: "hidden" }), cross = sv("line", { y1: TOP, y2: H - B, stroke: "var(--soft)" }), dot = sv("circle", mark);
  hover.append(cross, dot); svg.append(hover);
  const tip = h("div", { class: "tip", hidden: true });
  svg.addEventListener("pointermove", e => {
    const r = box.getBoundingClientRect(), at = e.clientX - r.left;
    const p = pts.reduce((a, b) => Math.abs(X(b[0]) - at) < Math.abs(X(a[0]) - at) ? b : a), x = X(p[0]);
    cross.setAttribute("x1", x); cross.setAttribute("x2", x); dot.setAttribute("cx", x); dot.setAttribute("cy", Y(p[1]));
    hover.setAttribute("visibility", "visible");
    tip.hidden = false; tip.textContent = `${nice(new Date(p[0]).toISOString())}: ${money(p[1], w.currency)}`;
    tip.style.left = Math.max(0, Math.min(x + 12, r.width - tip.offsetWidth)) + "px";
  });
  svg.addEventListener("pointerleave", () => { tip.hidden = true; hover.setAttribute("visibility", "hidden"); });
  box.replaceChildren(svg, tip);
}

function chart(w) {
  const pts = w.points.map(([t, p]) => [Date.parse(t), p]);
  if (pts.length < 2) return null;
  const lo = w.latest.typical_low, hi = w.latest.typical_high;
  const seen = pts.map(p => p[1]).concat(lo ? [lo, hi] : []);
  // A target far from the real fares would flatten the line, so it's only drawn when it fits.
  const range = Math.max(...seen) - Math.min(...seen) || seen[0] * .1;
  const target = w.target_price > Math.min(...seen) - range && w.target_price < Math.max(...seen) + range ? w.target_price : null;
  const box = h("div", { class: "chart" });
  let drawn = 0;
  new ResizeObserver(([e]) => {
    const width = Math.round(e.contentRect.width);
    if (width && width !== drawn) { drawn = width; draw(box, w, pts, lo, hi, target, width); }
  }).observe(box);
  return h("div", {}, box, h("p", { class: "small soft" }, sentences([lo && T("Shaded: usual range, {a} to {b}.", { a: money(lo, w.currency), b: money(hi, w.currency) }),
    target && T("Dashed: your target, {a}.", { a: money(target, w.currency) })])),
    h("details", { class: "small" }, h("summary", {}, T("Show the figures")), h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", {}, T("Checked")), h("th", {}, T("Lowest fare")))),
      h("tbody", {}, w.points.toReversed().map(([t, p]) => h("tr", {}, h("td", {}, when(t)), h("td", {}, money(p, w.currency)))))))));
}

const SAY = { book: "Looks good to book", wait: "Worth waiting", either: "No rush either way" };
const safe = u => /^https:\/\//.test(u || "") ? u : null;

function fareCard(w) {
  const s = w.stats, l = w.latest, url = `/api/watches/${w.id}`, advice = h("div");
  const change = (title, name, label, value) => form(title, [[name, label, "number"]], { [name]: value }, T("Save"), async v => { await api("PATCH", url, v); render(); });
  return h("li", { class: "sheet stack" }, h("div", { class: "fare-top" },
    h("div", {}, h("h2", {}, route(w)), h("p", { class: "soft" },
      commas([w.return_date ? T("{a} to {b}", { a: nice(w.depart_date), b: nice(w.return_date) }) : nice(w.depart_date), !w.return_date && T("one way"),
        T(w.adults === 1 ? T("1 adult") : "{n} adults", { n: w.adults }), T(cap(w.cabin)).toLowerCase(), w.max_stops === 0 && T("direct")]))),
    s && h("div", {}, h("p", { class: "price" }, money(s.current, w.currency)), h("p", { class: "soft small" },
      commas([s.simulated && T("Simulated"), l.airline, l.stops === null ? null : l.stops ? T(l.stops === 1 ? T("1 stop") : "{n} stops", { n: l.stops }) : T("direct"), w.adults > 1 && T("total for {n}", { n: w.adults })])))),
    w.last_error && h("p", { class: "note warning" }, w.last_error),
    s && w.active ? h("p", { class: "row" }, h("span", { class: "say" + (s.verdict === "book" ? "" : " quiet") }, w.paid_price ? T("Booked") : T(SAY[s.verdict])), sentences(s.reasons)) : null,
    chart(w),
    h("div", { class: "row" }, act(T("Check now"), async () => { await api("POST", `${url}/check`); render(); }, { busy: T("Checking…") }),
      me.ai && s && act(T("Ask Claude: book or wait?"), async () => { const a = await api("POST", `${url}/advice`);
        advice.replaceChildren(h("div", { class: "stack" }, h("h3", {}, `Claude: ${T(SAY[a.verdict]).toLowerCase()}`), h("p", {}, a.summary),
          h("ul", { class: "stack" }, a.reasons.map(r => h("li", { class: "note" }, r))), h("p", { class: "soft small" }, T("What would change this: {x}", { x: a.change_my_mind })))); }, { busy: T("Thinking…") }),
      act(w.target_price ? T("Target {x}", { x: money(w.target_price, w.currency) }) : T("Set a target"), () => change(T("Alert me at or below"), "target_price", T("Total in {x}", { x: w.currency }), w.target_price)),
      act(w.paid_price ? T("Paid {x}", { x: money(w.paid_price, w.currency) }) : T("I've booked"), () => change(T("What did you pay?"), "paid_price", T("Total in {x}", { x: w.currency }), w.paid_price)),
      act(T("Reminders: {x}", { x: w.by_email && me.features.email_alerts ? T("app and Gmail") : T("app only") }), () => form(T("Reminders"), F.watch.filter(f => f[0] === "by_email"), w, T("Save"), async v => { await api("PATCH", url, v); render(); })),
      act(w.active ? T("Pause") : T("Resume"), async () => { await api("PATCH", url, { active: !w.active }); render(); }, { class: "quiet" }),
      act(T("Delete"), () => confirmBox(T("Stop watching {x} and delete its history?", { x: route(w) }), T("Delete watch"), async () => { await api("DELETE", url); render(); }), { class: "quiet bad" })),
    advice,
    h("div", {}, h("div", { class: "head" }, h("h3", {}, T("Offers on Hong Kong sites")),
      me.ai && act(T("Scan now"), async () => { await api("POST", `${url}/scan`); render(); }, { busy: T("Scanning, about a minute…") })),
      w.deals.length ? h("ul", { class: "deals" }, w.deals.map(d => h("li", {}, h("div", {}, h("a", { href: safe(d.url), target: "_blank", rel: "noopener noreferrer" }, d.title),
        h("p", { class: "small soft" }, commas([d.site, { return: T("return"), one_way: T("one way"), unclear: null }[d.trip_type], d.travel_period && T("travel {x}", { x: d.travel_period }), d.book_by && T("book by {x}", { x: nice(d.book_by) }),
          { yes: T("covers your dates"), no: T("not for your dates"), unclear: T("check your dates") }[d.dates_match]]))),
        h("strong", {}, d.price ? T("{x} each", { x: money(d.price, d.currency || "") }) : T("See site")))))
        : h("p", { class: "soft" }, w.scan_note || (me.ai ? T("Not scanned yet.") : T("Add ANTHROPIC_API_KEY to scan airline, agency and deal sites."))),
      w.last_scan && h("p", { class: "small soft" }, T("Scanned {x}. Offers can end or change, so confirm on the site.", { x: when(w.last_scan) })),
      h("p", { class: "row small" }, h("span", { class: "soft" }, T("Search yourself:")), w.links.map(x => h("a", { href: x.url, target: "_blank", rel: "noopener noreferrer" }, x.name)))),
    h("p", { class: "small soft" }, sentences([T("Fare checked {x}.", { x: when(w.last_checked) }), !w.active && T("Paused.")]), safe(l && l.url) && [" ", h("a", { href: l.url, target: "_blank", rel: "noopener noreferrer" }, T("See it on Google Flights"))]));
}

async function faresPage() {
  const list = await api("GET", "/api/watches");
  return [h("div", { class: "head" }, h("div", {}, h("h1", {}, T("Fares")), h("p", { class: "soft" },
    me.fares === "simulated" ? T("These fares are made up, so you can try the app.") :
    T("Live fares every {a} hours from Google Flights' Hong Kong edition. Hong Kong sites every {b} hours.", { a: me.check_hours, b: me.scan_hours }))),
    act(T("Watch a fare"), () => watchForm(), { class: "main" })),
  !me.fares && h("p", { class: "sheet note warning" }, T("No live fares yet. Add SERPAPI_KEY to the app's settings (Environment on Render) and restart the app.")),
  !me.demo && !me.features.email_alerts && list.some(w => w.active && w.by_email) && h("p", { class: "sheet note above" }, T("Reminders only show in the app for now."), " ", h("a", { href: "/auth/connect/email_alerts" }, T("Turn on Gmail reminders"))),
  list.length ? h("ul", { class: "stack" }, list.map(fareCard)) : h("div", { class: "sheet stack" }, h("h2", {}, T("No fares being watched")),
    h("p", {}, T("Add a route and dates. You'll get an alert when the fare hits your target, drops to a new low or starts to climb.")))];
}

// ---------- assistant, alerts, settings ----------

async function assistantPage() {
  const talk = h("ul", { class: "talk", "aria-live": "polite" }), box = h("textarea", { name: "text", rows: 2, required: true, "aria-label": T("Message"), placeholder: T("Ask about a trip or a fare") });
  const send = h("button", { class: "main" }, T("Send")), here = location.hash;
  let count = -1;
  const show = c => { send.disabled = c.busy;
    const n = c.messages.length + (c.busy ? .5 : 0); if (n === count) return; count = n;
    talk.replaceChildren(...c.messages.map(m => h("li", { class: m.role }, m.text)), ...(c.busy ? [h("li", { class: "notice" }, T("Working on it…"))] : []));
    if (c.messages.length) window.scrollTo(0, document.body.scrollHeight); };
  const poll = async () => { while (location.hash === here && talk.isConnected) { await new Promise(r => setTimeout(r, 1500));
    try { const c = await api("GET", "/api/chat"); show(c); if (!c.busy) return; } catch { return; } } };
  const first = await api("GET", "/api/chat");
  setTimeout(() => { show(first); if (first.busy) poll(); });
  return [h("div", { class: "head" }, h("h1", {}, T("Assistant")), first.messages.length > 0 && act(T("Delete chat"), () =>
    confirmBox(T("Delete this chat here and at Anthropic?"), T("Delete chat"), async () => { await api("DELETE", "/api/chat"); render(); }), { class: "quiet bad" })),
  !first.enabled && h("p", { class: "sheet note warning" }, T("Add ANTHROPIC_API_KEY to the app's settings (Environment on Render) to use the assistant.")),
  !first.messages.length && h("div", { class: "sheet stack" }, h("p", {}, T("It can read and change your trips and fare watches. It can't book, pay, delete or email. For example:")),
    h("ul", { class: "stack" }, [T("Which nights in my next trip have no hotel?"), T("I paid HK$320 for lunch today, split it with everyone"), T("Watch Hong Kong to Osaka for Easter, direct only, alert me under HK$2,500"), T("Is now a good time to buy my Tokyo flight?")].map(x =>
      h("li", {}, act(x, () => { box.value = x; box.focus(); }))))),
  talk, h("form", { class: "compose", onsubmit: async e => { e.preventDefault(); send.disabled = true;
    try { show(await api("POST", "/api/chat", { text: box.value })); box.value = ""; poll(); } catch (x) { toast(x.message); send.disabled = false; } } }, box, send)];
}

const linked = text => text.split(/(https:\/\/\S+)/).map((x, i) => i % 2 ? h("a", { href: x, target: "_blank", rel: "noopener noreferrer" }, x) : x);

async function alertsPage() {
  const list = await api("GET", "/api/alerts");
  if (list.some(a => !a.read)) api("POST", "/api/alerts/read").then(() => { me.unread = 0; badge(); });
  return [h("div", { class: "head" }, h("h1", {}, T("Alerts"))), list.length ? h("ul", { class: "sheet alerts" }, list.map(a =>
    h("li", { class: a.read ? "" : "new" }, h("h2", {}, a.title), h("p", {}, linked(a.body)),
      (a.watch_id || a.trip_id) && h("p", {}, h("a", { href: a.watch_id ? "#/fares" : `#/trips/${a.trip_id}` }, a.watch_id ? T("Open the fare") : T("Open the trip"))),
      h("p", { class: "small soft" }, commas([when(a.created_at), a.emailed === 1 && T("emailed"), a.emailed === -1 && T("email not sent yet, trying again")])))))
    : h("p", { class: "sheet" }, T("No alerts yet. Fare drops, Hong Kong offers and trip reminders show up here."))];
}

function driveState() {
  const d = me.drive;
  return h("div", { class: "row small" }, d.error ? h("p", { class: "problem" }, d.error) : h("p", {}, d.saved ? T("Last saved {x}.", { x: when(d.saved) }) : T("Saves within a minute of a change.")),
    safe(d.url) && h("a", { href: d.url, target: "_blank", rel: "noopener noreferrer" }, T("Open the folder")),
    act(T("Save now"), async () => { await api("POST", "/api/drive/save"); render(); }, { class: "quiet", busy: T("Saving…") }));
}

function settingsPage() {
  const g = [["drive_save", T("Save to Google Drive"), T("Keeps a copy of your trips, spending and receipt photos in your Drive, updated within a minute. The app can only see files it made.")],
    ["email_alerts", T("Gmail reminders"), T("Emails fare and trip reminders from your Gmail to yourself. It can't read your mail.")],
    ["calendar", T("Google Calendar"), T("Adds and updates plan items in your main calendar.")],
    ["drive", T("Import from Google Drive"), T("Reads your files, so you can import a plan. Changes nothing.")],
    ["gmail", T("Gmail booking emails"), T("Reads your mail, so you can import bookings. Changes nothing.")]];
  return [h("div", { class: "head" }, h("div", {}, h("h1", {}, T("Settings")), h("p", { class: "soft" }, me.demo ? T("Demo") : T("Signed in as {x}", { x: me.email }))),
    act(T("Sign out"), async () => { await api("POST", "/auth/logout"); me = null; welcome(); })),
  h("div", { class: "stack" }, h("section", { class: "sheet setting-lang" }, h("div", {}, h("h2", {}, T("Language")), h("p", { class: "soft" }, T("Screens, alerts, emails and Claude's replies all use this language."))), langPicker()),
    h("section", { class: "sheet" }, h("h2", {}, "Google"), g.map(([k, name, what]) => h("div", { class: "setting" },
    h("div", {}, h("h3", {}, name), h("p", { class: "soft" }, what), k === "drive_save" && me.features[k] && driveState(),
      k === "email_alerts" && me.features[k] && h("div", { class: "row small" }, act(T("Send a test"), async () => { await api("POST", "/api/alerts/test"); toast(T("Sent. Check that your phone shows a notification.")); }, { class: "quiet", busy: T("Sending…") }))), me.features[k] ? h("strong", {}, T("On")) : me.demo ? h("span", { class: "soft" }, T("Needs sign-in")) : h("a", { class: "button", href: `/auth/connect/${k}` }, T("Turn on")))),
    Object.values(me.features).some(Boolean) && h("div", { class: "setting" }, h("p", { class: "soft" }, T("Removes all these permissions. Your trips stay, and so do the copies in your Drive.")),
      act(T("Disconnect Google"), async () => { await api("DELETE", "/api/google"); await start(); }, { class: "bad" }))),
  h("section", { class: "sheet stack" }, h("h2", {}, T("This month's use")), h("dl", { class: "money" },
    h("dt", {}, T("Live fare lookups")), h("dd", {}, T("{a} of {b}", { a: me.lookups[0], b: me.lookups[1] })), h("dt", {}, T("Hong Kong site scans")), h("dd", {}, T("{a} of {b}", { a: me.scans[0], b: me.scans[1] })))),
  h("section", { class: "sheet stack" }, h("h2", {}, T("Hong Kong sites it scans")), h("p", {}, me.sites.join(", ")),
    h("p", { class: "small soft" }, T("Change the list with HK_SITES in the app's settings (Environment on Render)."))))];
}

// ---------- routing ----------

let newest;  // the last alert this page knows about
function badge() {
  const u = document.getElementById("unread"), n = me.newest;
  u.hidden = !me.unread; u.textContent = me.unread;
  if (newest !== undefined && n && n.id > newest && me.unread) toast(T("New alert: {x}", { x: n.title }));
  newest = n ? n.id : 0;
}
// An open page looks for new alerts every minute, and straight away when you come back to it.
async function peek() {
  if (!me || document.hidden) return;
  const r = await fetch("/api/alerts/news").catch(() => null), n = r && r.ok && await r.json().catch(() => null);
  if (!n || !me) return;
  const fresh = n.newest && n.newest.id > newest;
  Object.assign(me, n); badge();
  if (fresh && location.hash === "#/alerts") render();
}
setInterval(peek, 60000);
document.addEventListener("visibilitychange", peek);

function bar() {
  document.getElementById("bar").hidden = false;
  document.getElementById("lang").replaceChildren(langPicker());
  document.getElementById("demo").hidden = !me.demo;
  badge();
  const top = "#/" + (location.hash.split("/")[1] || "trips").replace("import", "trips");
  for (const a of document.querySelectorAll("#bar nav a")) a.getAttribute("href") === top ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current");
}
let turn = 0, last = "";
async function render() {
  const mine = ++turn, here = location.hash, [, page, id, part] = here.split("/");
  try {
    me = await api("GET", "/api/me");
    if (!me.lang) await api("PUT", "/api/language", { lang });  // first sign-in: keep what was picked on the way in
    useLang(me.lang || lang); bar();
    const pages = { trips: () => part === "spending" ? spendingPage(id) : id ? tripPage(id) : tripsPage(), import: () => importPage(id), fares: faresPage, assistant: assistantPage, alerts: alertsPage, settings: settingsPage };
    const kids = await (pages[page] || tripsPage)();
    if (mine !== turn) return;
    view.replaceChildren(...kids.flat().filter(Boolean));
    if (here !== last) { window.scrollTo(0, 0); view.focus({ preventScroll: true }); last = here; }
  } catch (e) { if (mine === turn && me) view.replaceChildren(h("p", { class: "sheet problem", role: "alert" }, e.message)); }
}
async function start() {
  const r = await fetch("/api/me").catch(() => null);
  if (!r || !r.ok) return welcome();
  if (location.search) history.replaceState(null, "", location.pathname + location.hash);
  render();
}
window.addEventListener("hashchange", () => {
  for (const d of document.querySelectorAll("dialog[open]")) d.close();  // going back leaves the form too
  if (me) render(); });
useLang(lang);
start();
