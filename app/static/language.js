// The language of the screens. The English sentence is the key; yue.js holds the Cantonese.
import YUE from "./yue.js";

export const LANGS = [["en", "English"], ["yue", "廣東話"]];
export let lang = localStorage.getItem("lang") || (/^(zh|yue)/i.test(navigator.language) ? "yue" : "en");
export const T = (text, v = {}) => (lang === "yue" && YUE[text] || text).replace(/{(\w+)}/g, (_, k) => v[k]);
export const commas = parts => parts.filter(Boolean).join(lang === "yue" ? "，" : ", ");
export const sentences = parts => parts.filter(Boolean).join(lang === "yue" ? "" : " ");
export const locale = () => lang === "yue" ? "zh-HK" : "en-GB";

export function useLang(code) {
  lang = code; localStorage.setItem("lang", code);
  document.documentElement.lang = code === "yue" ? "yue-Hant-HK" : "en";
  document.title = T("Travel agent");
  for (const el of document.querySelectorAll("[data-t]")) el.textContent = T(el.dataset.t);
}
