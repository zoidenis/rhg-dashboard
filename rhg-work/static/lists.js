/* RHG Work: the lists. One component shows the same tasks as a grid, a board or a calendar: My tasks, Assigned by me, a team, a
   project. Filters live in the address; columns, widths, order, grouping and the kind of view belong to the person and are kept on
   the server. On a phone the grid becomes lines a thumb can use. */
"use strict";
Object.assign(P, {
  today: '<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6L7 7M17 17l1.4 1.4M18.4 5.6L17 7M7 17l-1.4 1.4"/>', assigned: '<circle cx="9" cy="8" r="3.4"/><path d="M3 19c.8-3.4 3-4.7 6-4.7M14 16h7M18 12.8l3.2 3.2-3.2 3.2"/>',
  inbox: '<path d="M4 13l2.5-8h11L20 13v6H4zM4 13h4.5l1.5 2.5h4l1.5-2.5H20"/>', calendar: '<rect x="4" y="5.5" width="16" height="14.5" rx="2"/><path d="M4 10h16M8.5 3v4M15.5 3v4"/>', requests: '<path d="M4 5h16v11H9l-5 4zM8 9h8M8 12h5"/>',
  blocked: '<circle cx="12" cy="12" r="8"/><path d="M7.5 12h9"/>', caret: '<path d="M9 6l6 6-6 6"/>', down: '<path d="M6 9l6 6 6-6"/>', menu: '<path d="M4 6h16M4 12h16M4 18h16"/>', star: '<path d="M12 4l2.4 5 5.6.7-4.1 3.8 1.1 5.5-5-2.8-5 2.8 1.1-5.5L4 9.7 9.6 9z"/>',
  pin: '<path d="M9 4h6l-1 6 3 3H7l3-3zM12 13v7"/>', link: '<path d="M9 15l6-6M10.5 6.5l1.8-1.8a4 4 0 015.7 5.7l-1.8 1.8M13.5 17.5l-1.8 1.8A4 4 0 016 13.6l1.8-1.8"/>', note: '<path d="M4 5h16v11H9l-5 4z"/>', clip: '<path d="M18 11l-6.5 6.5a4 4 0 01-5.6-5.6L13 4.8a2.7 2.7 0 013.8 3.8l-7 7a1.3 1.3 0 01-1.9-1.9L14 7.6"/>',
  sub: '<path d="M6 4v9a3 3 0 003 3h9M15 13l3 3-3 3"/>', cols: '<rect x="4" y="5" width="16" height="14" rx="1.5"/><path d="M9.5 5v14M14.5 5v14"/>', wide: '<path d="M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7"/>', unicorn: '<path d="M12 3l1.8 5.4L19 10l-5.2 1.6L12 17l-1.8-5.4L5 10l5.2-1.6zM18.5 16l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/>',
  repeat: '<path d="M5 11a7 7 0 0112-4.5L19 8M19 4v4h-4M19 13a7 7 0 01-12 4.5L5 16M5 20v-4h4"/>', clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3.5 2"/>', archive: '<path d="M4 5h16v4H4zM5.5 9v10h13V9M10 13h4"/>', dot: '<circle cx="12" cy="12" r="5" fill="currentColor" stroke="none"/>', place: '<path d="M12 21s-6.5-6-6.5-11a6.5 6.5 0 0113 0c0 5-6.5 11-6.5 11z"/><circle cx="12" cy="10" r="2.3"/>',
});
const phone = () => matchMedia("(max-width:820px)").matches;
matchMedia("(max-width:820px)").addEventListener("change", () => me && draw(true));

/* ---------------------------------------------------------------- the person's choices, kept on the server */
let prefT = {};
const pref = k => me.prefs[k] || {};
function setPref(k, v){ me.prefs[k] = v; clearTimeout(prefT[k]); prefT[k] = setTimeout(() => { delete prefT[k]; api("prefs", {key: k, value: v}).catch(e => toast(e.message)); }, 500); }
addEventListener("pagehide", () => { for (const k in prefT) { clearTimeout(prefT[k]); fetch("api/prefs", {method: "POST", keepalive: true, credentials: "same-origin", headers: {"Content-Type": "application/json", "X-CSRF-Token": me.csrf || ""}, body: JSON.stringify({key: k, value: me.prefs[k]})}); } prefT = {}; });
const ui = (k, d) => (pref("ui")[k] ?? d), setUi = (k, v) => setPref("ui", {...pref("ui"), [k]: v});

/* ---------------------------------------------------------------- one small menu for everything that opens under a button */
let popFrom = null;
function closePop(focus){ const p = $(".pop"); if (!p) return; p.remove(); const f = popFrom; popFrom = null; if (f) { f.removeAttribute && f.removeAttribute("aria-expanded"); if (focus && f.isConnected) f.focus(); } }
function pop(at, html, init, label = ""){
  closePop(); const p = document.createElement("div"), r = at.getBoundingClientRect ? at.getBoundingClientRect() : {left: at.x, right: at.x, top: at.y, bottom: at.y};
  p.className = "pop"; p.tabIndex = -1; if (label) p.setAttribute("aria-label", label); p.innerHTML = html; document.body.append(p); popFrom = at.focus ? at : document.activeElement; if (at.setAttribute) at.setAttribute("aria-expanded", "true");
  if (!phone()) { const w = p.offsetWidth, h = p.offsetHeight; p.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + "px"; p.style.top = (r.bottom + h + 8 > innerHeight && r.top - h - 4 > 0 ? r.top - h - 4 : Math.min(r.bottom + 4, Math.max(8, innerHeight - h - 8))) + "px"; }
  if (init) init(p); const f = $("[autofocus],[aria-checked=true],button,input,select", p); if (f) f.focus();
  return p;
}
/* items: [value, label, icon, checked] or null for a line between them */
function menu(at, items, pick, label = ""){
  const l = items.filter((x, i) => x || (i && items[i - 1]));
  pop(at, `<div role="menu">${l.map((x, i) => x ? `<button type="button" role="${x[3] === undefined ? "menuitem" : "menuitemradio"}" ${x[3] === undefined ? "" : `aria-checked="${!!x[3]}"`} data-i="${i}">${x[2] ? (x[2][0] === "<" ? x[2] : ic(x[2])) : ""}<span>${esc(x[1])}</span></button>` : "<hr>").join("")}</div>`, p => {
    p.onclick = e => { const b = e.target.closest("[data-i]"); if (b) { closePop(true); pick(l[b.dataset.i][0]); } };
    p.onkeydown = e => { const b = $$("[data-i]", p), i = b.indexOf(document.activeElement); if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); b[(i + (e.key === "ArrowDown" ? 1 : b.length - 1)) % b.length].focus(); } else if (e.key.length === 1 && !e.ctrlKey) { const n = b.find((x, j) => j > i && x.textContent.trim().toLowerCase().startsWith(e.key.toLowerCase())) || b.find(x => x.textContent.trim().toLowerCase().startsWith(e.key.toLowerCase())); if (n) n.focus(); } };
  }, label);
}
document.addEventListener("pointerdown", e => { if ($(".pop") && !e.target.closest(".pop")) closePop(); }, true);
document.addEventListener("keydown", e => { if (e.key === "Escape" && $(".pop")) { e.stopImmediatePropagation(); e.preventDefault(); closePop(true); } else if (e.key === "Tab" && $(".pop") && !$(".pop input,.pop select")) closePop(true); }, true);

/* what was being written stays when a part of the screen is drawn again: fields with data-keep */
function keep(root, fn){
  const old = {}; $$("[data-keep]", root).forEach(x => old[x.dataset.keep] = x.value);
  const a = document.activeElement, k = a && root.contains(a) && a.dataset ? a.dataset.keep : null, sel = k && a.selectionStart != null ? [a.selectionStart, a.selectionEnd] : null;
  fn();
  $$("[data-keep]", root).forEach(x => { if (old[x.dataset.keep]) x.value = old[x.dataset.keep]; });
  if (k) { const n = $(`[data-keep="${CSS.escape(k)}"]`, root); if (n) { n.focus(); if (sel) try { n.setSelectionRange(...sel); } catch (e) {} } }
}

