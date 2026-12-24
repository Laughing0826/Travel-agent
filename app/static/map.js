// The trip map: pins by type, a card for each, a legend, search and tap-to-place. Drawn with Leaflet (BSD-2-Clause).
import { act, api, cap, h, me, nice, render, span, sv, toast } from "./core.js";
import { commas, lang, T } from "./language.js";
import { itemForm, tripTabs } from "./trips.js";

// Icon shapes are Google's Material icons (Apache-2.0).
const PINS = {
  flight: ["#1f1f1f", "M21 16v-2l-8-5V3.5c0-.83-.67-1.5-1.5-1.5S10 2.67 10 3.5V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z"],
  hotel: ["#097138", "M7 13c1.66 0 3-1.34 3-3S8.66 7 7 7s-3 1.34-3 3 1.34 3 3 3zm12-6h-8v7H3V5H1v15h2v-3h18v3h2v-9c0-2.21-1.79-4-4-4z"],
  transport: ["#a84300", "M12 2c-4 0-8 .5-8 4v9.5C4 17.43 5.57 19 7.5 19L6 20.5v.5h2.23l2-2H14l2 2h2v-.5L16.5 19c1.93 0 3.5-1.57 3.5-3.5V6c0-3.5-3.58-4-8-4zM7.5 17c-.83 0-1.5-.67-1.5-1.5S6.67 14 7.5 14s1.5.67 1.5 1.5S8.33 17 7.5 17zm3.5-7H6V6h5v4zm2 0V6h5v4h-5zm3.5 7c-.83 0-1.5-.67-1.5-1.5s.67-1.5 1.5-1.5 1.5.67 1.5 1.5-.67 1.5-1.5 1.5z"],
  activity: ["#673ab7", "M12 8.8a3.2 3.2 0 1 0 0 6.4 3.2 3.2 0 0 0 0-6.4zM9 2 7.17 4H4c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2h-3.17L15 2H9zm3 15c-2.76 0-5-2.24-5-5s2.24-5 5-5 5 2.24 5 5-2.24 5-5 5z"],
  food: ["#c2185b", "M11 9H9V2H7v7H5V2H3v7c0 2.12 1.66 3.84 3.75 3.97V22h2.5v-9.03C11.34 12.84 13 11.12 13 9V2h-2v7zm5-3v8h2.5v8H21V2c-2.76 0-5 2.24-5 4z"],
  meeting: ["#5d4037", "M20 6h-4V4c0-1.11-.89-2-2-2h-4c-1.11 0-2 .89-2 2v2H4c-1.11 0-1.99.89-1.99 2L2 19c0 1.11.89 2 2 2h16c1.11 0 2-.89 2-2V8c0-1.11-.89-2-2-2zm-6 0h-4V4h4v2z"],
  other: ["#0277bd", "M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7zm0 9.5c-1.38 0-2.5-1.12-2.5-2.5s1.12-2.5 2.5-2.5 2.5 1.12 2.5 2.5-1.12 2.5-2.5 2.5z"],
};
const FIRST = ["hotel", "activity", "food", "meeting", "transport", "flight", "other"];  // whose icon a shared pin shows

function pinIcon(kind) {
  const [colour, path] = PINS[kind] || PINS.other, svg = sv("svg", { viewBox: "0 0 32 32", width: 32, height: 32, "aria-hidden": "true" });
  if (path === PINS.other[1]) svg.append(sv("circle", { cx: 16, cy: 12, r: 5, fill: "#fff" }), sv("path", { d: path, fill: colour, stroke: "#fff", "stroke-width": 1, transform: "scale(1.333)" }));
  else svg.append(sv("circle", { cx: 16, cy: 16, r: 14.5, fill: colour, stroke: "#fff", "stroke-width": 2 }), sv("path", { d: path, fill: "#fff", transform: "translate(7 7) scale(.75)" }));
  return svg;
}
const mapsTo = p => `https://www.google.com/maps/dir/?api=1&destination=${p.lat},${p.lon}`;
const away = (href, label, cls = "button") => h("a", { class: cls, href, target: "_blank", rel: "noopener noreferrer" }, label);
const RULES = "https://operations.osmfoundation.org/policies/nominatim/";
const allow = async on => { await api("PUT", "/api/places/search", { on }); me.find_places = on; };
const about = () => [h("p", { class: "soft" }, T("The app can find the places in your plans with OpenStreetMap's free search. It sends place names, without your name or account.")),
  h("p", { class: "soft" }, T("The search runs on donated servers, so it has rules: at most one search a second for the whole app, no bulk searching, and access can be withdrawn. The app keeps to them and saves every answer."), " ", h("a", { href: RULES, target: "_blank", rel: "noopener noreferrer" }, T("Read the rules")))];
