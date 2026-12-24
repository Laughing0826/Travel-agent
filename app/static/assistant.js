// Chat with the assistant.
import { T } from "./language.js";
import { act, api, confirmBox, h, render, toast } from "./core.js";

export async function assistantPage() {
  const talk = h("ul", { class: "talk", "aria-live": "polite" }), box = h("textarea", { name: "text", rows: 2, required: true, "aria-label": T("Message"), placeholder: T("Ask about a trip or a fare") });
  const send = h("button", { class: "main" }, T("Send")), here = location.hash;
  let count = -1;
  const show = c => { send.disabled = c.busy;
    const n = c.messages.length + (c.busy ? .5 : 0); if (n === count) return; count = n;
    talk.replaceChildren(...c.messages.map(m => h("li", { class: m.role }, m.text)), ...(c.busy ? [h("li", { class: "notice" }, T("Working on it…"))] : []));
    if (c.messages.length) window.scrollTo(0, document.body.scrollHeight); };
  const poll = async () => { while (location.hash === here && talk.isConnected) { await new Promise(r => setTimeout(r, 1500));
    try { const c = await api("GET", "/api/chat"); show(c); if (!c.busy) return; } catch { return; } } };
  const first = await api("GET", "/api/chat");
  setTimeout(() => { show(first); if (first.busy) poll(); });
  return [h("div", { class: "head" }, h("h1", {}, T("Assistant")), first.messages.length > 0 && act(T("Delete chat"), () =>
    confirmBox(T("Delete this chat here and at Anthropic?"), T("Delete chat"), async () => { await api("DELETE", "/api/chat"); render(); }), { class: "quiet bad" })),
  !first.enabled && h("p", { class: "sheet note warning" }, T("Add ANTHROPIC_API_KEY to the app's settings (Environment on Render) to use the assistant.")),
  !first.messages.length && h("div", { class: "sheet stack" }, h("p", {}, T("It can read and change your trips and fare watches. It can't book, pay, delete or email. For example:")),
    h("ul", { class: "stack" }, [T("Which nights in my next trip have no hotel?"), T("I paid HK$320 for lunch today, split it with everyone"), T("Watch Hong Kong to Osaka for Easter, direct only, alert me under HK$2,500"), T("Is now a good time to buy my Tokyo flight?")].map(x =>
      h("li", {}, act(x, () => { box.value = x; box.focus(); }))))),
  talk, h("form", { class: "compose", onsubmit: async e => { e.preventDefault(); send.disabled = true;
    try { show(await api("POST", "/api/chat", { text: box.value })); box.value = ""; poll(); } catch (x) { toast(x.message); send.disabled = false; } } }, box, send)];
}