/* ---------------------------------------------------------------- the fields of a task, edited the same way in the grid, on the board and in the panel */
const dayPlus = n => dayKey(new Date(Date.now() + n * 864e5));
const wd = () => (new Date(dayPlus(0) + "T12:00:00Z").getUTCDay() + 6) % 7;                 // Monday = 0
const nextMon = () => dayPlus(7 - wd());
const LONG = {sq: "janar shkurt mars prill maj qershor korrik gusht shtator tetor nëntor dhjetor".split(" "), en: "January February March April May June July August September October November December".split(" ")};       // not every browser speaks Albanian
const DAYS = {sq: "e hënë,e martë,e mërkurë,e enjte,e premte,e shtunë,e diel".split(","), en: "Monday,Tuesday,Wednesday,Thursday,Friday,Saturday,Sunday".split(",")};
const longDay = k => { const d = new Date(k + "T12:00:00Z"); return `${DAYS[lang][(d.getUTCDay() + 6) % 7]}, ${d.getUTCDate()} ${LONG[lang][d.getUTCMonth()]}`; };
const PR = ["urgent", "high", "normal", "low"];
const prTag = p => `<span class="prio ${p}">${t("pr." + p)}</span>`;
const can = (x, a) => x.actions.includes(a);
const setF = (x, patch) => change(`tasks/${x.id}/edit`, {...patch, version: x.version});
const E = {
  status(x, at){
    const extra = [["accept", "d.accept"], ["resolve", "d.resolve"], ["confirm", "d.confirm"], ["approve", "d.approve"], ["return", "d.return"], ["submit", "sh.submit"], ["reopen", "d.reopen"], ["ack", "d.ack"]].filter(([a]) => can(x, a) && !(a === "submit" && x.kind !== "routine"));
    if (!x.moves.length && !extra.length) return;
    menu(at, [...x.moves.map(s => [s, t("st." + s), stIcon(s)]), extra.length ? null : 0, ...extra.map(([a, l]) => ["!" + a, t(l), "check"])].filter(v => v !== 0), v => v[0] === "!" ? act(x, v.slice(1)) : D.move(x, v), t("f.status"));
  },
  priority: (x, at) => can(x, "edit") && menu(at, PR.map(p => [p, t("pr." + p), "", p === x.priority]), v => v !== x.priority && setF(x, {priority: v}), t("f.priority")),
  async owner(x, at){ if (!can(x, "assign") || x.private || (x.kind === "request" && !x.accepted_at)) return; const l = x.assignable || await api("people?team=" + x.team_id).catch(e => (toast(e.message), null)); if (l) menu(at, l.map(p => [p.username, p.name, "", p.username === x.owner]), v => v !== x.owner && setF(x, {owner: v}), t("f.owner")); },
  due(x, at){ if (can(x, "edit")) datePop(at, x.due_at, true, v => setF(x, {due_at: v}), !x.delegated_by && x.kind === "task" && !x.repeat); },
  start(x, at){ if (can(x, "edit")) datePop(at, x.start_on, false, v => setF(x, {start_on: v}), true); },
  async project(x, at){ if (!can(x, "edit") || x.private || x.kind === "routine") return; const l = await api("projects").catch(() => []); menu(at, [[null, t("none"), "", !x.project_id], ...l.map(p => [p.id, p.name, "", p.id === x.project_id])], v => v !== x.project_id && setF(x, {project_id: v}), t("f.project")); },
  async phase(x, at){ if (!can(x, "edit") || !x.project_id) return; const p = await api("projects/" + x.project_id).catch(() => null); if (p) menu(at, [[null, t("none"), "", !x.phase_id], ...p.phases.map(h => [h.id, h.name, "", h.id === x.phase_id])], v => setF(x, {phase_id: v}), t("f.phase")); },
  async labels(x, at){ if (!can(x, "edit")) return; const all = await api("labels").catch(() => []); pop(at, `<form class="pf"><label class="f"><span>${t("f.labels")}</span><input name="v" autofocus maxlength="200" value="${esc(x.labels.join(", "))}" list="lbs"></label><datalist id="lbs">${all.map(l => `<option value="${esc(l)}">`).join("")}</datalist><p class="sub">${t("f.labels.h")}</p><button class="btn pri sm">${t("save")}</button></form>`, p => $("form", p).onsubmit = e => { e.preventDefault(); const v = $("input", p).value.split(",").map(s => s.trim()).filter(Boolean); closePop(true); setF(x, {labels: v}); }); },
  repeat(x, at){ if (!can(x, "edit") || x.kind !== "task") return; if (!x.due_at) return toast(t("rp.needs")); const c = x.repeat && x.repeat.n === 1 ? x.repeat.every : x.repeat ? "x" : ""; menu(at, [["", t("rp.never"), "", !c], ...["day", "weekday", "week", "month", "quarter", "year"].map(k => [k, t("rp." + k), "", c === k])], v => setF(x, {repeat: v ? {every: v} : null}), t("f.repeat")); },
  async approver(x, at){ if (!can(x, "edit") || x.private || x.kind === "request" || x.kind === "routine") return; const l = await api("people?team=" + x.team_id).catch(() => []); menu(at, [["", t("none"), "", !x.approver], ...l.filter(p => p.username !== x.owner).map(p => [p.username, p.name, "", p.username === x.approver])], v => setF(x, {approver: v || null}), t("f.approver")); },
  title(x, at){ const td = at.closest("td"); if (!td || !can(x, "edit")) return openTask(x.id); const b = $(".tt", td), i = document.createElement("input"); i.className = "ren"; i.value = x.title; i.maxLength = 200; i.setAttribute("aria-label", t("f.title")); b.replaceWith(i); i.focus(); i.select(); let over = false;
    const end = async ok => { if (over) return; over = true; const v = i.value.trim(); if (!ok || !v || v === x.title) { i.replaceWith(b); td.focus(); return; } i.dataset.sent = 1; const r = await setF(x, {title: v}); if (!r && i.isConnected) { over = false; delete i.dataset.sent; } }; i.onkeydown = e => { e.stopPropagation(); if (e.key === "Enter") { e.preventDefault(); end(true); } if (e.key === "Escape") { e.preventDefault(); end(false); } }; i.onblur = () => end(true); },
};
function datePop(at, v, time, pick, clear){
  const q = [[dayPlus(0), t("due.today")], [dayPlus(1), t("due.tomorrow")], [nextMon(), t("due.nextweek")]];
  pop(at, `<form class="pf">${q.map(([d, l]) => `<button type="button" class="pq" data-d="${d}"><span>${l}</span><span class="sub">${dmy(d)}</span></button>`).join("")}<label class="f"><span>${t(time ? "due.at" : "due.day")}</span><input type="${time ? "datetime-local" : "date"}" name="v" value="${time ? localInput(v) : esc(v || "")}"></label><div class="acts"><button class="btn pri sm">${t("save")}</button>${clear && v ? `<button type="button" class="btn sm" data-d="">${t("due.clear")}</button>` : ""}</div></form>`, p => {
    p.onclick = e => { const b = e.target.closest("[data-d]"); if (b) { closePop(true); pick(b.dataset.d || null); } }; $("form", p).onsubmit = e => { e.preventDefault(); const n = $("input", p).value; if (n) { closePop(true); pick(n); } }; }, t("f.due"));
}
/* the buttons that are not a field: from the panel, the grid and the menu of a line */
function act(x, a){
  const go1 = (p, b = {}) => change(`tasks/${x.id}/${p}`, {version: x.version, ...b}, async () => { toast(t("saved")); await refresh(); });
  if (a === "accept" || a === "resolve") return api("tasks/" + x.id).then(d => D[a](d)).catch(e => toast(e.message));
  if (a === "submit") return api("tasks/" + x.id).then(d => { shown[d.id] = d; D.submit(d.id); }).catch(e => toast(e.message));
  if (a === "reopen" && x.owner === me.username && x.requester === me.username && !x.needs_approval) return go1("reopen");
  if (a === "reopen" || a === "return") return D.reason(t("d." + a), v => [`tasks/${x.id}/${a}`, {reason: v, version: x.version}]);
  return go1(a);
}
/* Assign to: type a name; the team comes from where the person works */
const assignField = () => `<div class="f" data-assign><span id="asl">${t("f.assign")}</span><div class="cbx"><input name="assign" type="text" role="combobox" aria-labelledby="asl" aria-expanded="false" aria-controls="asb" autocomplete="off" maxlength="80" placeholder="${t("f.me")}"><input type="hidden" name="owner"><div class="mlist" id="asb" role="listbox" hidden></div></div><p class="sub" data-note hidden></p></div>`;
async function assignTo(d, s, pj, changed){
  const box = $("[data-assign]", d), i = $("input", box), h = $('[name="owner"]', box), b = $("#asb", box), all = s.innerHTML; let now = 0;
  const people = await api("colleagues" + (pj ? "?project=" + pj.id : "")).catch(() => []); if (!d.isConnected) return;
  if (!people.length) { i.disabled = true; const n = $("[data-note]", box); n.hidden = false; n.textContent = t(me.lead_of.length || pj ? "as.nobody" : "no.lead"); if (me.admin) { n.insertAdjacentHTML("beforeend", ` <a href="#/admin">${t("nav.admin")}</a>`); $("a", n).onclick = () => { d.close(); d.remove(); }; } return; }
  const place = p => { const u = me.all_teams.find(x => x.id === p.teams[0]); return u ? unitName(u) : ""; }, shut = () => { b.hidden = true; i.setAttribute("aria-expanded", "false"); };
  const show = () => { const q = i.value.trim().toLowerCase(), l = people.filter(p => (p.name + " " + p.username).toLowerCase().includes(q)).slice(0, 8); now = 0; b.innerHTML = l.map((p, n) => `<button type="button" role="option" tabindex="-1" aria-selected="${!n}" data-u="${esc(p.username)}">${esc(p.name)} <span class="sub">${esc(place(p))}</span></button>`).join("") || `<p class="sub" style="padding:8px 10px">${t("as.none")}</p>`; b.hidden = false; i.setAttribute("aria-expanded", "true"); };
  const pick = u => { const p = people.find(x => x.username === u); h.value = u; i.value = p.name; shut(); s.innerHTML = p.teams.map(id => me.all_teams.find(x => x.id === id)).filter(Boolean).map(x => opt(x.id, unitName(x), p.teams[0])).join(""); changed(); };
  i.oninput = () => { if (h.value) { h.value = ""; s.innerHTML = all; changed(); } show(); }; i.onfocus = () => { if (!h.value) show(); }; i.onblur = shut;
  i.onkeydown = e => { const o = $$("button", b); if (b.hidden) return; if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (!o.length) return; o[now].setAttribute("aria-selected", "false"); now = (now + (e.key === "ArrowDown" ? 1 : o.length - 1)) % o.length; o[now].setAttribute("aria-selected", "true"); } else if (e.key === "Enter") { e.preventDefault(); if (o[now]) pick(o[now].dataset.u); } else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); shut(); } };
  b.onmousedown = e => { const o = e.target.closest("[data-u]"); e.preventDefault(); if (o) pick(o.dataset.u); };
}
const nudge = (x, kind) => dialog(t("ng." + kind), `<p class="sub">${t("ng." + kind + ".h", {who: x.owner_name || ""})}</p>` + F.area("note", t("f.note"), {req: kind === "escalate"}), {ok: t("send"), save: (v, k) => api(`tasks/${x.id}/nudge`, {...v, kind}, k), done: async () => { toast(t("ng.sent")); await refresh(); }});
const copyLink = x => { const u = location.href.split("#")[0] + "#/task/" + x.id; (navigator.clipboard ? navigator.clipboard.writeText(u) : Promise.reject()).then(() => toast(t("d.copied")), () => dialog(t("d.copy"), `<p class="key">${esc(u)}</p>`)); };
const inDay = (x, on) => change("myday", {task: x.id, on}, async () => { toast(t(on ? "md.added" : "md.removed")); await refresh(); });
function rowMenu(x, at){
  const e = can(x, "edit"), o = !["done", "cancelled"].includes(x.status);
  menu(at, [["open", t("d.open"), "wide"], x.moves.includes("done") && ["done", t("d.complete"), "check"], x.moves.length && ["status", t("st.change"), "doing"], o && x.kind !== "routine" && [x.in_day ? "unday" : "day", t(x.in_day ? "md.remove" : "md.add"), "today"], null, e && ["due", t("d.reschedule"), "calendar"], e && ["priority", t("f.priority"), "flag"], can(x, "assign") && !x.private && ["owner", t("d.assign"), "user"], null,
    can(x, "nudge") && ["update", t("ng.update"), "note"], can(x, "nudge") && ["reminder", t("ng.reminder"), "bell"], can(x, "nudge") && ["escalate", t("ng.escalate"), "flag"], can(x, "reopen") && ["reopen", t("d.reopen"), "repeat"], ["comment", t("d.comment"), "note"], ["copy", t("d.copy"), "link"], can(x, "cancel") && ["cancel", t("d.cancel"), "x"]].filter(v => v !== false && v !== 0),
    v => ({open: () => openTask(x.id), done: () => D.move(x, "done"), status: () => E.status(x, at), day: () => inDay(x, true), unday: () => inDay(x, false), due: () => E.due(x, at), priority: () => E.priority(x, at), owner: () => E.owner(x, at), update: () => nudge(x, "update"), reminder: () => nudge(x, "reminder"), escalate: () => nudge(x, "escalate"), reopen: () => act(x, "reopen"), comment: () => { openTask(x.id); focusComment = true; }, copy: () => copyLink(x), cancel: () => D.move(x, "cancelled")})[v](), x.code);
}