let later = false;  // "Not now" lasts until the app is opened again
const COARSE = window.matchMedia("(pointer: coarse)").matches;
const GOOGLE = "https://www.google.com/maps/d/";
let seen = { id: null };  // where each visit left the map: day, hidden types and view

export function mapSettings() {
  const part = h("section", { class: "sheet stack" }), draw = () => part.replaceChildren(h("h2", {}, T("Trip map")), ...about(),
    h("div", { class: "row" }, h("strong", {}, me.find_places ? T("Place search is on") : T("Place search is off")), act(me.find_places ? T("Turn off") : T("Turn on place search"), async () => { await allow(!me.find_places); draw(); })),
    h("p", { class: "small" }, h("a", { href: "https://www.openstreetmap.org/fixthemap", target: "_blank", rel: "noopener noreferrer" }, T("Report a mistake on the map"))));
  draw();
  return part;
}

// The map itself. The trip's own page shows it small, above the plan; the Map tab adds the tools around it.
export async function tripMap(id, small, changed) {
  if (!document.getElementById("leaflet")) document.head.append(h("link", { id: "leaflet", rel: "stylesheet", href: "/static/leaflet/leaflet.css" }));
  const base = `/api/trips/${id}`;
  let [m] = await Promise.all([api("GET", `${base}/map`), import("/static/leaflet/leaflet.js")]);
  const L = window.L;
  if (seen.id !== id) seen = { id, day: "", off: new Set(), at: null };
  let map = null, layer, extra, placing = null, finding = false, touched = !small && !!seen.at;

  const canvas = h("div", { class: "canvas", role: "region", "aria-label": T("Map") });
  const card = h("section", { class: "place", hidden: true, tabindex: "-1", "aria-label": T("Place") });
  const legend = h("div", { class: "legend", hidden: true }), results = h("ul", { class: "found", hidden: true });
  const hint = h("div", { class: "aim", role: "status", hidden: true });
  const status = h("span", { class: "small soft", role: "status" }), missing = h("div", {}), dayLink = h("div", {}), lost = h("span", {});
  const days = h("select", { "aria-label": T("Day"), onchange: () => { seen.day = days.value; shut(); paint(); fit(); } });
  const named = (i, p) => p.code ? T("{x} at {code}", { x: i.title, code: p.code }) : i.title;
  const byId = n => m.items.find(i => i.id === n);

  const shown = i => i && !seen.off.has(i.kind) && (!seen.day || i.day === seen.day
    || i.kind === "hotel" && i.day && i.day <= seen.day && (i.end_day || i.day) >= seen.day);
  const spots = () => {  // things at the same spot share one pin
    const at = new Map();
    for (const p of m.pins) { const i = byId(p.item_id); if (!shown(i)) continue;
      const k = `${p.lat.toFixed(4)},${p.lon.toFixed(4)}`;
      at.has(k) ? at.get(k).here.push([i, p]) : at.set(k, { lat: p.lat, lon: p.lon, here: [[i, p]] }); }
    return [...at.values()];
  };
  const stops = () => m.pins.filter(p => { const i = byId(p.item_id); return i && i.day === seen.day && !["flight", "hotel"].includes(i.kind) && shown(i); });

  function marker(lat, lon, kind, label, onclick, count = 1) {
    const drop = !PINS[kind] || kind === "other";
    const k = L.marker([lat, lon], { icon: L.divIcon({ html: h("div", {}, pinIcon(kind), count > 1 && h("b", {}, String(count))), className: "pin", iconSize: [40, 40], iconAnchor: [20, drop ? 33 : 20] }) });
    k.on("click", e => placing ? drop1(e.latlng) : onclick());
    k.on("add", () => k.getElement()?.setAttribute("aria-label", label));
    return k;
  }
  function paint() {
    search.hidden = !m.searching; ask.hidden = m.searching || later;
    if (!m.searching && !ask.firstChild) ask.append(h("h2", {}, T("Find places by name")), ...about(), h("div", { class: "row" }, act(T("Turn on place search"), async () => { await allow(true); await reload(); }, { class: "main" }), h("button", { type: "button", onclick: () => { later = true; paint(); } }, T("Not now"))),
      h("p", { class: "small soft" }, T("Without it, you can still put pins in by tapping the map. You can turn it on later in Settings.")));
    const kinds = Object.keys(PINS).map(k => [k, new Set(m.pins.map(p => byId(p.item_id)).filter(i => i?.kind === k)).size]).filter(x => x[1]);
    legend.replaceChildren(...kinds.map(([k, n]) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: !seen.off.has(k),
      onchange: e => { e.target.checked ? seen.off.delete(k) : seen.off.add(k); shut(); paint(); } }), pinIcon(k), h("span", {}, T(cap(k))), h("span", { class: "soft" }, String(n)))));
    if (!kinds.length) legend.replaceChildren(h("p", { class: "soft" }, T("No pins yet.")));
    const dates = [...new Set(m.items.map(i => i.day).filter(Boolean))].sort();
    if (seen.day && !dates.includes(seen.day)) seen.day = "";
    days.replaceChildren(h("option", { value: "" }, T("All days")), ...dates.map(d => h("option", { value: d }, nice(d, { weekday: "short", day: "numeric", month: "short" }))));
    days.value = seen.day;

    const unplaced = m.items.filter(i => m.missing.includes(i.id)), wasOpen = missing.querySelector("details")?.open;
    missing.replaceChildren(...(unplaced.length ? [h("details", { class: "sheet", open: !!wasOpen }, h("summary", {}, T("Not on the map ({n})", { n: unplaced.length })),
      h("p", { class: "soft" }, T("These have no place the app could find. Put the pin in yourself, or edit the item and give the place's full name.")),
      h("ul", { class: "deals" }, unplaced.map(i => h("li", {}, h("div", {}, h("strong", {}, i.title), h("p", { class: "small soft" }, commas([nice(i.day, { day: "numeric", month: "short" }), i.location]))),
        h("div", { class: "row" }, act(T("Place on map"), () => aim(i), { "aria-label": T("Place {x} on the map", { x: i.title }) }), act(T("Edit"), () => itemForm(id, i, reload), { class: "quiet", "aria-label": T("Edit {x}", { x: i.title }) }))))))] : []));
    const go = seen.day ? stops() : [], far = go.slice(0, 11), pt = p => `${p.lat},${p.lon}`;
    dayLink.replaceChildren(...(far.length > 1 ? [away(`https://www.google.com/maps/dir/?api=1&origin=${pt(far[0])}&destination=${pt(far.at(-1))}`
      + (far.length > 2 ? `&waypoints=${encodeURIComponent(far.slice(1, -1).map(pt).join("|"))}` : ""), go.length > far.length ? T("Directions for the first {n} stops", { n: far.length }) : T("Directions for the day"))] : []));

    lost.replaceChildren(...(unplaced.length ? [h("a", { href: `#/trips/${id}/map` }, T("Not on the map ({n})", { n: unplaced.length }))] : []));
    if (!map) return;
    layer.clearLayers();
    for (const g of m.legs) if (shown(byId(g.item_id))) L.polyline(g.points, { color: "#1f1f1f", weight: 2, dashArray: "2 7", interactive: false }).addTo(layer);
    if (go.length > 1) L.polyline(go.map(p => [p.lat, p.lon]), { color: "#0078a0", weight: 4, opacity: .75, interactive: false }).addTo(layer);
    const first = s => s.here.map(x => x[0].kind).sort((a, b) => FIRST.indexOf(a) - FIRST.indexOf(b))[0];
    for (const s of spots()) marker(s.lat, s.lon, first(s), commas(s.here.map(([i, p]) => named(i, p))), () => open(s), s.here.length).addTo(layer);
  }
  const ask = h("section", { class: "sheet stack", hidden: true });
  function fit() {
    if (!map) return;
    const all = spots(), ground = all.filter(s => s.here.some(x => x[0].kind !== "flight")), use = ground.length ? ground : all;
    if (use.length) map.fitBounds(use.map(s => [s.lat, s.lon]), { paddingTopLeft: [30, 40], paddingBottomRight: [30, 40], maxZoom: 15 });
    else if (m.centre) map.setView(m.centre, 10);
    else map.setView([25, 118], 3);
  }

  const shut = () => { card.hidden = true; extra?.clearLayers(); };
  const facts = rows => h("dl", { class: "facts" }, rows.filter(r => r[1]).map(r => [h("dt", {}, r[0]), h("dd", {}, r[1])]));
  const coords = p => `${p.lat.toFixed(5)}, ${p.lon.toFixed(5)}`;
  const short = d => nice(d, { weekday: "short", day: "numeric", month: "short", year: "numeric" });
  function show(p, ...kids) {
    card.replaceChildren(h("button", { type: "button", class: "quiet close", "aria-label": T("Close"), onclick: shut }, "✕"), ...kids.flat());
    card.hidden = false; card.scrollTop = 0; card.focus({ preventScroll: true });
    map.panInside([p.lat, p.lon], { paddingTopLeft: [30, 80], paddingBottomRight: [30, innerWidth < 832 ? canvas.getBoundingClientRect().bottom - card.getBoundingClientRect().top + 30 : 60] });
  }
  function open(s) {
    extra.clearLayers();
    const brief = small && !box.classList.contains("full");  // the plan is right below, so only what helps you find it there
    show(s, s.here.map(([i, p]) => h("article", { class: "stack" }, h("h2", {}, pinIcon(i.kind), h("span", {}, named(i, p))),
      facts([[T("Date"), i.day && (i.end_day && i.end_day !== i.day ? T("{a} to {b}", { a: short(i.day), b: short(i.end_day) }) : short(i.day))],
        [T("Time"), i.start_time && (i.end_time ? T("{a} to {b}", { a: i.start_time, b: i.end_time }) : i.start_time)], ...(brief ? [] : [[T("Type"), T(cap(i.kind))],
        [T("Place"), i.location], [T("Details"), i.details], [T("Coordinates"), coords(p)]])]),
      h("div", { class: "row" }, away(mapsTo(p), T("Directions"), "button main"), act(T("Edit"), () => itemForm(id, i, reload)), !p.code && !brief && act(T("Move pin"), () => aim(i))))));
  }

  // Tap-to-place: used for a new pin, a missing one, or moving one.
  function aim(i) {
    shut(); results.hidden = true;
    const stop = () => { placing = null; hint.hidden = true; canvas.classList.remove("aiming"); };
    placing = async at => { stop(); const p = { lat: +at.lat.toFixed(6), lon: +at.lng.toFixed(6) };
      if (!i) return itemForm(id, { kind: "activity", day: seen.day || m.trip.start_date, ...p }, reload);
      await api("PUT", `/api/items/${i.id}/pin`, p); await reload(); toast(T("Pin saved.")); };
    hint.replaceChildren(h("span", {}, i ? T("Tap where “{x}” should be.", { x: i.title }) : T("Tap the map where the new pin should go.")), h("button", { type: "button", onclick: stop }, T("Cancel")));
    hint.hidden = false; canvas.classList.add("aiming"); box.scrollIntoView({ block: "center" });
  }
  const drop1 = at => placing(at.wrap()).catch(e => toast(e.message));

  async function refresh() { m = await api("GET", `${base}/map`); shut(); paint(); find(); }
  const reload = () => changed ? changed() : refresh();
  async function find() {
    if (finding) return;
    finding = true;
    try {
      while (m.pending && canvas.isConnected) {
        status.textContent = m.pending === 1 ? T("Finding 1 more place…") : T("Finding {n} more places…", { n: m.pending });
        m = await api("POST", `${base}/map/find`);
        if (!canvas.isConnected) return;
        paint(); if (!touched) fit();
      }
      status.textContent = "";
    } catch (e) { status.replaceChildren(e.message, " ", act(T("Try again"), find, { class: "quiet" })); } finally { finding = false; }
  }

  const query = h("input", { type: "search", required: true, minlength: 2, maxlength: 200, enterkeyhint: "search", "aria-label": T("Find a place"), placeholder: T("Find a place") });
  const search = h("form", { class: "row", role: "search", onsubmit: async e => { e.preventDefault(); const b = search.querySelector("button"); b.disabled = true;
    try { const found = await api("POST", "/api/places/search", { trip_id: Number(id), text: query.value });
      results.replaceChildren(...(found.length ? found : [null]).map(p => h("li", {}, p ? h("button", { type: "button", onclick: () => pick(p) }, h("strong", {}, p.name || coords(p)), h("span", { class: "small soft" }, p.label)) : T("Nothing found."))));
      results.hidden = false; query.blur(); } catch (x) { toast(x.message); } finally { b.disabled = false; } } }, query, h("button", {}, T("Search")));
  function pick(p) {
    results.hidden = true; shut(); touched = true;
    marker(p.lat, p.lon, "other", p.name || coords(p), () => pick(p)).addTo(extra); map.setView([p.lat, p.lon], 15);
    show(p, h("article", { class: "stack" }, h("h2", {}, pinIcon("other"), h("span", {}, p.name || coords(p))), facts([[T("Place"), p.label], [T("Coordinates"), coords(p)]]),
      h("div", { class: "row" }, act(T("Add to the plan"), () => itemForm(id, { kind: "activity", title: p.name, location: p.name || coords(p), day: seen.day || m.trip.start_date, lat: p.lat, lon: p.lon }, reload), { class: "main" }), away(mapsTo(p), T("Directions")))));
  }

  const toggle = (name, fn, cls) => { const b = h("button", { type: "button", class: cls, "aria-pressed": "false", onclick: () => { b.setAttribute("aria-pressed", String(fn())); } }, name); return b; };
  const box = h("div", { class: "map" }, canvas, hint, h("div", { class: "over" }, toggle(T("Legend"), () => { legend.hidden = !legend.hidden; return !legend.hidden; }),
    toggle(T("Full screen"), () => { const full = box.classList.toggle("full"); shut(); hands(full || !small); return full; })), legend, card);
  // In a page you scroll, one finger or the wheel moves the page; two fingers move the map.
  const hands = free => { map?.dragging[free || !COARSE ? "enable" : "disable"](); map?.scrollWheelZoom[free ? "enable" : "disable"](); };
  new ResizeObserver((_, watch) => {
    if (!canvas.clientWidth) { if (map) { map.remove(); map = null; watch.disconnect(); } return; }
    if (map) return map.invalidateSize();
    map = L.map(canvas, { zoomControl: false, maxBoundsViscosity: 1, maxBounds: [[-85, -540], [85, 540]] });
    L.control.zoom({ position: "bottomright", zoomInTitle: T("Zoom in"), zoomOutTitle: T("Zoom out") }).addTo(map);
    map.attributionControl.setPrefix(false);
    // OpenStreetMap asks to be told which site its maps are shown on, so tiles, unlike the rest of the app, send that.
    L.tileLayer(m.tiles, { maxZoom: 19, referrerPolicy: "strict-origin-when-cross-origin", attribution: '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors' }).addTo(map);
    L.control.scale({ imperial: false }).addTo(map);
    layer = L.layerGroup().addTo(map); extra = L.layerGroup().addTo(map);
    seen.at && !small ? map.setView(...seen.at) : fit();
    hands(!small);
    for (const ev of ["pointerdown", "wheel", "keydown"]) canvas.addEventListener(ev, () => touched = true, { passive: true });
    map.on("moveend", () => { if (!small && touched && seen.id === id) seen.at = [map.getCenter(), map.getZoom()]; });
    map.on("click", e => placing ? drop1(e.latlng) : shut());
    paint(); find();
  }).observe(canvas);
  paint();

  return { trip: m.trip, ask, box, status, missing, dayLink, aim, refresh, lost, finder: h("div", { class: "finder" }, search, days, results) };
}

