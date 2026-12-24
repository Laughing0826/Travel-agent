// Reminders: the Alerts page, the count in the top bar and the check for new ones.
import { commas, T } from "./language.js";
import { api, h, linked, me, render, toast, when } from "./core.js";

export async function alertsPage() {
  const list = await api("GET", "/api/alerts");
  if (list.some(a => !a.read)) api("POST", "/api/alerts/read").then(() => { me.unread = 0; badge(); });
  return [h("div", { class: "head" }, h("h1", {}, T("Alerts"))), list.length ? h("ul", { class: "sheet alerts" }, list.map(a =>
    h("li", { class: a.read ? "" : "new" }, h("h2", {}, a.title), h("p", {}, linked(a.body)),
      (a.watch_id || a.trip_id) && h("p", {}, h("a", { href: a.watch_id ? "#/fares" : `#/trips/${a.trip_id}` }, a.watch_id ? T("Open the fare") : T("Open the trip"))),
      h("p", { class: "small soft" }, commas([when(a.created_at), a.emailed === 1 && T("emailed"), a.emailed === -1 && T("email not sent yet, trying again")])))))
    : h("p", { class: "sheet" }, T("No alerts yet. Fare drops, Hong Kong offers and trip reminders show up here."))];
}

let newest;  // the last alert this page knows about

export function badge() {
  const u = document.getElementById("unread"), n = me.newest;
  u.hidden = !me.unread; u.textContent = me.unread;
  if (newest !== undefined && n && n.id > newest && me.unread) toast(T("New alert: {x}", { x: n.title }));
  newest = n ? n.id : 0;
}

// An open page looks for new alerts every minute, and straight away when you come back to it.
export async function peek() {
  if (!me || document.hidden) return;
  const r = await fetch("/api/alerts/news").catch(() => null), n = r && r.ok && await r.json().catch(() => null);
  if (!n || !me) return;
  const fresh = n.newest && n.newest.id > newest;
  Object.assign(me, n); badge();
  if (fresh && location.hash === "#/alerts") render();
}