/* ---------------------------------------------------------------- the columns */
const tick = x => { const d = x.status === "done"; return `<button class="cir s-${x.status}" data-act="done1" data-id="${x.id}" ${(d ? can(x, "reopen") : x.moves.includes("done")) || canSt(x) ? "" : "disabled"} aria-label="${esc(t(d ? "d.reopen" : "d.complete") + ": " + x.title)}">${ic(x.status)}</button>`; };
const cnt = (i, n, l) => n ? `<span class="cn" title="${esc(l)}">${ic(i)}<span class="num">${n}</span><span class="vis">${esc(l)}</span></span>` : "";
const badges = x => cnt("sub", x.subtasks && `${x.subtasks_done}/${x.subtasks}`, t("d.subtasks")) + cnt("check", x.checks && `${x.checks_done}/${x.checks}`, t("d.checklist")) + cnt("note", x.comments_n, t("d.comments")) + cnt("clip", x.files_n, t("d.files")) + (x.repeat ? cnt("repeat", " ", t("f.repeat")) : "") + (x.private ? cnt("lock", " ", t("t.private")) : x.restricted ? cnt("lock", " ", t("t.restricted")) : "");
const day2 = v => v ? when(v) : "";
const C = {
  title: {l: "f.title", w: 360, s: "title"}, status: {l: "f.status", w: 132, s: "status", e: 1, h: x => `<span class="stx s-${x.status}">${ic(x.status)}<span>${t("st." + x.status)}</span></span>`},
  priority: {l: "f.priority", w: 104, s: "priority", e: 1, h: x => prTag(x.priority)}, owner: {l: "f.owner", w: 140, s: "owner", e: 1, h: x => x.owner_name ? esc(x.owner_name) : `<span class="mut">${t("f.noowner")}</span>`},
  due: {l: "f.due", w: 128, s: "due", e: 1, h: x => x.due_at ? `<span class="${x.overdue ? "red" : ""}">${when(x.due_at)}</span>` : ""}, start: {l: "f.start", w: 104, s: "start", e: 1, h: x => day2(x.start_on)},
  project: {l: "f.project", w: 160, s: "project", e: 1, h: x => esc(x.project || "")}, phase: {l: "f.phase", w: 120, s: "phase", e: 1, h: x => esc(x.phase || "")}, place: {l: "f.short", w: 140, s: "place", h: x => esc(x.context || "")}, team: {l: "f.team", w: 130, s: "team", h: x => esc(x.team || "")},
  labels: {l: "f.labels", w: 140, e: 1, h: x => x.labels.map(l => `<span class="lb">${esc(l)}</span>`).join("")}, original: {l: "f.original", w: 128, s: "original", h: x => day2(x.original_due)}, late: {l: "f.late", w: 96, r: 1, h: x => x.days_late_original ? `<span class="red">${x.days_late_original}</span>` : ""},
  changes: {l: "f.changes", w: 96, r: 1, h: x => x.due_changes || ""}, delegated: {l: "f.delegated", w: 128, s: "delegated", h: x => day2(x.delegated_at)}, by: {l: "f.by", w: 140, h: x => esc(x.delegated_name || "")}, accepted: {l: "f.accepted", w: 128, h: x => day2(x.owner_accepted_at)},
  waiting: {l: "f.waiting", w: 220, h: x => ["waiting", "blocked"].includes(x.status) ? esc([x.waiting_on, x.waiting_reason].filter(Boolean).join(": ")) : ""}, evidence: {l: "f.evidence", w: 96, r: 1, h: x => x.files_n || ""}, approval: {l: "f.approval", w: 128, h: x => x.needs_approval ? t(x.approved_at ? "ap.yes" : x.status === "review" ? "ap.now" : "ap.later") : ""},
  activity: {l: "f.activity", w: 128, s: "updated", h: x => day2(x.activity_at)}, source: {l: "f.source", w: 104, s: "source", h: x => esc(x.source || "")}, created: {l: "f.created", w: 128, s: "created", h: x => day2(x.created_at)}, completed: {l: "f.completed", w: 128, s: "completed", h: x => day2(x.completed_at)}, code: {l: "f.code", w: 88, h: x => esc(x.code)},
};
const DEF = {
  mine: {cols: ["title", "status", "priority", "due", "project", "place", "activity"], group: "due"}, assigned: {cols: ["title", "owner", "status", "priority", "due", "original", "late", "changes", "activity", "waiting", "evidence", "approval"], group: "due"},
  team: {cols: ["title", "status", "owner", "priority", "due", "team", "project"], group: "due"}, project: {cols: ["title", "status", "owner", "priority", "start", "due", "labels"], group: "phase"},
};
const GROUPS = {mine: ["none", "due", "project", "status", "priority", "team", "place", "phase", "source"], assigned: ["none", "due", "owner", "status", "priority", "project", "place", "team"], team: ["none", "due", "owner", "status", "priority", "project", "place", "team", "source"], project: ["none", "phase", "due", "owner", "status", "priority", "team"]};
const G = k => { const d = DEF[k], p = pref("grid." + k); return {mode: "list", sort: "", w: {}, ...d, ...p, cols: ["title", ...((p.cols || d.cols).filter(c => C[c] && c !== "title"))]}; };
const setG = (k, patch) => { setPref("grid." + k, {...pref("grid." + k), ...patch}); draw(true); };

/* ---------------------------------------------------------------- groups */
function bucket(x){
  if (["done", "cancelled"].includes(x.status)) return "done"; if (!x.due_at) return "none"; if (x.overdue) return "overdue";
  const d = dayKey(new Date(x.due_at)), sun = dayPlus(6 - wd()), sun2 = dayPlus(13 - wd());
  return d === dayPlus(0) ? "today" : d === dayPlus(1) ? "tomorrow" : d <= sun ? "week" : d <= sun2 ? "nextweek" : "later";
}
const DUE = ["overdue", "today", "tomorrow", "week", "nextweek", "later", "none", "done"];
const GV = {   // the group of a task: [key, name]
  due: x => { const b = bucket(x); return [b, t("due." + b)]; }, project: x => [x.project_id || "", x.project || t("g.noproject")], status: x => [x.status, t("st." + x.status)], priority: x => [x.priority, t("pr." + x.priority)], owner: x => [x.owner || "", x.owner_name || t("f.noowner")],
  team: x => [x.team_id || "", x.team || t("t.private")], place: x => [x.context_id || "", x.context || t("t.private")], phase: x => [x.phase_id || "", x.phase || t("pj.nophase")], source: x => [x.source || "", x.source || t("g.nosource")], none: () => ["", ""],
};
function grouped(l, g){
  const m = new Map(); for (const x of l) { const [k, n] = GV[g](x); if (!m.has(k)) m.set(k, {k, n, items: []}); m.get(k).items.push(x); }
  const o = [...m.values()]; return g === "due" ? o.sort((a, b) => DUE.indexOf(a.k) - DUE.indexOf(b.k)) : o;
}
const folded = k => (pref("ui").fold || {})[k];
const fold = (k, v) => setUi("fold", {...pref("ui").fold, [k]: v ? 1 : 0});

/* ---------------------------------------------------------------- a list: its state on this screen */
const L = {key: "", items: [], total: 0, sel: new Set(), open: new Map(), last: null, base: {}, opt: {}};
async function listView(key, title, base, o = {}){
  if (L.key !== key + (route.id || "")) { L.key = key + (route.id || ""); L.sel.clear(); L.open.clear(); L.extra = 0; L.done = null; }
  const g = G(key), f = filt(), mode = o.mode || g.mode, b = {...base, ...f}; L.base = b; L.opt = {key, ...o}; delete b.tab;
  let sort = g.sort, body;
  if (mode === "calendar") body = await calendar(b);
  else if (mode === "board") body = await board(key, b, o);
  else {
    const gs = {due: "due", none: ""}[g.group] ?? g.group; sort = [gs, g.sort && g.sort !== gs ? g.sort : "", gs === "due" ? "" : "due"].filter(Boolean).join(",");
    const n = 100 + (L.extra || 0), r = await api("tasks?" + qs({...b, sort, limit: Math.min(n, 500)}));
    L.items = r.items; L.total = r.total; for (const id of [...L.sel]) if (!r.items.some(x => x.id === id)) L.sel.delete(id);
    await Promise.all([...L.open.keys()].map(async id => { try { L.open.set(id, (await api("tasks?" + qs({parent: id, limit: 100}))).items); } catch (e) { L.open.delete(id); } }));
    if (g.group === "due" && g.sort) resort(L.items, g.sort);
    if (o.done && L.done) L.done = (await api("tasks?" + qs({...b, ...o.done, sort: "-completed", limit: 50}))).items;
    body = (phone() ? phoneList(g, o) : grid(key, g, o)) + (r.total > r.items.length ? `<div class="moreb"><span class="sub">${t("list.shown", {n: r.items.length, total: r.total})}</span>${r.items.length < 500 ? `<button class="btn sm" data-act="more-rows">${t("list.more")}</button>` : ""}</div>` : "");
  }
  return head(title, o.right || "", "") + (o.top || "") + await toolbar(key, g, mode, o) + (o.quick === false || mode === "calendar" ? "" : quick(o)) + (mode === "list" && !L.items.length && !(o.done && L.done) ? empty(Object.keys(f).filter(k => k !== "scope" && k !== "deleg").length ? t("list.empty") : o.none || t("list.empty"), o.noneh || "", Object.keys(f).length ? `<button class="btn" data-act="clear">${t("filters.clear")}</button>` : "") + (o.done ? doneToggle(o) : "") : body) + (mode === "list" ? bulkBar() : "");
}
const RANK = {priority: x => PR.indexOf(x.priority), status: x => ["new", "doing", "waiting", "blocked", "review", "done", "cancelled"].indexOf(x.status), title: x => x.title.toLowerCase(), owner: x => (x.owner_name || "\uffff").toLowerCase(), due: x => x.due_at || "9", project: x => (x.project || "\uffff").toLowerCase(), updated: x => x.activity_at || "", start: x => x.start_on || "9", original: x => x.original_due || "9", created: x => x.created_at, place: x => x.context || "", team: x => x.team || "", phase: x => x.phase || "\uffff", source: x => x.source || "\uffff", delegated: x => x.delegated_at || "", completed: x => x.completed_at || "9"};
function resort(l, sort){ const ks = sort.split(",").map(s => [s.replace("-", ""), s[0] === "-" ? -1 : 1]); l.sort((a, b) => { for (const [k, d] of ks) { const x = RANK[k](a), y = RANK[k](b); if (x !== y) return (x > y ? 1 : -1) * d; } return 0; }); }

