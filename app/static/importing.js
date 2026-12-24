// Bringing in a plan: read it, show it, then save it.
import { commas, sentences, T } from "./language.js";
import { act, api, h, me, money, nice, route, span, toast } from "./core.js";

export function importPage(tripId) {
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
  const file = h("input", { class: "vh", onchange: () => picked.textContent = file.files[0]?.name || T("No file chosen"), type: "file", "aria-label": T("Plan document") });  // no `accept`: iPhones would grey out My Maps files
  const text = h("textarea", { rows: 6, "aria-label": T("Plan text"), placeholder: T("Paste an itinerary, a quote or a booking email") });
  return [h("div", { class: "head" }, h("div", {}, h("h1", {}, into ? T("Import into this trip") : T("Import a plan")),
    h("p", { class: "soft" }, T("Claude reads the document and shows you the result. Nothing is saved until you say so.")))),
  !me.ai && h("p", { class: "sheet note warning" }, T("Add ANTHROPIC_API_KEY to the app's settings (Environment on Render) to read documents. My Maps files work without it.")),
  h("div", { class: "stack" }, out, h("section", { class: "sheet stack" }, h("h2", {}, T("A file or screenshot")), h("div", { class: "row" }, h("label", { class: "button" }, T("Choose file"), file), picked),
    h("p", { class: "small soft" }, T("PDF up to 80 MB. Word, Excel, text or an image up to 20 MB. Or a KML or KMZ file from Google My Maps, which keeps its pins.")),
    h("div", {}, act(T("Read file"), () => { if (!file.files[0]) throw new Error(T("Choose a file first.")); const f = new FormData(); f.append("file", file.files[0]);
      return read(() => api("POST", "/api/import/file", f))(); }, { class: "main" }))),
    h("section", { class: "sheet stack" }, h("h2", {}, T("Pasted text")), text, h("div", {}, act(T("Read text"), read(() => api("POST", "/api/import/text", { text: text.value }))))),
    pick("drive", T("Google Drive"), T("Lets the app read your Drive files, so you can pick a plan from it."), true),
    pick("gmail", T("Booking emails in Gmail"), T("Lets the app read your Gmail, to list likely booking emails for you to pick from."), false))];
}
