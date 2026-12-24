// The fare monitor: watched flights, price charts and Hong Kong offers.
import { commas, sentences, T } from "./language.js";
import { act, api, cap, confirmBox, F, form, h, me, money, nice, render, route, safe, sv, toast, when } from "./core.js";

export function watchForm(values = {}) {
  form(T("Watch a fare"), F.watch, { origin: me.home, adults: 1, currency: me.currency, ...values }, T("Start watching"), async v => {
    await api("POST", "/api/watches", { ...v, trip_id: values.trip_id ?? null });
    toast(v.by_email && me.features.email_alerts ? T("Watching. Reminders will come to the app and your Gmail.") : T("Watching. Reminders will show in the app."));
    if (location.hash === "#/fares") render(); else location.hash = "#/fares"; });
}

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

export async function faresPage() {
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
