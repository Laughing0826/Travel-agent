// Starts the app: the sign-in page, the top bar and which page to show.
import { lang, T, useLang } from "./language.js";
import { act, api, h, me, render, safe, setMe, shell, view, when } from "./core.js";
import { langPicker } from "./language-picker.js";
import { assistantPage } from "./assistant.js";
import { faresPage } from "./fares.js";
import { importPage } from "./importing.js";
import { alertsPage, badge, peek } from "./reminders.js";
import { settingsPage } from "./settings.js";
import { spendingPage } from "./spending.js";
import { tripPage, tripsPage } from "./trips.js";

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

export function driveState() {
  const d = me.drive;
  return h("div", { class: "row small" }, d.error ? h("p", { class: "problem" }, d.error) : h("p", {}, d.saved ? T("Last saved {x}.", { x: when(d.saved) }) : T("Saves within a minute of a change.")),
    safe(d.url) && h("a", { href: d.url, target: "_blank", rel: "noopener noreferrer" }, T("Open the folder")),
    act(T("Save now"), async () => { await api("POST", "/api/drive/save"); render(); }, { class: "quiet", busy: T("Saving…") }));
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

async function openPage() {
  const mine = ++turn, here = location.hash, [, page, id, part] = here.split("/");
  try {
    setMe(await api("GET", "/api/me"));
    if (!me.lang) await api("PUT", "/api/language", { lang });  // first sign-in: keep what was picked on the way in
    useLang(me.lang || lang); bar();
    const pages = { trips: () => part === "spending" ? spendingPage(id) : id ? tripPage(id) : tripsPage(), import: () => importPage(id), fares: faresPage, assistant: assistantPage, alerts: alertsPage, settings: settingsPage };
    const kids = await (pages[page] || tripsPage)();
    if (mine !== turn) return;
    view.replaceChildren(...kids.flat().filter(Boolean));
    if (here !== last) { window.scrollTo(0, 0); view.focus({ preventScroll: true }); last = here; }
  } catch (e) { if (mine === turn && me) view.replaceChildren(h("p", { class: "sheet problem", role: "alert" }, e.message)); }
}

export async function start() {
  const r = await fetch("/api/me").catch(() => null);
  if (!r || !r.ok) return welcome();
  if (location.search) history.replaceState(null, "", location.pathname + location.hash);
  openPage();
}

Object.assign(shell, { render: openPage, welcome });

window.addEventListener("hashchange", () => {
  for (const d of document.querySelectorAll("dialog[open]")) d.close();  // going back leaves the form too
  if (me) openPage(); });

useLang(lang);
start();