async function toolbar(key, g, mode, o){
  const nv = pref("views." + key), views = nv.list || [], extra = o.modes || ["list", "board", "calendar"];
  return `<div class="bar"><div class="seg sm" role="group" aria-label="${t("view")}">${extra.map(m => `<button data-act="gmode" data-v="${m}" aria-pressed="${mode === m}">${t("view." + m)}</button>`).join("")}</div>
    ${mode === "calendar" ? "" : `<button class="tb" data-act="ggroup" aria-haspopup="menu">${t("g.by")}: <b>${t("g." + (mode === "board" ? boardBy(key) : g.group))}</b>${ic("down")}</button>`}
    ${mode === "list" && !phone() ? `<button class="tb" data-act="gcols" aria-haspopup="dialog">${ic("cols")}${t("g.cols")}</button><button class="tb" data-act="dens">${t(ui("dens", 0) ? "g.comfortable" : "g.compact")}</button>` : ""}
    <button class="tb" data-act="gviews" aria-haspopup="menu">${ic("star")}${t("vw.title")}${views.length ? ` (${views.length})` : ""}</button>${o.export === false ? "" : `<a class="tb" href="api/export?${esc(qs(L.base))}" download>${t("export")}</a>`}${await filterBar(o)}</div>`;
}
const boardBy = k => { const b = pref("grid." + k).board || (k === "project" ? "phase" : "status"); return b; };

/* ---------------------------------------------------------------- the grid */
function cell(x, c){ const d = C[c], ed = d.e && (c === "status" ? x.moves.length || canSt(x) : c === "owner" ? can(x, "assign") && !x.private : can(x, "edit")), v = String(d.h(x) ?? ""); return `<td tabindex="-1" data-c="${c}" class="${d.r ? "r" : ""}${ed ? " ed" : ""}"${ed ? ' aria-haspopup="menu"' : ""}><div class="cl" title="${esc(v.replace(/<[^>]*>/g, ""))}">${v || (ed ? '<span class="mut">–</span>' : "")}</div></td>`; }
function gridRow(x, g, depth = 0){
  shown[x.id] = x; const s = L.sel.has(x.id), op = L.open.has(x.id), fin = ["done", "cancelled"].includes(x.status);
  return `<tr data-row="${x.id}" class="${s ? "on " : ""}${fin ? "fin " : ""}${route.q.task == x.id ? "cur" : ""}" aria-selected="${s}"><td class="ck1 fz" tabindex="-1" data-c="sel"><input type="checkbox" tabindex="-1" data-sel="${x.id}" ${s ? "checked" : ""} aria-label="${esc(t("g.select") + ": " + x.title)}"></td>
    <td class="ti fz2" tabindex="-1" data-c="title"><div class="tiw" style="padding-left:${depth * 26}px">${x.subtasks && !depth ? `<button class="ex${op ? " op" : ""}" tabindex="-1" data-act="expand" data-id="${x.id}" aria-expanded="${op}" aria-label="${esc(t("d.subtasks") + ": " + x.title)}">${ic("caret")}</button>` : '<span class="ex0"></span>'}${tick(x)}<button class="tt" tabindex="-1" data-act="open" data-task="${x.id}" title="${esc(x.title)}">${esc(x.title)}</button><span class="bd">${badges(x)}</span><button class="ib sm rowm" tabindex="-1" data-act="rowmenu" data-id="${x.id}" aria-label="${esc(t("d.more") + ": " + x.title)}">${ic("more")}</button></div></td>${g.cols.slice(1).map(c => cell(x, c)).join("")}<td class="sp"></td></tr>` + (op ? (L.open.get(x.id) || []).map(y => gridRow(y, g, 1)).join("") : "");
}
function grid(key, g, o){
  const W2 = c => Math.max(60, g.w[c] || C[c].w), sorts = g.sort.split(",").filter(Boolean), n = g.cols.length + 2, all = L.items.length && L.items.every(x => L.sel.has(x.id));
  const th = c => { const s = C[c].s, i = sorts.findIndex(v => v.replace("-", "") === s), desc = i >= 0 && sorts[i][0] === "-"; return `<th scope="col" data-col1="${c}" ${c === "title" ? 'class="fz2"' : 'draggable="true"'} aria-sort="${i < 0 ? "none" : desc ? "descending" : "ascending"}">${s ? `<button data-act="gsort" data-v="${s}" title="${t("g.sort.h")}">${t(C[c].l)}${i >= 0 ? `<i>${desc ? "↓" : "↑"}${sorts.length > 1 ? i + 1 : ""}</i>` : ""}</button>` : `<span>${t(C[c].l)}</span>`}<span class="rz" data-rz="${c}"></span></th>`; };
  const sec = (name, k, l, cls = "") => { const id = `${key}.${g.group}.${k}`, f = folded(id); return `<tr class="gr ${cls}"><td colspan="${n}"><div><button data-act="gfold" data-v="${esc(id)}" aria-expanded="${!f}">${ic("caret")}<b class="${k === "overdue" ? "red" : ""}">${esc(name)}</b><span class="num sub">${l.length}</span></button></div></td></tr>` + (f ? "" : l.map(x => gridRow(x, g)).join("")); };
  const body = g.group === "none" ? L.items.map(x => gridRow(x, g)).join("") : grouped(L.items, g.group).map(s => sec(s.n, s.k, s.items)).join("");
  return `<div class="gw${ui("dens", 0) ? " compact" : ""}" data-scroll="${key}"><table class="grid" role="grid" aria-multiselectable="true" aria-rowcount="${L.total}" style="width:${44 + g.cols.reduce((a, c) => a + W2(c), 0)}px"><colgroup><col style="width:44px">${g.cols.map(c => `<col data-cw="${c}" style="width:${W2(c)}px">`).join("")}<col></colgroup>
    <thead><tr><th class="ck1 fz"><input type="checkbox" data-selall ${all ? "checked" : ""} aria-label="${t("g.selectall")}"></th>${g.cols.map(th).join("")}<th class="sp"></th></tr></thead><tbody>${body}${o.done ? `<tr class="gr"><td colspan="${n}"><div>${doneBtn()}</div></td></tr>${L.done ? L.done.map(x => gridRow(x, g)).join("") : ""}` : ""}</tbody></table></div>`;
}
const doneBtn = () => `<button data-act="gdone" aria-expanded="${!!L.done}">${ic("caret")}<b>${t("due.done")}</b></button>`;
const doneToggle = () => `<div class="gr1">${doneBtn()}</div>${L.done ? rows(L.done) : ""}`;
function phoneList(g, o){
  const sec = s => { const id = `${o.key || L.opt.key}.${g.group}.${s.k}`, f = folded(id); return `<section class="grp"><div class="gr1"><button data-act="gfold" data-v="${esc(id)}" aria-expanded="${!f}">${ic("caret")}<b class="${s.k === "overdue" ? "red" : ""}">${esc(s.n)}</b><span class="num sub">${s.items.length}</span></button></div>${f ? "" : rows(s.items, {owner: false, who: L.opt.key !== "mine"})}</section>`; };
  return (g.group === "none" ? rows(L.items, {owner: false}) : grouped(L.items, g.group).map(sec).join("")) + (o.done ? doneToggle() : "");
}
/* selection and what is done with it */
function bulkBar(){
  if (!L.sel.size) return "";
  return `<div class="bulk" role="toolbar" aria-label="${t("bl.title")}"><b class="num">${t("bl.n", {n: L.sel.size})}</b>${[["status", "f.status"], ["priority", "f.priority"], ["due", "f.due"], ["owner", "f.owner"], ["project", "f.project"]].map(([k, l]) => `<button class="tb" data-act="bulk" data-v="${k}" aria-haspopup="menu">${t(l)}${ic("down")}</button>`).join("")}<button class="tb" data-act="unsel">${t("bl.clear")}</button></div>`;
}
async function bulk(k, at){
  const xs = [...L.sel].map(id => shown[id]).filter(Boolean);
  const send = async (change1, more = {}, title = "") => { const r = await change("bulk", {items: xs.map(x => ({id: x.id, version: x.version})), change: change1, ...more}, async r => { L.sel = new Set(r.refused.map(x => x.id)); await refresh(); }); if (!r) return;
    if (r.refused.length) dialog(t("bl.part", {n: r.done.length, m: r.refused.length}), `<div class="box">${r.refused.map(y => `<div class="hand"><b>${esc((shown[y.id] || {}).title || y.id)}</b><br><span class="sub">${esc(W["err." + y.code] || y.error)}</span></div>`).join("")}</div>`); else toast(t("bl.done", {n: r.done.length})); };
  if (k === "status") menu(at, ["new", "doing", "waiting", "blocked", "review", "done", "cancelled"].map(s => [s, t("st." + s), stIcon(s)]), s => ["waiting", "blocked", "cancelled"].includes(s) ? dialog(t("st." + s), F.area("reason", t("f.reason"), {req: 1}) + (s === "waiting" ? F.input("waiting_text", t("d.waiting.who"), {req: 1}) : ""), {ok: t("save"), save: async v => { await send({status: s}, v); }, done: () => {}}) : send({status: s}));
  if (k === "priority") menu(at, PR.map(p => [p, t("pr." + p)]), p => send({priority: p}));
  if (k === "due") datePop(at, null, true, v => send({due_at: v}), false);
  if (k === "project") menu(at, [[null, t("none")], ...(await api("projects").catch(() => [])).map(p => [p.id, p.name])], v => send({project_id: v}));
  if (k === "owner") { const teams = [...new Set(xs.map(x => x.team_id).filter(Boolean))], ls = await Promise.all(teams.map(i => api("people?team=" + i).catch(() => []))), all = new Map(ls.flat().map(p => [p.username, p.name])); all.size ? menu(at, [...all], v => send({owner: v})) : toast(t("bl.noone")); }
}