// Someone's own Google map, in Google's frame. It can't touch the app, and the app can't see into it.
function googleMap(id, mid) {
  return h("div", { class: "stack" }, h("iframe", { class: "google", src: `${GOOGLE}embed?mid=${encodeURIComponent(mid)}`, title: T("Your Google map"), loading: "lazy", allowfullscreen: true,
    sandbox: "allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox", referrerpolicy: "no-referrer" }),
  h("div", { class: "row small" }, away(`${GOOGLE}viewer?mid=${encodeURIComponent(mid)}`, T("Open in Google My Maps"), ""), h("span", { class: "soft" }, T("Blank? In My Maps, share the map so that anyone with the link can view it."))));
}

const chosen = {};  // which of the two maps each trip is showing
function either(id, mid, own) {
  if (!mid) return own;
  const place = h("div", {}), pick = h("div", { class: "row pick", role: "group", "aria-label": T("Map") });
  const draw = k => { chosen[id] = k; place.replaceChildren(k === "google" ? googleMap(id, mid) : own);
    pick.replaceChildren(...[["google", T("Your Google map")], ["trip", T("Trip map")]].map(([n, name]) => h("button", { type: "button", "aria-pressed": String(n === k), onclick: () => draw(n) }, name))); };
  draw(chosen[id] || "google");
  return h("div", { class: "stack" }, pick, place);
}

