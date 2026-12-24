// The English / 廣東話 switch.
import { lang, LANGS, useLang } from "./language.js";
import { api, h, me, render, shell, toast } from "./core.js";

export function langPicker() {
  return h("div", { class: "langs", role: "group", "aria-label": "Language / 語言" }, LANGS.map(([code, name]) =>
    h("button", { type: "button", lang: code === "yue" ? "yue-Hant-HK" : "en", "aria-pressed": String(code === lang), onclick: () => setLang(code).catch(e => toast(e.message)) }, name)));
}

async function setLang(code) {
  if (me) await api("PUT", "/api/language", { lang: code });
  useLang(code);
  me ? render() : shell.welcome();
}