/* ---------------------------------------------------------------- one line to add a task: Enter saves and waits for the next one */
let fails = (() => { try { return JSON.parse(sessionStorage.getItem("work.fails") || "[]"); } catch (e) { return []; } })(), pending = 0;
const keepFails = () => { try { sessionStorage.setItem("work.fails", JSON.stringify(fails)); } catch (e) {} };
const Q = {where: "", owner: "", due: "", priority: "normal"};
function quick(o = {}){
  if (!me.member) return "";
  const pj = o.project, teams = pj ? me.all_teams.filter(u => u.kind !== "location" || pj.teams.some(p => p.id === u.id)).filter(u => pj.teams.some(p => p.id === u.id || p.id === u.place_id)) : me.teams.filter(u => u.work), fix = pj || o.team;
  if (pj && !pj.can_manage) return ""; if (fix && !teams.length) return "";
  if (o.where !== undefined && Q.key !== L.key) { Q.key = L.key; Q.where = o.where; Q.owner = ""; Q.due = ""; } if (fix && !teams.some(u => u.id == Q.where)) Q.where = teams[0].id;
  return `<form class="qa" data-qa><span class="s-new">${ic("plus")}</span><input name="title" data-keep="qa" maxlength="200" autocomplete="off" placeholder="${t("qa.ph")}" aria-label="${t("qa.ph")}" enterkeyhint="done">
    <select name="where" data-q="where" aria-label="${t("f.team")}">${fix ? "" : opt("", t("t.private"), Q.where)}${teamOpts(teams, Q.where)}</select>${Q.where ? `<select name="owner" data-q="owner" aria-label="${t("f.owner")}">${opt("", t("f.me"))}${(Q.people || []).filter(p => p.username !== me.username).map(p => opt(p.username, p.name, Q.owner)).join("")}</select>` : ""}
    <button type="button" class="tb" data-act="qdue">${ic("calendar")}${Q.due ? when(Q.due) : t("f.due")}</button><button class="btn pri sm">${t("add")}</button></form>${fails.length ? `<div class="qf" role="alert">${fails.map((x, i) => `<div><b>${esc(x.body.title)}</b> <span>${esc(x.err)}</span><button class="link" data-act="qretry" data-id="${i}">${t("retry")}</button><button class="link" data-act="qdrop" data-id="${i}">${t("dr.reject")}</button></div>`).join("")}</div>` : ""}`;
}
async function quickPeople(){ Q.people = Q.where ? await api("people?team=" + Q.where).catch(() => []) : []; if (!Q.people.some(p => p.username === Q.owner)) Q.owner = ""; }
async function quickSave(body, key){
  pending++; try { const r = await api("tasks", body, key); if (route.view === "today") await api("myday", {task: r.id, on: true}); shown[r.id] = r; }
  catch (e) { if (e.code !== "signed_out") { fails.push({body, key, err: e.message}); keepFails(); } }
  pending--; if (!pending) await refresh();
}
document.addEventListener("submit", e => { const f = e.target.closest("[data-qa]"); if (!f) return; e.preventDefault(); const i = f.elements.title, v = i.value.trim(); if (!v) return i.focus();
  const b = {title: v, ...(Q.where ? {team_id: +Q.where, owner: Q.owner || me.username} : {private: true}), ...(Q.due ? {due_at: Q.due} : {}), ...(L.opt.project && route.view === "projects" ? {project_id: L.opt.project.id} : {})};
  if (Q.where && Q.owner && !Q.due) { b.due_at = null; toast(t("qa.due")); $("[data-act=qdue]", f).focus(); return; }
  i.value = ""; i.focus(); quickSave(b, newKey()); });
document.addEventListener("change", async e => { const s = e.target.closest("[data-q]"); if (s) { Q[s.dataset.q] = s.value; if (s.dataset.q === "where") await quickPeople(); draw(true); } });
document.addEventListener("keydown", e => { if (e.key === "Escape" && e.target.closest && e.target.closest("[data-qa]")) { e.stopImmediatePropagation(); e.target.closest("[data-qa]").reset(); e.target.blur(); } }, true);

/* ---------------------------------------------------------------- the board: columns by status, phase, priority, person or date */
async function board(key, b, o){
  const by = boardBy(key), op = {...b}; if (!op.status) { delete op.status; op.status = "open"; } if (b.scope === "completed") op.status = "";
  const [a, d] = await Promise.all([api("tasks?" + qs({...op, sort: "due", limit: 300})), by === "status" && !b.status && b.scope !== "completed" ? api("tasks?" + qs({...b, ...(b.scope && b.scope !== "delegated" ? {scope: "completed"} : {status: "done"}), ...(b.deleg ? {deleg: "done"} : {}), sort: "-completed", limit: 15})) : {items: []}]);
  const l = [...a.items, ...d.items]; L.items = l; L.total = a.total;
  let cols = by === "status" ? ["new", "doing", "waiting", "blocked", "review", "done"].map(s => [s, t("st." + s), stIcon(s)]) : by === "priority" ? PR.map(p => [p, t("pr." + p)]) : by === "due" ? DUE.slice(0, 7).map(k => [k, t("due." + k)]) : by === "phase" && o.project ? [...o.project.phases.map(h => [h.id, h.name]), ["", t("pj.nophase")]] : grouped(l, by).map(s => [s.k, s.n]);
  if (!cols.length) return empty(o.none || t("list.empty"));
  return `<div class="board" tabindex="-1" data-scroll="${key}b">${cols.map(([k, n, i]) => { const xs = l.filter(x => String(GV[by](x)[0]) === String(k)); return `<section class="bcol" data-col="${esc(k)}" data-f="${by}" aria-label="${esc(n)}"><h3>${i || ""}${esc(n)}<span class="c num">${xs.length}</span></h3>${xs.map(card).join("")}</section>`; }).join("")}</div>${a.total > a.items.length ? `<p class="sub">${t("list.shown", {n: a.items.length, total: a.total})}</p>` : ""}`;
}
function card(x){ shown[x.id] = x; const fin = x.status === "done"; return `<div class="bc${route.q.task == x.id ? " cur" : ""}" data-card="${x.id}" ${x.moves.length || can(x, "edit") ? 'draggable="true"' : ""}>${tick(x)}<div class="main"><button class="tt" data-act="open" data-task="${x.id}">${esc(x.title)}</button>${prio(x)}${x.labels.length ? `<div>${x.labels.map(l => `<span class="lb">${esc(l)}</span>`).join("")}</div>` : ""}<div class="mt"><span>${esc(x.owner_name || t("f.noowner"))}</span>${x.due_at && !fin ? `<span class="${x.overdue ? "red" : ""}">${when(x.due_at)}</span>` : ""}${badges(x)}</div></div><button class="ib sm" data-act="rowmenu" data-id="${x.id}" aria-label="${esc(t("d.more") + ": " + x.title)}">${ic("more")}</button></div>`; }
const DUEDAY = {today: () => dayPlus(0), tomorrow: () => dayPlus(1), week: () => dayPlus(6 - wd()), nextweek: nextMon, later: () => dayPlus(21), none: () => null};
const fits = (x, f, v) => f === "status" ? x.moves.includes(v) : f === "due" ? can(x, "edit") && v in DUEDAY && bucket(x) !== v : f === "owner" ? can(x, "assign") && v && x.owner !== v : ["priority", "phase", "project"].includes(f) && can(x, "edit") && String(GV[f](x)[0]) !== String(v);
function dropOn(x, f, v){ if (f === "status") return D.move(x, v); return setF(x, {[{due: "due_at", phase: "phase_id", project: "project_id"}[f] || f]: f === "due" ? DUEDAY[v]() : ["phase", "project"].includes(f) ? (v ? +v : null) : v}); }
let dragId = null;
document.addEventListener("dragstart", e => { const c = e.target.closest && e.target.closest("[data-card]"); if (c) { dragId = c.dataset.card; e.dataTransfer.setData("text/plain", dragId); e.dataTransfer.effectAllowed = "move"; } });
document.addEventListener("dragover", e => { const c = e.target.closest("[data-col]"), x = shown[dragId]; $$(".over").forEach(o => o !== c && o.classList.remove("over")); if (c && x && fits(x, c.dataset.f, c.dataset.col)) { e.preventDefault(); c.classList.add("over"); } });
document.addEventListener("drop", e => { const c = e.target.closest("[data-col]"), x = shown[dragId]; $$(".over").forEach(o => o.classList.remove("over")); if (c && x) { e.preventDefault(); dropOn(x, c.dataset.f, c.dataset.col); } });
document.addEventListener("dragend", () => { dragId = null; $$(".over").forEach(o => o.classList.remove("over")); });

/* ---------------------------------------------------------------- the calendar: the deadlines of a month */
async function calendar(b){
  const m = /^\d{4}-\d\d$/.test(route.q.month || "") ? route.q.month : dayPlus(0).slice(0, 7), [y, mo] = m.split("-").map(Number), first = new Date(Date.UTC(y, mo - 1, 1)), off = (first.getUTCDay() + 6) % 7, iso = d => d.toISOString().slice(0, 10);
  const start = new Date(first - off * 864e5), weeks = Math.ceil((off + new Date(Date.UTC(y, mo, 0)).getUTCDate()) / 7), days = [...Array(weeks * 7)].map((_, i) => iso(new Date(+start + i * 864e5))), q = {...b}; delete q.month;
  const r = await api("tasks?" + qs({...q, due_from: days[0], due_to: days[days.length - 1], sort: "due", limit: 500})), by = {}; L.items = r.items; L.total = r.total;
  r.items.filter(x => x.status !== "cancelled").forEach(x => { shown[x.id] = x; (by[dayKey(new Date(x.due_at))] ||= []).push(x); });
  const nm = n => iso(new Date(Date.UTC(y, mo - 1 + n, 1))).slice(0, 7), name = `${LONG[lang][mo - 1]} ${y}`, td = dayPlus(0);
  const it = x => `<button class="ci p-${x.priority}${x.overdue ? " late" : ""}${x.status === "done" ? " fin" : ""}" data-act="open" data-task="${x.id}" ${can(x, "edit") ? `data-card="${x.id}" draggable="true"` : ""} title="${esc(x.title)}">${esc(x.title)}</button>`;
  const nav1 = `<div class="cnav"><button class="ib" data-act="month" data-v="${nm(-1)}" aria-label="${t("cal.prev")}">${ic("back")}</button><h2>${esc(name)}</h2><button class="ib" data-act="month" data-v="${nm(1)}" aria-label="${t("cal.next")}">${ic("caret")}</button><button class="btn sm" data-act="month" data-v="">${t("due.today")}</button></div>`;
  if (phone()) { const ds = days.filter(d => d.startsWith(m) && by[d]); return nav1 + (ds.length ? ds.map(d => group(dmy(d) + (d === td ? ", " + t("due.today").toLowerCase() : ""), by[d].length, rows(by[d], {owner: false}))).join("") : empty(t("cal.empty"))); }
  return nav1 + `<div class="cal" role="grid">${(lang === "sq" ? "Hën Mar Mër Enj Pre Sht Die" : "Mon Tue Wed Thu Fri Sat Sun").split(" ").map(d => `<div class="ch">${d}</div>`).join("")}${days.map(d => `<div class="cd${d.startsWith(m) ? "" : " out"}${d === td ? " now" : ""}" data-day1="${d}"><span class="num">${+d.slice(8)}</span>${(by[d] || []).slice(0, 5).map(it).join("")}${(by[d] || []).length > 5 ? `<button class="link" data-act="calday" data-v="${d}">${t("cal.more", {n: by[d].length - 5})}</button>` : ""}</div>`).join("")}</div>` + (r.total > r.items.length ? `<p class="sub">${t("list.shown", {n: r.items.length, total: r.total})}</p>` : "");
}
document.addEventListener("dragover", e => { const c = e.target.closest("[data-day1]"), x = shown[dragId]; if (c && x) { e.preventDefault(); c.classList.add("over"); } });
document.addEventListener("drop", e => { const c = e.target.closest("[data-day1]"), x = shown[dragId]; if (c && x && x.due_at && dayKey(new Date(x.due_at)) !== c.dataset.day1) { e.preventDefault(); setF(x, {due_at: c.dataset.day1 + "T" + localInput(x.due_at).slice(11)}); } });