let kept = { key: null };  // the trip page redraws after every change; its map stays, so it doesn't flash or lose its place
export function mapOnTrip(id, mid, changed) {
  const key = `${id} ${lang}`;
  if (kept.key === key && kept.section.isConnected) { kept.refresh?.().catch(() => {}); return kept.section; }
  const section = h("section", { class: "small-map noprint", "aria-label": T("Map") }), now = kept = { key, section };
  tripMap(id, true, changed).then(t => { now.refresh = t.refresh;
    section.append(either(id, mid, h("div", { class: "stack" }, t.box,
      h("p", { class: "row small soft" }, COARSE && T("Move the map with two fingers, or open it full screen."), t.lost, t.status)))); }, () => section.remove());  // the plan is still there without it
  return section;
}

export async function mapPage(id) {
  const t = await tripMap(id), { trip } = t, base = `/api/trips/${id}`;
  const own = h("div", { class: "stack" }, t.ask, t.finder, t.box, t.status, h("div", { class: "row" }, act(T("Add a pin"), () => t.aim(null), { class: "main" }), t.dayLink), t.missing);
  const link = h("input", { type: "text", inputmode: "url", autocapitalize: "none", autocomplete: "off", required: true, maxlength: 2000, "aria-label": T("Link to your Google map"), placeholder: "https://www.google.com/maps/d/…" });
  const save = async text => { await api("PUT", `${base}/my-map`, { link: text }); delete chosen[id]; render(); };
  return [h("div", { class: "head" }, h("div", {}, h("h1", {}, trip.title), h("p", { class: "soft" }, commas([trip.destination, span(trip)])), tripTabs(id, "map"))),
    h("div", { class: "stack" }, either(id, trip.my_map, own),
      h("section", { class: "sheet stack" }, h("h2", {}, T("Google My Maps")),
        trip.my_map ? h("div", { class: "row" }, h("strong", {}, T("Your Google map is shown with this trip.")), act(T("Stop showing it"), () => save("")))
          : [h("p", { class: "soft" }, T("Show your own Google map here. In My Maps, share the map so that anyone with the link can view it, then copy the link and paste it below.")),
            h("form", { class: "row", onsubmit: async e => { e.preventDefault(); try { await save(link.value); window.scrollTo(0, 0); } catch (x) { toast(x.message); } } }, link, h("button", { class: "main" }, T("Show my map")))],
        h("p", { class: "soft" }, T("Or move the pins as a file. In My Maps, choose Import to open the file from here, or Export to KML/KMZ in the map's menu to make one for this app.")),
        h("div", { class: "row" }, h("a", { class: "button", href: `${base}/trip.kml`, download: true }, T("Download for My Maps")), h("a", { class: "button", href: `#/import/${id}` }, T("Import from My Maps")))))];
}
