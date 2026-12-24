// Settings: Google permissions, language and this month's use.
import { T } from "./language.js";
import { act, api, h, me, setMe, shell, toast } from "./core.js";
import { langPicker } from "./language-picker.js";
import { start } from "./app.js";
import { installTip } from "./device.js";
import { driveState } from "./drive.js";
import { mapSettings } from "./map.js";

export function settingsPage() {
  const g = [["drive_save", T("Save to Google Drive"), T("Keeps a copy of your trips, spending and receipt photos in your Drive, updated within a minute. The app can only see files it made.")],
    ["email_alerts", T("Gmail reminders"), T("Emails fare and trip reminders from your Gmail to yourself. It can't read your mail.")],
    ["calendar", T("Google Calendar"), T("Adds and updates plan items in your main calendar.")],
    ["drive", T("Import from Google Drive"), T("Reads your files, so you can import a plan. Changes nothing.")],
    ["gmail", T("Gmail booking emails"), T("Reads your mail, so you can import bookings. Changes nothing.")]];
  return [h("div", { class: "head" }, h("div", {}, h("h1", {}, T("Settings")), h("p", { class: "soft" }, me.demo ? T("Demo") : T("Signed in as {x}", { x: me.email }))),
    act(T("Sign out"), async () => { await api("POST", "/auth/logout"); setMe(null); shell.welcome(); })),
  h("div", { class: "stack" }, h("section", { class: "sheet setting-lang" }, h("div", {}, h("h2", {}, T("Language")), h("p", { class: "soft" }, T("Screens, alerts, emails and Claude's replies all use this language."))), langPicker()),
    h("section", { class: "sheet" }, h("h2", {}, "Google"), g.map(([k, name, what]) => h("div", { class: "setting" },
    h("div", {}, h("h3", {}, name), h("p", { class: "soft" }, what), k === "drive_save" && me.features[k] && driveState(),
      k === "email_alerts" && me.features[k] && h("div", { class: "row small" }, act(T("Send a test"), async () => { await api("POST", "/api/alerts/test"); toast(T("Sent. Check that your phone shows a notification.")); }, { class: "quiet", busy: T("Sending…") }))), me.features[k] ? h("strong", {}, T("On")) : me.demo ? h("span", { class: "soft" }, T("Needs sign-in")) : h("a", { class: "button", href: `/auth/connect/${k}` }, T("Turn on")))),
    Object.values(me.features).some(Boolean) && h("div", { class: "setting" }, h("p", { class: "soft" }, T("Removes all these permissions. Your trips stay, and so do the copies in your Drive.")),
      act(T("Disconnect Google"), async () => { await api("DELETE", "/api/google"); await start(); }, { class: "bad" }))),
  mapSettings(), installTip() || "",
  h("section", { class: "sheet stack" }, h("h2", {}, T("This month's use")), h("dl", { class: "money" },
    h("dt", {}, T("Live fare lookups")), h("dd", {}, T("{a} of {b}", { a: me.lookups[0], b: me.lookups[1] })), h("dt", {}, T("Hong Kong site scans")), h("dd", {}, T("{a} of {b}", { a: me.scans[0], b: me.scans[1] })))),
  h("section", { class: "sheet stack" }, h("h2", {}, T("Hong Kong sites it scans")), h("p", {}, me.sites.join(", ")),
    h("p", { class: "small soft" }, T("Change the list with HK_SITES in the app's settings (Environment on Render)."))))];
}