/* ---------------------------------------------------------------- the screens */
let tally = {scope: {}, deleg: {}};
const tabs1 = (k, list, cur, name, n) => `<div class="tabs1" role="tablist">${list.map(v => `<button role="tab" data-act="gtab" data-k="${k}" data-v="${v}" aria-selected="${cur === v}">${t(name + v)}${n[v] ? `<span class="num${v === "overdue" ? " red" : ""}">${n[v]}</span>` : ""}</button>`).join("")}</div>`;
Object.assign(VIEWS, {
  async today(){
    const d = await api("myday"), mode = pref("grid.today").mode || "list", o = {owner: false, day: true}, name = longDay(d.day);
    const all = [...d.overdue, ...d.today]; L.key = "today"; L.items = all; L.opt = {key: "today"};
    const sec = (k, l, body) => { const id = "today." + k, f = folded(id) ?? (k === "done"); return l.length ? `<section class="grp"><div class="gr1"><button data-act="gfold" data-v="${id}" aria-expanded="${!f}">${ic("caret")}<b class="${k === "overdue" ? "red" : ""}">${t("md." + k)}</b><span class="num sub">${l.length}</span></button></div>${f ? "" : body || rows(l, o)}</section>` : ""; };
    const shift = d.shift.length ? sec("shift", d.shift, `<div class="box">${d.shift.map(s => `<div class="row"><span class="cir s-${s.status}">${ic(s.status)}</span><div class="main"><a class="tt" href="${href("shift", {place: s.place})}">${esc(s.title)}</a><div class="mt"><span>${esc(s.shift)}</span><span class="${s.overdue ? "red" : ""}">${t("sh.until", {when: when(s.due_at)})}</span><span>${s.checks_done}/${s.checks}</span></div></div></div>`).join("")}</div>`) : "";
    const body = mode === "board" ? `<div class="board" data-scroll="todayb">${["new", "doing", "waiting", "blocked", "review", "done"].map(s => { const xs = s === "done" ? d.done : all.filter(x => x.status === s); return `<section class="bcol" data-col="${s}" data-f="status" aria-label="${t("st." + s)}"><h3>${stIcon(s)}${t("st." + s)}<span class="c num">${xs.length}</span></h3>${xs.map(card).join("")}</section>`; }).join("")}</div>`
      : sec("overdue", d.overdue) + (d.today.length ? sec("today", d.today, `<div class="box" data-order>${d.today.map(x => row(x, o)).join("")}</div>`) : d.overdue.length ? "" : empty(t("md.empty"), t("md.empty.h"))) + shift + sec("suggestions", d.suggestions, rows(d.suggestions, {...o, why: true})) + sec("done", d.done);
    return head(t("nav.today"), `<div class="seg sm" role="group">${["list", "board"].map(m => `<button data-act="gmode" data-v="${m}" aria-pressed="${mode === m}">${t("view." + m)}</button>`).join("")}</div>`) + `<p class="sub daten">${esc(name[0].toUpperCase() + name.slice(1))}</p>` + quick({where: ""}) + `<div class="${mode === "board" ? "" : "narrow"}">${body}</div>`;
  },
  mine(){
    const s = route.q.scope || "active";
    return listView("mine", t("nav.mine"), {scope: s, top: s === "active" ? "1" : ""}, {top: tabs1("scope", ["active", "private", "assigned", "waiting", "overdue", "upcoming", "following", "email", "completed"], s, "sc.", tally.scope), where: "", none: t("mine.empty"), noneh: t(s === "email" ? "sc.email.h" : "mine.empty.h"), done: s === "active" ? {scope: "completed", top: ""} : null, export: false});
  },
  assigned(){
    const s = route.q.deleg || "open";
    return listView("assigned", t("nav.assigned"), {scope: "delegated", deleg: s}, {top: tabs1("deleg", ["open", "awaiting", "accepted", "doing", "waiting", "blocked", "overdue", "review", "noreply", "done", "reopened"], s, "dg.", tally.deleg), team: true, where: (me.teams.find(u => u.work && me.lead_of.includes(u.id)) || {}).id || "", none: t("as.empty"), noneh: t("as.empty.h"), export: false});
  },
  calendar: () => listView("mine", t("nav.calendar"), {scope: route.q.status ? "" : "active", owner: route.q.owner || "me"}, {mode: "calendar", modes: [], quick: false, export: false}),
  async team(){
    const f = filt(), wk = f.run ? {} : {work: 1}, any = f.status || f.run || f.due || f.late_answer || f.blocked || f.q, u = f.place && me.all_teams.find(x => x.id == f.place);
    if (u && ui("lastPlace") !== u.id) setUi("lastPlace", u.id);
    return listView("team", f.q ? t("search.for", {q: f.q}) : u ? unitName(u) : t("nav.team"), {...wk, status: any ? f.status : "open"}, {full: true, where: f.place && me.teams.some(x => x.id == f.place && x.work) ? f.place : "", none: t("list.empty")});
  },
  async places(){
    const s = me.can_summary ? await api("summary?days=7").catch(() => null) : null, load = {};
    for (const x of (s && s.load) || []) { const p = load[x.place] ||= {open: 0, late: 0, blocked: 0}; p.open += x.open; p.late += x.late; p.blocked += x.blocked; }
    const l = me.can_summary ? me.all_teams.filter(u => u.kind !== "team" && me.teams.some(x => x.id === u.id)) : me.places;
    return head(t("nav.places")) + (l.length ? `<div class="box tbl"><table class="stack"><thead><tr><th>${t("f.short")}</th><th>${t("ad.kind")}</th><th class="r">${t("sm.open")}</th><th class="r">${t("sm.overdue")}</th><th class="r">${t("sm.blocked")}</th></tr></thead><tbody>${l.map(u => { const n = load[u.name]; return `<tr><td><a href="${href("team", {place: u.id})}">${esc(u.name)}</a></td><td data-l="${t("ad.kind")}">${t("uk." + u.kind)}</td>${["open", "late", "blocked"].map((k, i) => `<td class="r${k === "late" && n && n[k] ? " red" : ""}" data-l="${t(["sm.open", "sm.overdue", "sm.blocked"][i])}">${s ? (n ? n[k] : 0) : "–"}</td>`).join("")}</tr>`; }).join("")}</tbody></table></div>` : empty(t("no.member"), ""));
  },
  async projects(){
    if (route.id) return projectView();
    const l = await api("projects"), pins = (me.prefs.pins || []).map(p => p.id);
    return head(t("nav.projects"), me.lead_of.length ? `<button class="btn pri" data-act="new-project">${t("new.project")}</button>` : "") + (l.length ? `<div class="pgrid">${l.map(p => `<div class="card pc"><div class="pct"><a href="${href("projects", {}, p.id)}"><h2>${esc(p.name)}</h2></a><button class="ib sm${pins.includes(p.id) ? " on" : ""}" data-act="pin" data-id="${p.id}" data-name="${esc(p.name)}" aria-pressed="${pins.includes(p.id)}" aria-label="${esc(t("pj.pin") + ": " + p.name)}">${ic("star")}</button></div><p class="sub">${esc(p.owner_name)}${p.due_on ? ", " + t("sh.until", {when: when(p.due_on)}) : ""}${p.restricted ? " · " + t("t.restricted") : ""}</p>${progress(p)}</div>`).join("")}</div>` : empty(t("pj.empty"), me.lead_of.length ? t("pj.empty.h") : t(me.admin ? "no.lead.admin" : "no.lead.pj"), !me.lead_of.length && me.admin ? `<a class="btn pri" href="#/admin">${t("nav.admin")}</a>` : "")) + (l.length && !me.lead_of.length ? `<p class="sub" style="margin-top:12px">${t(me.admin ? "no.lead.admin" : "no.lead.pj")}${me.admin ? ` <a href="#/admin">${t("nav.admin")}</a>` : ""}</p>` : "");
  },
  async inbox(){
    const cat = route.q.cat || "", f = {cat: ["archived", "unread"].includes(cat) ? "" : cat, archived: cat === "archived" ? 1 : "", unread: cat === "unread" ? 1 : ""}, n = await api("notifications?" + qs(f)), days = new Map();
    unread = n.unread; badge(); inboxItems = n.items; n.items.forEach(x => { const k = dayKey(new Date(x.at)); (days.get(k) || days.set(k, []).get(k)).push(x); });
    const one = (x, i) => `<div class="in${x.read_at ? "" : " un"}" data-in="${x.id}"><button class="inm" data-act="in-open" data-id="${x.id}" ${x.hidden ? "disabled" : ""}><span class="dot">${x.read_at ? "" : ic("dot")}<span class="vis">${x.read_at ? "" : t("nt.unread")}</span></span><span class="ib2"><b>${x.hidden ? t("nt.hidden") : esc(x.title)}</b><span class="sub">${x.hidden ? "" : `${x.actor ? esc(x.actor) + ": " : ""}${t("nt." + x.kind)}${x.ids.length > 1 ? ` (${x.ids.length})` : ""}`}</span></span><span class="sub tm">${when(x.at).replace(/^(sot|today) /, "")}</span></button>
      <button class="ib sm" data-act="in-do" data-v="${x.read_at ? "unread" : "read"}" data-id="${x.id}" aria-label="${t(x.read_at ? "nt.mark.unread" : "nt.mark.read")}" title="${t(x.read_at ? "nt.mark.unread" : "nt.mark.read")}">${ic(x.read_at ? "dot" : "check")}</button>${cat === "archived" ? `<button class="ib sm" data-act="in-do" data-v="restore" data-id="${x.id}" aria-label="${t("nt.restore")}" title="${t("nt.restore")}">${ic("inbox")}</button>` : `<button class="ib sm" data-act="in-snooze" data-id="${x.id}" aria-label="${t("nt.snooze")}" title="${t("nt.snooze")}">${ic("clock")}</button><button class="ib sm" data-act="in-do" data-v="archive" data-id="${x.id}" aria-label="${t("nt.archive")}" title="${t("nt.archive")}">${ic("archive")}</button>`}</div>`;
    const cats = ["", "unread", "assigned", "mentions", "comments", "approvals", "updates", "deadlines", "reminders", "escalations", "archived"];
    return head(t("nav.inbox"), `<button class="btn" data-act="in-all" ${n.unread ? "" : "disabled"}>${t("nt.read")}</button><button class="btn" data-act="in-prefs">${t("nt.prefs")}</button>`) + `<div class="tabs1" role="tablist">${cats.map(c => `<button role="tab" data-act="gtab" data-k="cat" data-v="${c}" aria-selected="${cat === c}">${t("nc." + (c || "all"))}${(c === "" || c === "unread" ? n.unread : n.by[c]) ? `<span class="num">${c === "" || c === "unread" ? n.unread : n.by[c]}</span>` : ""}</button>`).join("")}</div>`
      + `<div class="narrow">${[...days].map(([k, l]) => `<section class="grp"><div class="gh"><h3>${k === dayPlus(0) ? t("due.today") : k === dayPlus(-1) ? t("due.yesterday") : dmy(k)}</h3></div><div class="box">${l.map(one).join("")}</div></section>`).join("") || empty(t("nt.empty"))}</div>`;
  },
});
let inboxItems = [];
async function projectView(){
  const p = await api("projects/" + route.id), pins = (me.prefs.pins || []).map(x => x.id); project = p;
  if ((me.prefs.recent || [])[0]?.id !== p.id) { const l = [{id: p.id, name: p.name}, ...(me.prefs.recent || []).filter(x => x.id !== p.id)].slice(0, 5); me.prefs.recent = l; api("prefs", {key: "recent", value: l.map(x => x.id)}).catch(() => {}); side(); }
  return listView("project", p.name, {project: p.id, top: 1, status: route.q.status || "open"}, {project: p, team: true, done: route.q.status ? null : {status: "done"}, none: t("pj.none"), right: `<button class="btn" data-act="pin" data-id="${p.id}" data-name="${esc(p.name)}" aria-pressed="${pins.includes(p.id)}">${ic("star")}${t(pins.includes(p.id) ? "pj.unpin" : "pj.pin")}</button>` + (p.can_manage ? `<button class="btn" data-act="edit-project">${t("edit")}</button>` : ""),
    top: `<details class="card pd"${p.description ? "" : ""}><summary><span>${progress(p)}</span></summary><p class="txt">${esc(p.description)}</p><dl class="facts"><dt>${t("f.owner")}</dt><dd>${esc(p.owner_name)}</dd>${p.due_on ? `<dt>${t("f.due")}</dt><dd>${when(p.due_on)}</dd>` : ""}<dt>${t("pj.units")}</dt><dd>${esc(p.units.map(u => u.name).join(", ") || p.unit)}</dd>${p.people.length ? `<dt>${t("pj.people")}</dt><dd>${esc(p.people.map(x => x.name).join(", "))}</dd>` : ""}</dl></details>${p.partial ? `<p class="sub" style="margin:0 0 12px">${t("pj.partial")}</p>` : ""}`});
}

