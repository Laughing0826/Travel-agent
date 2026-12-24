// What every screen uses: building elements, calling the server, forms and dates.
// All text goes in through textContent, never as HTML: plans, emails and web offers are other people's words.
import { lang, locale, T } from "./language.js";

export const route = w => T("{o} to {d}", { o: w.origin, d: w.destination });
export const cap = x => (x[0].toUpperCase() + x.slice(1)).replace("_", " ");
export const view = document.getElementById("view");
export let me = null;  // who is signed in, and what they've switched on
export const setMe = user => { me = user; };

// app.js fills these in, so any page can redraw without importing it back.
export const shell = {};

export const render = () => shell.render();

export function h(tag, props, ...kids) {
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

export async function api(method, path, body) {
  const opt = { method, headers: { "x-travel-agent": "1" } };
  if (body instanceof FormData) opt.body = body;
  else if (body !== undefined) { opt.body = JSON.stringify(body); opt.headers["content-type"] = "application/json"; }
  let r;
  try { r = await fetch(path, opt); } catch { throw new Error(T("Can't reach the app. Check your internet connection and try again.")); }
  const data = await r.json().catch(() => ({}));
  if (r.status === 401) { me = null; shell.welcome(); throw new Error(T("Sign in first.")); }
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

export function toast(text) {
  const t = document.getElementById("toast");
  t.textContent = text; t.className = "on";
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.className = "", 5000);
}

export const act = (label, fn, props = {}) => {
  const b = h("button", { type: "button", ...props, onclick: async () => {
    const was = b.textContent;
    b.disabled = true; if (props.busy) b.textContent = props.busy;
    try { await fn(); } catch (e) { toast(e.message); } finally { b.disabled = false; b.textContent = was; }
  } }, label);
  b.removeAttribute("busy");
  return b;
};

export const money = (n, cur) => `${cur} ${Math.round(n).toLocaleString("en")}`;
export const cash = (n, cur) => `${n < 0 ? "-" : ""}${cur && cur + " "}${Math.abs(n).toLocaleString("en", { minimumFractionDigits: Number.isInteger(n) ? 0 : 2, maximumFractionDigits: 2 })}`;

export const nice = (d, opt = { day: "numeric", month: "short", year: "numeric" }) =>
  d ? new Date(d.length === 10 ? d + "T12:00" : d).toLocaleDateString(locale(), opt) : "";

export const when = d => d ? new Date(d).toLocaleString(locale(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : T("never");
export const span = t => t.start_date ? (t.end_date && t.end_date !== t.start_date ? T("{a} to {b}", { a: nice(t.start_date), b: nice(t.end_date) }) : nice(t.start_date)) : T("No dates yet");

export const F = {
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

export function form(title, fields, values, saveLabel, save, extra) {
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
    else { const attrs = { ...opt, wide: null }; if (attrs.placeholder) attrs.placeholder = T(attrs.placeholder); input = h("input", { name, type, value: v, ...(type === "number" ? { min: 0, step: "any" } : {}), ...attrs }); }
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

export function confirmBox(question, label, fn) {
  const d = h("dialog", { "aria-label": question }, h("div", { class: "stack" }, h("p", {}, question), h("div", { class: "row" },
    act(label, async () => { await fn(); d.close(); }, { class: "bad" }),
    h("button", { type: "button", onclick: () => d.close() }, T("Keep it")))));
  d.addEventListener("close", () => d.remove());
  document.body.append(d); d.showModal();
}

const NS = "http://www.w3.org/2000/svg";
export function sv(tag, attrs, text) { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (text) e.textContent = text; return e; }
export const safe = u => /^https:\/\//.test(u || "") ? u : null;
export const linked = text => text.split(/(https:\/\/\S+)/).map((x, i) => i % 2 ? h("a", { href: x, target: "_blank", rel: "noopener noreferrer" }, x) : x);
