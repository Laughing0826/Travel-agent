// The state of the copy in Google Drive.
import { T } from "./language.js";
import { act, api, h, me, render, safe, when } from "./core.js";

export function driveState() {
  const d = me.drive;
  return h("div", { class: "row small" }, d.error ? h("p", { class: "problem" }, d.error) : h("p", {}, d.saved ? T("Last saved {x}.", { x: when(d.saved) }) : T("Saves within a minute of a change.")),
    safe(d.url) && h("a", { href: d.url, target: "_blank", rel: "noopener noreferrer" }, T("Open the folder")),
    act(T("Save now"), async () => { await api("POST", "/api/drive/save"); render(); }, { class: "quiet", busy: T("Saving…") }));
}