/* ---------------------------------------------------------------- the form with every field */
D.task = function(kind = "task"){
  const inProj = route.view === "projects" && route.id && project && project.can_manage ? project : null, teams = inProj ? me.all_teams.filter(u => inProj.teams.some(p => p.id === u.id || p.id === u.place_id)) : me.teams.filter(u => u.work), inc = kind === "incident";
  if (!me.member) { toast(t("no.member")); return; }
  const place = inc && (shiftData ? shiftData.place : null), list = inc ? teams.filter(u => (me.places.find(p => p.id === u.place_id) || {}).kind === "location") : teams, first = inc ? place : inProj ? (teams[0] || {}).id : "", other = inc ? [] : [me.places.length && ["request", "new.request"], me.can_shift && ["incident", "new.incident"]].filter(Boolean);
  dialog(t(inc ? "new.incident" : "new.task"), (other.length ? `<div class="alt">${t("new.or")} ${other.map(([k, l]) => `<button type="button" class="link" data-n="${k}">${t(l)}</button>`).join(" · ")}</div>` : "") + F.input("title", t("f.title"), {req: 1}) + (inc ? "" : assignField()) + F.sel("team_id", t("f.where"), (inc || inProj ? "" : opt("", t("t.private.l"))) + teamOpts(list, first), {attr: "data-owners", ...(inc ? {req: 1} : {})})
    + (inc ? F.area("description", t("f.desc")) + F.opts("priority", t("f.priority"), ["normal", "high", "urgent"].map(p => [p, t("pr." + p)]), "high")
      : F.input("due_at", t("f.due"), {type: "datetime-local"}) + (inProj && inProj.phases.length ? F.sel("phase_id", t("f.phase"), opt("", t("none")) + inProj.phases.map(p => opt(p.id, p.name)).join("")) : "")
      + F.opts("priority", t("f.priority"), ["low", "normal", "high", "urgent"].map(p => [p, t("pr." + p)]), "normal")
      + `<details class="f"><summary>${t("f.more")}</summary>${F.area("description", t("f.desc"))}${F.area("checklist", t("f.checklist"))}<div data-team>${F.sel("approver", t("f.approver"), opt("", t("none")))}${F.box("proof_required", t("f.proof"))}
        ${me.can_shift ? F.box("external", t("f.external")) + `<div data-ext hidden>${F.sel("source", t("f.type"), opt("zenput", "Zenput") + opt("crunchtime", "CrunchTime"))}${F.input("source_url", t("f.external.url"), {type: "url"})}${F.input("source_ref", t("f.external.ref"))}</div>` : ""}
        ${me.lead_of.length ? F.box("restricted", t("f.restricted")) + `<div data-res hidden>${F.sel("participants", t("f.participants"), "", {multi: 1})}</div>` : ""}</div></details>`),
    {ok: t("save"), init: (d, close) => { const s = $("[data-owners]", d), side1 = async () => { $$("[data-team]", d).forEach(x => x.hidden = !s.value); if (!s.value) return; const i = $('[name="due_at"]', d), ap = $('[name="approver"]', d); if (i && !i.value) i.value = soon(24); if (ap) { const l = await api("people?team=" + s.value).catch(() => []); ap.innerHTML = opt("", t("none")) + l.map(p => opt(p.username, p.name)).join(""); } };
      if (!inc) { side1(); s.onchange = side1; assignTo(d, s, inProj, side1); } $('[name="title"]', d).focus();
      d.addEventListener("click", e => { const b = e.target.closest("[data-n]"); if (b) { close(); D[b.dataset.n](); } });
      const ext = $('[name="external"]', d); if (ext) ext.onchange = () => $("[data-ext]", d).hidden = !ext.checked;
      const res = $('[name="restricted"]', d); if (res) res.onchange = async () => { $("[data-res]", d).hidden = !res.checked; if (res.checked) $('[name="participants"]', d).innerHTML = (await api("members")).filter(p => p[0] !== me.username).map(p => opt(p[0], p[1])).join(""); }; },
      save: async (v, key) => { if (v.assign && v.assign.trim() && !v.owner) throw new Err("owner", t("as.unknown"), {field: "assign"}); delete v.assign; if (!v.owner) v.owner = me.username; const b = {...v, kind, checklist: lines(v.checklist)}; if (inProj) b.project_id = inProj.id; if (inc) delete b.owner; if (v.external) b.kind = "corrective"; else { delete b.source; delete b.source_url; delete b.source_ref; } delete b.external; if (!v.restricted) delete b.participants;
        return api("tasks", v.team_id ? b : {private: true, title: b.title, description: b.description, checklist: b.checklist, priority: b.priority, due_at: b.due_at}, key); },
      done: async r => { toast(`${r.code} · ${t("saved")}`, t("d.open"), () => openTask(r.id)); await refresh(); }});
};

