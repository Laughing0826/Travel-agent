// What differs between the website and the app opened from a Home Screen icon.
import { act, h, toast } from "./core.js";
import { T } from "./language.js";

const nav = window.navigator;
export const apple = /iPhone|iPad|iPod/.test(nav.userAgent) || nav.platform === "MacIntel" && nav.maxTouchPoints > 1;  // iPads say they're Macs
export const installed = nav.standalone === true || window.matchMedia("(display-mode: standalone)").matches;
if (installed) document.documentElement.classList.add("app");

export const installTip = () => apple && !installed && h("section", { class: "sheet stack" }, h("h2", {}, T("Use it as an app")),
  h("p", {}, T("In Safari, tap Share, then Add to Home Screen. Open the app from its new icon and sign in there.")));

function popup(...kids) {
  const d = h("dialog", {}, h("div", { class: "stack" }, ...kids.map(k => typeof k === "function" ? k(() => d.close()) : k), h("div", { class: "row" }, act(T("Close"), () => d.close(), { class: "quiet" }))));
  d.addEventListener("close", () => d.remove());
  document.body.append(d); d.showModal();
}

// A Home Screen app on an iPhone or iPad has no Back button, and a download can leave it stuck on a blank page
// (WebKit bug 290847). There, files go to the Share sheet instead, and photos open on top of the page.
async function share(href) {
  const r = await fetch(href);
  if (!r.ok) throw new Error(T("Something went wrong ({n}).", { n: r.status }));
  const name = decodeURIComponent(/filename\*=UTF-8''([^;]+)/.exec(r.headers.get("content-disposition") || "")?.[1] || href.split("/").pop());
  const file = new File([await r.blob()], name, { type: r.headers.get("content-type").split(";")[0] });
  if (!nav.canShare?.({ files: [file] })) throw new Error(T("This device can't save that file from the app. Open the website in Safari to download it."));
  const send = () => nav.share({ files: [file] }).catch(e => { if (e.name !== "AbortError") throw e; });
  try { await send(); } catch (e) {
    if (e.name !== "NotAllowedError") throw e;  // it took too long after the tap, so a new tap is needed
    popup(h("h2", {}, name), shut => act(T("Save or share"), async () => { await send(); shut(); }, { class: "main" }));
  }
}

if (installed && apple) document.addEventListener("click", e => {
  const a = e.target.closest?.("a[href]");
  if (!a || a.origin !== window.location.origin) return;
  if (a.hasAttribute("download")) { e.preventDefault(); share(a.getAttribute("href")).catch(x => toast(x.message)); }
  else if (a.target === "_blank") { e.preventDefault(); popup(h("img", { class: "photo", src: a.getAttribute("href"), alt: a.querySelector("img")?.alt || "" })); }
});