/* ---------------------------------------------------------------- what a click does in the lists */
Object.assign(A, {
  plus: () => D.task(), done1: b => { const x = shown[b.dataset.id]; if (x.moves.includes("done")) return D.move(x, "done"); if (x.status === "done" && can(x, "reopen")) return act(x, "reopen"); E.status(x, b); }, status: b => E.status(shown[b.dataset.id], b), rowmenu: b => rowMenu(shown[b.dataset.id], b),
  expand: async b => { const i = +b.dataset.id; if (L.open.has(i)) L.open.delete(i); else L.open.set(i, []); await draw(true); }, "more-rows": () => { L.extra = (L.extra || 0) + 100; draw(true); }, gfold: b => { fold(b.dataset.v, b.getAttribute("aria-expanded") === "true"); draw(true); }, gdone: () => { L.done = L.done ? null : []; draw(true); },
  gmode: b => { const k = L.opt.key; setPref("grid." + k, {...pref("grid." + k), mode: b.dataset.v}); draw(true); }, dens: () => { setUi("dens", ui("dens", 0) ? 0 : 1); draw(true); }, gtab: b => setQ({[b.dataset.k]: b.dataset.v}), unsel: () => { L.sel.clear(); draw(true); }, bulk: b => bulk(b.dataset.v, b), month: b => setQ({month: b.dataset.v}),
  calday: b => dialog(dmy(b.dataset.v), rows(L.items.filter(x => dayKey(new Date(x.due_at)) === b.dataset.v), {owner: false}), {init: (d, close) => d.addEventListener("click", e => { if (e.target.closest("[data-act=open]")) close(); })}),
  ggroup: b => { const k = L.opt.key, bd = G(k).mode === "board", l = bd ? ["status", "priority", "due", "owner", "project", ...(k === "project" ? ["phase"] : [])] : GROUPS[k], c = bd ? boardBy(k) : G(k).group; menu(b, l.map(g => [g, t("g." + g), "", g === c]), v => setG(k, bd ? {board: v} : {group: v}), t("g.by")); },
  gsort: (b, e) => { const k = L.opt.key, s = b.dataset.v, l = G(k).sort.split(",").filter(Boolean), i = l.findIndex(x => x.replace("-", "") === s), nx = i < 0 ? s : l[i][0] === "-" ? "" : "-" + s; if (e && e.shiftKey) { if (i < 0) l.push(s); else nx ? l[i] = nx : l.splice(i, 1); setG(k, {sort: l.slice(0, 3).join(",")}); } else setG(k, {sort: nx}); },
  gcols: b => { const k = L.opt.key, on = G(k).cols, all = [...on, ...Object.keys(C).filter(c => !on.includes(c))]; pop(b, `<div class="pc1">${all.map(c => `<div class="cr" data-cc="${c}"><label><input type="checkbox" ${on.includes(c) ? "checked" : ""} ${c === "title" ? "disabled" : ""}>${t(C[c].l)}</label>${c !== "title" && on.includes(c) ? `<button class="ib sm" data-mv="-1" aria-label="${esc(t("g.left") + ": " + t(C[c].l))}">${ic("back")}</button><button class="ib sm" data-mv="1" aria-label="${esc(t("g.right") + ": " + t(C[c].l))}">${ic("caret")}</button>` : ""}</div>`).join("")}<button class="link" data-rs>${t("g.reset")}</button></div>`, p => {
    const again = () => { setTimeout(() => { const n = $("[data-act=gcols]"); if (n) A.gcols(n); }, 60); };
    p.onchange = e => { const c = e.target.closest("[data-cc]").dataset.cc; setPref("grid." + k, {...pref("grid." + k), cols: e.target.checked ? [...on, c] : on.filter(x => x !== c)}); draw(true).then(again); };
    p.onclick = e => { const m = e.target.closest("[data-mv]"); if (e.target.closest("[data-rs]")) { closePop(); setPref("grid." + k, {mode: G(k).mode}); return draw(true); } if (!m) return; const c = m.closest("[data-cc]").dataset.cc, l = [...on], i = l.indexOf(c), j = i + +m.dataset.mv; if (j < 1 || j >= l.length) return; l.splice(i, 1); l.splice(j, 0, c); setPref("grid." + k, {...pref("grid." + k), cols: l}); draw(true).then(again); }; }, t("g.cols")); },
  gviews: b => { const k = L.opt.key, v = pref("views." + k), l = v.list || [], now = () => { const {task, ...q} = route.q; return {q, grid: pref("grid." + k)}; };
    menu(b, [...l.map((x, i) => ["o" + i, x.name + (v.def === i ? " · " + t("vw.def") : ""), "star"]), l.length ? null : 0, ["new", t("vw.save"), "plus"], ...l.map((x, i) => ["d" + i, t(v.def === i ? "vw.undef" : "vw.setdef", {name: x.name}), "pin"]), ...l.map((x, i) => ["x" + i, t("vw.del", {name: x.name}), "x"])].filter(x => x !== 0), a => { const i = +a.slice(1);
      if (a === "new") return dialog(t("vw.save"), F.input("name", t("vw.name"), {req: 1}), {ok: t("save"), save: async r => { setPref("views." + k, {...v, list: [...l, {name: r.name, ...now()}].slice(0, 20)}); }, done: () => draw(true)});
      if (a[0] === "o") { setPref("grid." + k, l[i].grid || {}); lastKey = ""; const h = href(route.view, l[i].q, route.id); if (location.hash === h) go(); else location.hash = h; }
      if (a[0] === "d") { setPref("views." + k, {...v, def: v.def === i ? null : i}); draw(true); } if (a[0] === "x") { setPref("views." + k, {list: l.filter((_, j) => j !== i), def: v.def === i ? null : v.def > i ? v.def - 1 : v.def}); draw(true); } }, t("vw.title")); },
  qdue: b => datePop(b, Q.due, true, v => { Q.due = v || ""; draw(true).then(() => { const i = $("[data-qa] input"); if (i) i.focus(); }); }, true), qretry: b => { const [x] = fails.splice(+b.dataset.id, 1); keepFails(); quickSave(x.body, x.key); }, qdrop: b => { fails.splice(+b.dataset.id, 1); keepFails(); draw(true); },
  day: b => inDay(shown[b.dataset.id], !!b.dataset.v),
  pin: b => { const i = +b.dataset.id, l = me.prefs.pins || [], has = l.some(p => p.id === i), n = has ? l.filter(p => p.id !== i) : [...l, {id: i, name: b.dataset.name}]; me.prefs.pins = n; side(); draw(true); api("prefs", {key: "pins", value: n.map(p => p.id)}).catch(e => toast(e.message)); },
  "in-open": async b => { const x = inboxItems.find(n => n.id == b.dataset.id); openTask(x.task_id); if (!x.read_at) { await api("notifications", {do: "read", ids: x.ids}).catch(() => {}); draw(true); } }, "in-do": b => { const x = inboxItems.find(n => n.id == b.dataset.id); change("notifications", {do: b.dataset.v, ids: x.ids}); }, "in-all": () => change("notifications", {do: "read"}),
  "in-snooze": b => { const x = inboxItems.find(n => n.id == b.dataset.id); menu(b, [[soon(3), t("sn.3h"), "clock"], [dayPlus(1) + "T09:00", t("sn.tomorrow"), "clock"], [nextMon() + "T09:00", t("sn.week"), "clock"]], v => change("notifications", {do: "snooze", ids: x.ids, until: v}, async () => { toast(t("sn.done", {when: when(new Date(v).toISOString())})); await refresh(); }), t("nt.snooze")); },
  "in-prefs": () => { const p = pref("notify"); dialog(t("nt.prefs"), `<p class="sub">${t("nt.prefs.h")}</p>` + ["comment", "status", "accepted", "resolved", "reopened", "deadline", "waiting"].map(k => F.box(k, t("np." + k), p[k] !== false)).join(""), {ok: t("save"), save: async v => { me.prefs.notify = v; await api("prefs", {key: "notify", value: v}); }, done: () => toast(t("saved"))}); },
});

/* ---------------------------------------------------------------- mouse and keys in the grid */
document.addEventListener("click", e => {
  const c = e.target.closest("[data-sel]");
  if (c) { const id = +c.dataset.sel, ids = $$(".grid [data-sel]").map(x => +x.dataset.sel); if (e.shiftKey && L.last != null) { const [a, b] = [ids.indexOf(L.last), ids.indexOf(id)].sort((x, y) => x - y); ids.slice(Math.max(a, 0), b + 1).forEach(i => c.checked ? L.sel.add(i) : L.sel.delete(i)); } else c.checked ? L.sel.add(id) : L.sel.delete(id); L.last = id; paintSel(); return; }
  if (e.target.matches("[data-selall]")) { $$(".grid [data-sel]").forEach(x => e.target.checked ? L.sel.add(+x.dataset.sel) : L.sel.delete(+x.dataset.sel)); paintSel(); return; }
  const td = e.target.closest(".grid td[data-c]"); if (!td) return; focusCell(td);
  if (!e.target.closest("[data-act]") && td.classList.contains("ed")) E[td.dataset.c](shown[td.parentNode.dataset.row], td);
});
document.addEventListener("dblclick", e => { const td = e.target.closest('.grid td[data-c="title"]'); if (td && !e.target.closest("input")) E.title(shown[td.parentNode.dataset.row], td); });
document.addEventListener("contextmenu", e => { const r = e.target.closest(".grid [data-row],.bc[data-card],.row[data-row]"); if (r && !e.target.closest("input,textarea")) { e.preventDefault(); rowMenu(shown[r.dataset.row || r.dataset.card], {x: e.clientX, y: e.clientY}); } });
function paintSel(){ $$(".grid [data-row]").forEach(r => { const s = L.sel.has(+r.dataset.row); r.classList.toggle("on", s); r.setAttribute("aria-selected", s); $("[data-sel]", r).checked = s; }); const b = $(".bulk"); if (b) b.remove(); $("main").insertAdjacentHTML("beforeend", bulkBar()); }
let at = null;
function focusCell(td, move){ if (!td) return; $$('.grid td[tabindex="0"]').forEach(x => x.tabIndex = -1); td.tabIndex = 0; at = [+td.parentNode.dataset.row, td.dataset.c]; if (move) { td.focus({preventScroll: false}); td.scrollIntoView({block: "nearest", inline: "nearest"}); } }
document.addEventListener("keydown", e => {
  const td = e.target.closest && e.target.closest(".grid td[data-c]"); if (!td || e.target.matches("input.ren") || $(".pop")) return;
  const tr = td.parentNode, rs = $$(".grid [data-row]"), i = rs.indexOf(tr), j = [...tr.children].indexOf(td), x = shown[tr.dataset.row], to = (r, c) => { if (rs[r] && rs[r].children[c] && rs[r].children[c].dataset.c) { e.preventDefault(); focusCell(rs[r].children[c], true); } };
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { const n = i + (e.key === "ArrowDown" ? 1 : -1); if (e.shiftKey && rs[n]) { L.sel.add(x.id); L.sel.add(+rs[n].dataset.row); paintSel(); } to(n, j); }
  else if (e.key === "ArrowRight") to(i, j + 1); else if (e.key === "ArrowLeft") to(i, j - 1); else if (e.key === "Home") to(e.ctrlKey ? 0 : i, 1); else if (e.key === "End") to(e.ctrlKey ? rs.length - 1 : i, tr.children.length - 2);
  else if (e.key === " ") { e.preventDefault(); L.sel.has(x.id) ? L.sel.delete(x.id) : L.sel.add(x.id); paintSel(); }
  else if (e.key === "Enter" && !e.target.closest("button,input")) { e.preventDefault(); td.classList.contains("ed") ? E[td.dataset.c](x, td) : openTask(x.id); }
  else if (e.key === "F2") { e.preventDefault(); E.title(x, $('[data-c="title"]', tr)); } else if (e.key === "ContextMenu" || (e.shiftKey && e.key === "F10")) { e.preventDefault(); rowMenu(x, td); }
});
/* widths by dragging the edge of a header; order by dragging the header */
document.addEventListener("pointerdown", e => { const h = e.target.closest("[data-rz]"); if (!h) return; e.preventDefault(); const c = h.dataset.rz, k = L.opt.key, col = $(`[data-cw="${c}"]`), tb = $(".grid"), w0 = parseInt(col.style.width), t0 = parseInt(tb.style.width), x0 = e.clientX; let w = w0;
  const mv = v => { w = Math.max(60, w0 + v.clientX - x0); col.style.width = w + "px"; tb.style.width = t0 + w - w0 + "px"; }, up = () => { removeEventListener("pointermove", mv); removeEventListener("pointerup", up); const p = pref("grid." + k); setPref("grid." + k, {...p, w: {...p.w, [c]: Math.round(w)}}); }; addEventListener("pointermove", mv); addEventListener("pointerup", up); });
let dragCol = null;
document.addEventListener("dragstart", e => { const h = e.target.closest && e.target.closest("th[data-col1]"); if (h) { dragCol = h.dataset.col1; e.dataTransfer.setData("text/plain", dragCol); } });
document.addEventListener("dragover", e => { const h = dragCol && e.target.closest("th[data-col1]"); if (h && h.dataset.col1 !== "title") { e.preventDefault(); $$("th.over").forEach(o => o !== h && o.classList.remove("over")); h.classList.add("over"); } });
document.addEventListener("drop", e => { const h = dragCol && e.target.closest("th[data-col1]"); if (h) { e.preventDefault(); const k = L.opt.key, l = G(k).cols.filter(c => c !== dragCol); l.splice(l.indexOf(h.dataset.col1) + (e.offsetX > h.offsetWidth / 2 ? 1 : 0), 0, dragCol); dragCol = null; setG(k, {cols: l}); } });
document.addEventListener("dragend", () => { dragCol = null; });
/* the order of My day */
let dragRow = null;
document.addEventListener("dragstart", e => { const r = e.target.closest && e.target.closest("[data-order] .row"); if (r) { dragRow = r; e.dataTransfer.setData("text/plain", "row"); } });
document.addEventListener("dragover", e => { const r = dragRow && e.target.closest("[data-order] .row"); if (r) { e.preventDefault(); if (r !== dragRow) { const b = r.getBoundingClientRect(); r.parentNode.insertBefore(dragRow, e.clientY > b.top + b.height / 2 ? r.nextSibling : r); } } });
document.addEventListener("dragend", () => { if (!dragRow) return; dragRow = null; const o = $("[data-order]"); if (o) change("myday", {order: $$(".row", o).map(r => +r.dataset.row)}); });
