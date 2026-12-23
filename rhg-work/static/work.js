/* RHG Work: the screens. No library, as the rest of Pulse. The address holds the view, its filters and the open task
   (#/team?status=open&task=12), so closing a task returns to the same filtered list. What a person may do comes from the
   server with every task (actions, moves); the server checks it again. */
"use strict";
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const mem = {get(k){ try { return localStorage.getItem(k); } catch (e) { return null; } }, set(k, v){ try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch (e) {} }};
let me = null, W = {}, lang = "sq", route = {view: "mine", q: {}}, unread = 0, drafts = 0, seq = 0, lastFocus = null;
const t = (k, v) => { let s = W[k] ?? k; for (const x in v || {}) s = s.replace(`{${x}}`, v[x]); return s; };

/* ---------------------------------------------------------------- icons */
const P = {
  mine: '<path d="M9 6h11M9 12h11M9 18h11M4 6l1 1 2-2M4 12l1 1 2-2M4 18l1 1 2-2"/>', shift: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3.5 2"/>', team: '<rect x="3.5" y="4" width="5" height="16" rx="1.5"/><rect x="10.5" y="4" width="5" height="10" rx="1.5"/><path d="M19 4v7"/>',
  requests: '<path d="M4 13l2.5-8h11L20 13v6H4zM4 13h5l1.5 2.5h3L15 13h5"/>', projects: '<path d="M4 6h6l2 2h8v11H4z"/>', summary: '<path d="M4 20V10M10 20V4M16 20v-8M21 20H3"/>', drafts: '<path d="M6 3h8l4 4v14H6zM9 12h6M9 16h4"/>', admin: '<circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M18.4 5.6l-2.1 2.1M7.7 16.3l-2.1 2.1"/>',
  integrations: '<path d="M9 15l6-6M10.5 6.5l1.8-1.8a4 4 0 015.7 5.7l-1.8 1.8M13.5 17.5l-1.8 1.8A4 4 0 016 13.6l1.8-1.8"/>', more: '<path d="M5 12h.01M12 12h.01M19 12h.01" stroke-width="3"/>', bell: '<path d="M6 16V11a6 6 0 0112 0v5l1.5 2h-15zM10 21h4"/>', find: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4 4"/>', plus: '<path d="M12 5v14M5 12h14"/>', x: '<path d="M6 6l12 12M18 6L6 18"/>', check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  cam: '<path d="M4 8h3.5L9 5.5h6L16.5 8H20v11H4z"/><circle cx="12" cy="13" r="3.3"/>', flag: '<path d="M12 4l9 16H3zM12 10v4.5M12 17.4v.1"/>', back: '<path d="M14 6l-6 6 6 6"/>', user: '<circle cx="12" cy="8" r="3.8"/><path d="M4.5 20c1-4 4-5.5 7.5-5.5s6.5 1.5 7.5 5.5"/>', sliders: '<path d="M4 8h9M17 8h3M4 16h3M11 16h9"/><circle cx="15" cy="8" r="2"/><circle cx="9" cy="16" r="2"/>', lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 018 0v3"/>', out: '<path d="M10 5H5v14h5M14 8l4 4-4 4M18 12H9"/>',
  new: '<circle cx="12" cy="12" r="8"/>', doing: '<circle cx="12" cy="12" r="8"/><path d="M12 6.5a5.5 5.5 0 010 11z" fill="currentColor" stroke="none"/>', waiting: '<circle cx="12" cy="12" r="8"/><path d="M10 9.5v5M14 9.5v5"/>', review: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3" fill="currentColor" stroke="none"/>', done: '<circle cx="12" cy="12" r="8.5" fill="currentColor" stroke="none"/><path d="M8.3 12.3l2.6 2.5 4.8-5.2" stroke="#fff"/>', cancelled: '<circle cx="12" cy="12" r="8"/><path d="M9.3 9.3l5.4 5.4M14.7 9.3l-5.4 5.4"/>'};
const ic = n => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${P[n]}</svg>`;
const MARK = '<span class="mark"><svg viewBox="0 0 63 70" aria-hidden="true"><path d="M0 0V22.6L22.6 34.7V0H0ZM22.6 34.7L0 46.7V69.4H22.6V34.7ZM22.6 34.7L46.4 0H62.1V34.7Z"/></svg>RHG Work</span>';

/* ---------------------------------------------------------------- times (always the clock of the place, not of the phone) */
const fmt = (o) => new Intl.DateTimeFormat(lang === "sq" ? "sq-AL" : "en-GB", {timeZone: me ? me.tz : "Europe/Tirane", ...o});
const dayKey = d => new Intl.DateTimeFormat("en-CA", {timeZone: me ? me.tz : "Europe/Tirane"}).format(d);
const MONTHS = {sq: "jan shk mar pri maj qer kor gus sht tet nën dhj".split(" "), en: "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ")};
const dmy = k => { const [y, m, d] = k.split("-"); return `${+d} ${MONTHS[lang][m - 1]}${y === dayKey(new Date()).slice(0, 4) ? "" : " " + y}`; };
function when(v){
  if (!v) return "";
  if (v.length === 10) return dmy(v);
  const d = new Date(v), k = dayKey(d), h = fmt({hour: "2-digit", minute: "2-digit", hourCycle: "h23"}).format(d), now = Date.now(), end = h === "23:59";
  const near = {[dayKey(new Date(now))]: lang === "sq" ? "sot" : "today", [dayKey(new Date(now + 864e5))]: lang === "sq" ? "nesër" : "tomorrow", [dayKey(new Date(now - 864e5))]: lang === "sq" ? "dje" : "yesterday"}[k];
  return (near || dmy(k)) + (end ? "" : " " + h);
}
const localInput = v => { if (!v) return ""; const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", {timeZone: me.tz, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23"}).formatToParts(new Date(v)).map(x => [x.type, x.value])); return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`; };
const soon = h => localInput(new Date(Date.now() + h * 36e5).toISOString()).slice(0, 13) + ":00";

/* ---------------------------------------------------------------- the server */
class Err extends Error { constructor(code, msg, data){ super(msg); this.code = code; this.data = data || {}; } }
async function api(path, body, key){
  let r, j = {};
  try {
    r = await fetch("api/" + path, body === undefined ? {credentials: "same-origin"} : {method: "POST", credentials: "same-origin", body: JSON.stringify(body),
      headers: {"Content-Type": "application/json", "X-CSRF-Token": (me && me.csrf) || "", ...(key ? {"Idempotency-Key": key} : {})}});
    j = await r.json();
  } catch (e) { throw new Err("network", t("err.network")); }
  if (r.ok) return j;
  if (r.status === 401) { signIn(); throw new Err("signed_out", j.error || ""); }
  throw new Err(j.code || "server", W["err." + j.code] || j.error || t("err.title"), j);
}
const newKey = () => (crypto.randomUUID ? crypto.randomUUID() : Date.now() + "-" + Math.random().toString(16).slice(2) + "-key");
const qs = o => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== "" && v != null)).toString();

/* one change: the same key on every retry, so trying again never does it twice */
async function change(path, body, done, key = newKey()){
  try { const r = await api(path, body, key); await (done ? done(r) : refresh()); return r; }
  catch (e) {
    if (e.code === "changed") { toast(e.message); refresh(); }
    else if (e.code === "network" || e.code === "busy" || e.code === "server") toast(e.message, t("retry"), () => change(path, body, done, key));
    else if (e.code !== "signed_out") toast(e.message);
    return null;
  }
}
let toastT;
function toast(msg, act, fn){
  const b = $("#toast"); b.innerHTML = `<div class="ts"><span>${esc(msg)}</span>${act ? `<button>${esc(act)}</button>` : ""}</div>`;
  if (b.showPopover) { b.popover = "manual"; try { b.hidePopover(); } catch (e) {} b.showPopover(); }          // above an open dialog
  const hide = () => { b.innerHTML = ""; if (b.hidePopover) try { b.hidePopover(); } catch (e) {} };
  if (act) $("button", b).onclick = () => { hide(); fn(); };
  clearTimeout(toastT); toastT = setTimeout(hide, act ? 12000 : 4500);
}

/* ---------------------------------------------------------------- address */
function parse(){
  const [p, s] = location.hash.replace(/^#\/?/, "").split("?"), a = p.split("/").filter(Boolean), q = Object.fromEntries(new URLSearchParams(s || ""));
  if (a[0] === "task" && a[1]) { history.replaceState(null, "", `#/mine?task=${a[1]}`); return {view: "mine", q: {task: a[1]}}; }
  return {view: VIEWS[a[0]] ? a[0] : "mine", id: a[1], q};
}
const href = (view, q = {}, id) => `#/${view}${id ? "/" + id : ""}${qs(q) ? "?" + qs(q) : ""}`;
function setQ(patch, replace){ const q = {...route.q, ...patch}; for (const k in q) if (q[k] == null || q[k] === "") delete q[k]; const h = href(route.view, q, route.id); if (replace) { history.replaceState(null, "", h); go(); } else location.hash = h; }
const openTask = id => { lastFocus = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.task : null; setQ({task: id}); };
const filt = () => { const {task, mode, work, ...f} = route.q; return f; };

/* ---------------------------------------------------------------- pieces */
const stIcon = s => `<span class="s-${s}">${ic(s)}</span>`;
const pill = s => `<span class="pill s-${s}">${ic(s)}<span>${t("st." + s)}</span></span>`;
const opt = (v, l, cur) => `<option value="${esc(v)}"${String(v) === String(cur ?? "") ? " selected" : ""}>${esc(l)}</option>`;
const unitName = u => u.kind === "team" ? `${u.place} · ${u.name}` : u.name;
const teamOpts = (list, cur) => list.map(u => opt(u.id, unitName(u), cur)).join("");
const skel = `<div aria-busy="true"><span class="vis">…</span><div class="sk"></div><div class="sk"></div><div class="sk"></div></div>`;
const empty = (b, p = "", btn = "") => `<div class="box"><div class="empty"><b>${esc(b)}</b>${esc(p)}${btn ? "<br>" + btn : ""}</div></div>`;
const failBox = e => `<div class="box"><div class="empty" role="alert"><b>${t("err.title")}</b>${esc(e.message)}<br><button class="btn" data-act="refresh">${t("retry")}</button></div></div>`;
const group = (title, n, body, id = "") => `<section class="grp"${id ? ` id="${id}"` : ""}><div class="gh"><h2>${esc(title)}</h2>${n == null ? "" : `<span class="c num">${n}</span>`}</div>${body}</section>`;

function meta(x, ctx = true){
  const m = [];
  if (x.overdue) m.push(`<span class="red">${t("t.overdue")}: ${when(x.due_at)}</span>`); else if (x.due_at && x.status !== "done") m.push(`<span>${when(x.due_at)}</span>`);
  if (x.kind === "request" && !x.accepted_at && x.status === "new") m.push(x.late_answer ? `<span class="red">${t("t.answer.late")}</span>` : `<span>${t("t.answer", {when: when(x.respond_by)})}</span>`);
  if (x.status === "waiting" && x.waiting_on) m.push(`<span>${esc(t("t.waits", {who: x.waiting_on}))}</span>`);
  if (ctx) m.push(`<span>${esc(x.context === x.team ? x.team : x.context + " · " + x.team)}</span>`);
  if (x.project) m.push(`<span>${esc(x.project)}</span>`);
  if (x.kind !== "task") m.push(`<span>${t("kd." + x.kind)}</span>`);
  if (x.restricted) m.push(`<span>${t("t.restricted")}</span>`);
  return m.join("");
}
const prio = x => (x.priority === "urgent" || x.priority === "high") && !["done", "cancelled"].includes(x.status) ? ` <span class="tag ${x.priority}">${t("pr." + x.priority)}</span>` : "";
const canSt = x => x.moves.length || ["accept", "resolve", "confirm", "approve", "submit", "reopen"].some(a => x.actions.includes(a));
const stBtn = x => `<button class="st" data-act="status" data-id="${x.id}" ${canSt(x) ? "" : "disabled"} aria-label="${esc(t("st.change") + ": " + x.title + " (" + t("st." + x.status) + ")")}" title="${t("st." + x.status)}">${stIcon(x.status)}</button>`;
let shown = {};                                  // the tasks on the screen, by id
function row(x, o = {}){
  shown[x.id] = x;
  const open = o.checks && openChecks.has(x.id);
  return `<div class="row${["done", "cancelled"].includes(x.status) ? " fin" : ""}${route.q.task == x.id ? " sel" : ""}">${stBtn(x)}<div class="main"><button class="tt" data-act="open" data-task="${x.id}">${esc(x.title)}${prio(x)}</button>
    <div class="mt">${meta(x, o.ctx !== false)}${x.checks ? (o.checks && x.checklist ? `<button class="chk" data-act="checks" data-id="${x.id}" aria-expanded="${open}">${t("t.checks", {done: x.checks_done, n: x.checks})}</button>` : `<span>${t("t.checks", {done: x.checks_done, n: x.checks})}</span>`) : ""}</div>
    ${open ? `<div class="cks">${x.checklist.map(c => check(x, c)).join("")}</div>` : ""}</div>${o.owner === false ? "" : `<div class="who">${esc(x.owner_name || t("f.noowner"))}</div>`}</div>`;
}
const openChecks = new Set();
const rows = (l, o) => `<div class="box">${l.map(x => row(x, o)).join("")}</div>`;
function check(x, c){
  const can = x.actions.includes("edit_checklist"), has = c.has_proof || (x.proofs || []).some(p => p.item_id === c.id);
  return `<div class="ck ${c.state}"><button class="hit" data-act="tick" data-id="${x.id}" data-item="${c.id}" data-was="${c.state}" ${can ? "" : "disabled"} role="checkbox" aria-checked="${c.state === "done"}">
    <span class="bx">${ic(c.state === "problem" ? "x" : "check")}</span><span class="tx">${esc(c.text)}${c.note ? `<small>${esc(c.note)}</small>` : ""}${c.proof && !has && can ? `<small>${t("ck.photo.need")}</small>` : ""}</span></button>
    ${can && (c.proof || has) ? `<button class="ib ${has ? "has" : "need"}" data-act="photo" data-id="${x.id}" data-item="${c.id}" aria-label="${esc(t("ck.photo") + ": " + c.text)}">${ic("cam")}</button>` : ""}
    ${can && x.kind === "routine" ? `<button class="ib${c.state === "problem" ? " on" : ""}" data-act="problem" data-id="${x.id}" data-item="${c.id}" data-was="${c.state}" aria-label="${esc(t("ck.problem") + ": " + c.text)}">${ic("flag")}</button>` : ""}</div>`;
}

/* ---------------------------------------------------------------- the views: each gives the HTML of the main part */
const VIEWS = {
  async mine(){
    const m = await api("mine"), order = ["overdue", "today", "approve", "week", "waiting", "later"];
    const g = order.filter(b => m.buckets[b].total).map(b => group(t("bk." + b), m.buckets[b].total, rows(m.buckets[b].items, {checks: true, owner: b === "approve" ? undefined : false}))).join("");
    return head(t("nav.mine")) + (g || empty(t("mine.empty"), t("mine.empty.h"), me.can_create ? `<button class="btn pri" data-act="new-task">${t("new.task")}</button>` : ""));
  },
  async shift(){
    const s = await api("shift?" + qs({place: route.q.place || mem.get("work.place")})).catch(e => { if (e.code !== "not_found") throw e; mem.set("work.place", null); return api("shift"); });
    if (!s.place) return head(t("nav.shift")) + empty(t("sh.none"));
    shiftData = s; mem.set("work.place", s.place);
    const pick = s.places.length > 1 ? `<label><span class="vis">${t("f.location")}</span><select class="btn" data-go="place">${s.places.map(p => opt(p.id, p.name, s.place)).join("")}</select></label>` : `<span class="sub">${esc(s.places[0].name)}</span>`;
    const run = x => { shown[x.id] = x; const left = x.checklist.filter(c => c.state !== "done").length, can = x.actions.includes("submit"), future = new Date(x.starts_at) > Date.now();
      return `<div class="card run"><div class="rh"><div><h3>${esc(x.title)}</h3><span class="sub${x.overdue ? " red" : ""}">${esc(x.shift)}, ${future ? t("sh.starts", {when: when(x.starts_at)}) : t("sh.until", {when: when(x.due_at)})}</span></div>${x.status === "done" ? pill("done") : `<b class="num">${x.checks_done}/${x.checks}</b>`}<button class="ib" data-act="open" data-task="${x.id}" aria-label="${esc(x.code)}">${ic("more")}</button></div>
      ${can ? `<div>${x.checklist.map(c => check(x, c)).join("")}</div>${future && left === x.checks ? "" : `<div class="rf"><button class="btn ${left ? "" : "pri"}" data-act="submit" data-id="${x.id}">${left ? t("sh.submit.left", {n: left}) : t("sh.submit")}</button></div>`}` : ""}</div>`; };
    const hands = s.handovers.map(h => `<div class="hand"><b>${esc(h.shift)}, ${when(h.day)}</b> <span class="sub">${esc(h.author_name)}, ${when(h.at)}</span><p>${esc(h.note)}</p>${h.open_tasks.map(x => `<button class="link" data-act="open" data-task="${x.id}">${esc(x.code)} ${esc(x.title)}</button><br>`).join("")}
      ${h.received_by ? `<span class="sub">${esc(t("sh.received", {who: h.received_name, when: when(h.received_at)}))}</span>` : h.can_receive ? `<button class="btn pri" data-act="receive" data-id="${h.id}">${t("sh.receive")}</button>` : `<span class="sub">${t("sh.waits")}</span>`}</div>`).join("");
    return head(t("nav.shift"), pick + (me.lead_of.includes(s.place) || me.admin ? `<a class="btn" href="#/routines">${t("sh.models")}</a>` : "")) + `<div class="two"><div>${group(t("sh.routines"), null, s.routines.map(run).join("") || `<div class="box quiet">${t("sh.none.r")}</div>`)}</div>
      <div>${group(t("sh.incidents"), s.incidents.length, (s.incidents.length ? rows(s.incidents, {ctx: false}) : `<div class="box quiet">${t("sh.none.i")}</div>`) + `<button class="link" data-act="new-incident">${t("new.incident")}</button>`)}
      ${s.correctives.length ? group(t("sh.correctives"), s.correctives.length, rows(s.correctives, {ctx: false})) : ""}
      ${group(t("sh.handover"), null, `<div class="box">${hands}<div class="hand"><button class="btn" data-act="handover" style="width:100%">${t("sh.handover.do")}</button></div></div>`)}</div></div>`;
  },
  async team(){
    const f = filt(), board = route.q.mode === "board", plain = Object.keys(f).every(k => ["place", "team"].includes(k)), wk = f.run ? {} : {work: 1};
    const get = board ? Promise.all([api("tasks?" + qs({...f, ...wk, status: "open", limit: 300})), api("tasks?" + qs({...f, ...wk, status: "done", limit: 15}))]).then(([a, b]) => ({items: [...a.items, ...b.items], total: a.total + b.total})) : api("tasks?" + qs(plain ? {...f, ...wk, status: "open"} : {...f, ...wk}));
    const [r, bar] = await Promise.all([get, filterBar(true)]);
    const x = board ? boardHtml(r.items) : r.items.length ? rows(r.items) + (r.total > r.items.length ? `<p class="sub" style="margin-top:8px">${t("list.shown", {n: r.items.length, total: r.total})}</p>` : "") : empty(t("list.empty"), "", Object.keys(f).length ? `<button class="btn" data-act="clear">${t("filters.clear")}</button>` : "");
    return head(t("nav.team"), `<div class="seg" role="group"><button data-act="mode" data-v="" aria-pressed="${!board}">${t("view.list")}</button><button data-act="mode" data-v="board" aria-pressed="${board}">${t("view.board")}</button></div><a class="btn" href="api/export?${qs(plain ? {...f, ...wk, status: "open"} : {...f, ...wk})}" download>${t("export")}</a>`, board ? "" : `${r.total}`) + bar + x;
  },
  async requests(){
    const side = route.q.side || (me.handles ? "in" : "out");
    const [o, d] = await Promise.all([api("tasks?" + qs({side, status: "open"})), api("tasks?" + qs({side, status: "done", limit: 10}))]);
    const g = (k, l) => l.length ? group(t("rq." + k), l.length, rows(l)) : "";
    const by = {new: o.items.filter(x => !x.accepted_at), review: o.items.filter(x => x.status === "review"), doing: o.items.filter(x => x.accepted_at && x.status !== "review")};
    const list = (side === "out" ? ["review", "new", "doing"] : ["new", "doing", "review"]).map(k => g(k, by[k])).join("") + g("done", d.items);
    return head(t("nav.requests"), `<div class="seg" role="group">${["in", "out"].map(k => `<button data-act="side" data-v="${k}" aria-pressed="${side === k}">${t("rq." + k)}</button>`).join("")}</div>`) + (list || empty(t("rq.empty." + side), "", side === "out" ? `<button class="btn pri" data-act="new-request">${t("new.request")}</button>` : ""));
  },
  async projects(){
    if (route.id) return projectView();
    const l = await api("projects");
    return head(t("nav.projects"), me.lead_of.length ? `<button class="btn" data-act="new-project">${t("new.project")}</button>` : "") + (l.length ? `<div class="pgrid">${l.map(p => `<a class="card pc" href="${href("projects", {}, p.id)}"><h2>${esc(p.name)}</h2><p class="sub">${esc(p.owner_name)}${p.due_on ? ", " + t("sh.until", {when: when(p.due_on)}) : ""}${p.restricted ? " · " + t("t.restricted") : ""}</p>${progress(p)}</a>`).join("")}</div>` : empty(t("pj.empty")));
  },
  async summary(){
    const d = route.q.days || 7, s = await api("summary?" + qs({days: d, unit: route.q.unit}));
    const un = `<span class="sub">${t("sm.unread")}</span>`, r = s.routines;
    return head(t("nav.summary"), `<label><span class="vis">${t("f.place")}</span><select class="btn" data-go="unit">${opt("", t("sm.group"), s.unit)}${s.units.map(u => opt(u.id, u.name, s.unit)).join("")}</select></label><div class="seg" role="group">${[1, 7, 30, 90].map(n => `<button data-act="days" data-v="${n}" aria-pressed="${n == d}">${t("sm.days." + n)}</button>`).join("")}</div>`)
      + `<p class="sub" style="margin:-8px 0 14px">${t("sm.asof", {when: when(s.as_of)})}. ${t("sm.period", {from: when(s.period.from), to: when(s.period.to)})}</p>`
      + (s.state === "partial" ? `<div class="ask w" role="alert" style="margin:0 0 16px"><b>${t("sm.partial", {what: s.missing.map(k => ({tiles: t("sm.open"), routines: t("sm.routines"), load: t("sm.load")}[k])).join(", ")})}</b><div class="acts"><button class="btn" data-act="refresh">${t("retry")}</button></div></div>` : "")
      + (s.tiles ? `<div class="tiles">${s.tiles.map(x => `<a class="tile${x.value && x.key !== "open" ? " hot" : ""}" href="${href("team", x.filter)}"><b>${x.value}</b>${t("sm." + x.key)}</a>`).join("")}</div>` : "")
      + `<div class="two">${group(t("sm.load"), null, s.load ? (s.load.length ? `<div class="box tbl"><table class="stack"><thead><tr><th>${t("f.team")}</th><th class="r">${t("sm.open")}</th><th class="r">${t("sm.overdue")}</th><th class="r">${t("sm.blocked")}</th><th class="r">${t("sm.free")}</th></tr></thead><tbody>${s.load.map(x => `<tr><td><a href="${href("team", x.filter)}">${esc(x.place === x.team ? x.team : x.place + " · " + x.team)}</a></td>${[["open", x.open], ["overdue", x.late], ["blocked", x.blocked], ["free", x.free]].map(([k, v]) => `<td class="r${k === "overdue" && v ? " red" : ""}" data-l="${t("sm." + k)}">${v}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : `<div class="box quiet">${t("list.empty")}</div>`) : un)}
      ${group(t("sm.routines"), null, `<div class="card">${!r ? un : r.rate == null ? `<span class="sub">${t("sm.routines.none")}</span>` : `<b style="font:800 30px var(--disp)">${r.rate}%</b><div class="meter" aria-hidden="true"><i style="width:${r.rate}%"></i></div><p class="sub">${t("sm.routines.h", {ok: r.ontime, n: r.due})}</p>${r.due > r.ontime ? `<a href="${href("team", r.filter)}">${t("sm.missed")}</a>` : ""}`}</div>`)}</div>`;
  },
  async drafts(){
    const [l, em] = await Promise.all([api("drafts"), me.test ? api("test/emails") : []]);
    if (route.id && !l.items.some(x => x.id == route.id)) { const x = await api("drafts/" + route.id).catch(() => null); if (x) l.items.unshift(x); }
    drafts = l.items.filter(x => x.status === "open").length;
    const one = x => { const f = x.fields, v = k => x.verify.includes(k) ? ` <i class="red">${t("dr.verify")}</i>` : "", open = x.status === "open";
      const title = x.kind === "create_task" ? f.title : x.kind === "comment" ? t("dr.k.comment", {task: x.task ? x.task.code : ""}) : t("dr.k.status", {task: x.task ? x.task.code : "", status: t("st." + f.status)});
      return `<form class="card" data-draft="${x.id}" style="margin-bottom:14px"><span class="sub">${x.via === "mcp" ? t("dr.by") + ", " : ""}${when(x.created_at)}</span><h2>${esc(title)}</h2>${x.source_note ? `<p class="sub" style="margin-top:4px">${t("dr.source")}: ${esc(x.source_note)} ${x.source_url ? `<a href="${esc(x.source_url)}" target="_blank" rel="noopener noreferrer">${t("dr.source.open")}</a>` : ""}</p>` : ""}
        ${x.kind === "create_task" ? (open ? `<label class="f"><span>${t("f.title")}${v("title")}</span><input name="title" maxlength="200" value="${esc(f.title)}"></label><label class="f"><span>${t("f.desc")}</span><textarea name="description">${esc(f.description || "")}</textarea></label>
          <div class="fg"><label class="f"><span>${t("f.team")}${v("team_id")}</span><select name="team_id" data-owners>${opt("", t("choose"))}${teamOpts(me.teams.filter(u => u.work), f.team_id)}</select></label><label class="f"><span>${t("f.owner")}${v("owner")}</span><select name="owner" data-cur="${esc(f.owner || "")}">${opt("", t("f.me"))}</select></label></div>
          <label class="f"><span>${t("f.due")}${v("due_at")}</span><input type="datetime-local" name="due_at" value="${localInput(f.due_at)}"></label>` : "") : `<p class="txt" style="margin-top:8px">${esc(f.text || f.reason || "")}</p>${f.waiting_text ? `<p class="sub">${esc(t("t.waits", {who: f.waiting_text}))}</p>` : ""}`}
        <p class="sub" data-tells style="margin-top:12px">${x.notifies.length ? esc(t("dr.notifies", {who: x.notifies.join(", ")})) : t("dr.nobody")}</p>
        ${open ? `<div class="acts"><button class="btn pri">${t("dr.confirm." + (x.kind === "create_task" ? "create" : x.kind))}</button><button type="button" class="btn" data-act="reject" data-id="${x.id}">${t("dr.reject")}</button></div>` : x.result ? `<button type="button" class="link" data-act="open" data-task="${x.result.id}">${esc(x.result.code)} ${esc(x.result.title)}</button>` : ""}</form>`; };
    setTimeout(() => $$("form[data-draft] [data-owners]").forEach(async s => { await owners(s); tells(s.form); }));
    return head(t("nav.drafts")) + `<div style="max-width:680px">${l.items.map(one).join("") || empty(t("dr.empty"), t("dr.empty.h"))}${em.length ? `<div style="height:20px"></div>` + group(t("dr.emails"), null, `<div class="box">${em.map(e => `<div class="hand"><b>${esc(e.subject)}</b><br><span class="sub">${esc(e.from)}, ${esc(e.received_at)}</span><p>${esc(e.body)}</p><button class="btn sm" data-act="email" data-id="${esc(e.message_id)}">${t("dr.emails.do")}</button></div>`).join("")}</div>`) : ""}</div>`;
  },
  async routines(){
    const l = await api("routines"); models = l;
    return head(t("sh.models"), `<a class="btn" href="#/shift">${t("nav.shift")}</a><button class="btn pri" data-act="routine">${t("rm.new")}</button>`) + `<div class="box tbl"><table class="stack"><thead><tr><th>${t("f.title")}</th><th>${t("f.location")}</th><th>${t("sh.shift")}</th><th>${t("rm.start")}</th><th>${t("rm.due")}</th><th></th></tr></thead><tbody>${l.map(r => `<tr><td>${esc(r.name)}${r.active ? "" : ` <span class="tag">${t("rm.off")}</span>`}</td><td data-l="${t("f.location")}">${esc(r.unit)}</td><td data-l="${t("sh.shift")}">${esc(r.shift)}</td><td data-l="${t("rm.start")}">${r.start_time}</td><td data-l="${t("rm.due")}">${r.due_time}</td><td>${r.can_edit ? `<button class="btn sm" data-act="routine" data-id="${r.id}">${t("edit")}</button>` : ""}</td></tr>`).join("")}</tbody></table></div>`;
  },
  async profile(){
    const k = await api("mcp-keys");
    return head(me.name) + `<div style="max-width:680px">${group(t("me.roles"), null, `<div class="box">${me.roles.map(r => `<div class="hand"><b>${esc(r.unit)}</b> <span class="sub">${t("ro." + r.role)}${r.ends_on ? ", " + t("me.until", {when: when(r.ends_on)}) : ""}</span></div>`).join("") || `<div class="quiet">${t("no.member")}</div>`}</div>`)}
      ${group(t("me.lang"), null, `<div class="seg" role="group">${[["sq", "Shqip"], ["en", "English"]].map(([c, n]) => `<button data-act="lang" data-v="${c}" aria-pressed="${lang === c}">${n}</button>`).join("")}</div>`)}
      ${group(t("me.keys"), null, `<p class="sub" style="margin-bottom:10px">${t("me.keys.h")}</p><div class="box">${k.map(x => `<div class="hand" style="display:flex;gap:10px;align-items:center"><div style="flex:1"><b>${esc(x.label)}</b><br><span class="sub">${x.revoked_at ? t("me.keys.revoked") : t("me.keys.until", {when: when(x.expires_at.slice(0, 10))})}</span></div>${x.revoked_at ? "" : `<button class="btn sm bad" data-act="key-off" data-id="${x.id}">${t("me.keys.revoke")}</button>`}</div>`).join("")}<div class="hand"><button class="btn" data-act="key-new">${t("me.keys.new")}</button></div></div>`)}</div>`;
  },
  async integrations(){
    const s = await api("integrations"), q = s.items.find(x => x.queue).queue;
    return head(t("nav.integrations"), s.test ? `<button class="btn" data-act="sim" data-v="${s.sim_down ? "" : 1}">${t(s.sim_down ? "in.sim.up" : "in.sim.down")}</button>` : "") + s.items.map(x => `<div class="card" style="margin-bottom:12px"><div style="display:flex;gap:10px;flex-wrap:wrap;align-items:baseline"><h2 style="flex:1">${esc(x.title)}</h2><span class="tag ${x.state === "required" ? "high" : ""}">${t("in." + x.state)}</span></div>
      <dl class="facts"><dt>${t("in.limits")}</dt><dd>${esc(x.limits)}</dd>${x.needs ? `<dt>${t("in.needs")}</dt><dd>${esc(x.needs)}</dd>` : ""}<dt>${t("in.who")}</dt><dd>${esc(x.who)}</dd><dt>${t("in.last_ok")}</dt><dd>${x.last_ok ? when(x.last_ok) : t("in.never")}</dd>${x.last_error ? `<dt>${t("in.last_error")}</dt><dd class="red">${esc(x.last_error)} (${when(x.last_error_at)})</dd>` : ""}</dl>${x.queue ? `<p class="sub" style="margin-top:10px">${t("in.queue", q)}</p>` : ""}</div>`).join("")
      + (s.stuck.length ? group(t("in.stuck"), s.stuck.length, `<div class="box">${s.stuck.map(m => `<div class="hand" style="display:flex;gap:10px;align-items:center"><div style="flex:1"><b>${esc(m.destination)}</b> <span class="sub">${esc(m.status)}, ${m.attempts}×: ${esc(m.error)}</span></div><button class="btn sm" data-act="resend" data-id="${m.id}">${t("in.resend")}</button></div>`).join("")}</div>`) : "");
  },
  async admin(){
    const d = await api("admin"), tab = route.q.tab || "members"; adminData = d;
    const tabs = `<div class="seg" role="group">${["members", "units", "routes"].map(k => `<button data-act="tab" data-v="${k}" aria-pressed="${tab === k}">${t("ad." + k)}</button>`).join("")}</div><a class="btn" href="#/integrations">${t("nav.integrations")}</a>`;
    const T = (heads, rs) => `<div class="box tbl"><table class="stack"><thead><tr>${heads.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rs.map(r => `<tr>${r.map((c, i) => `<td data-l="${heads[i]}">${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    const body = tab === "members" ? `<div class="acts" style="margin:0 0 12px"><button class="btn pri" data-act="ad-member">${t("add")}</button><button class="btn" data-act="ad-person">${t("ad.person")}</button></div>` + T([t("f.owner"), t("ad.unit"), t("ad.role"), t("ad.from"), t("ad.to"), ""], d.memberships.map(m => [esc(m.name), esc(m.place === m.unit ? m.unit : m.place + " · " + m.unit), t("ro." + m.role), when(m.starts_on) || "–", when(m.ends_on) || "–", m.in_force ? `<button class="btn sm bad" data-act="ad-end" data-id="${m.id}">${t("ad.end")}</button>` : `<span class="sub">${t("ad.ended")}</span>`]))
      : tab === "units" ? `<div class="acts" style="margin:0 0 12px"><button class="btn pri" data-act="ad-unit">${t("ad.newunit")}</button></div>` + T([t("ad.unit"), t("ad.kind"), t("ad.code"), "Business Central", ""], d.units.map(u => [esc(u.kind === "team" ? u.parent + " · " + u.name : u.name) + (u.seasonal ? ` <span class="tag">${t("ad.seasonal")}</span>` : ""), t("uk." + u.kind), esc(u.code), u.company ? esc([u.company, u.bc_code].filter(Boolean).join(" / ")) + (u.verified ? "" : `<br><span class="sub">${t("ad.unverified")}</span>`) : "–", `<button class="btn sm" data-act="ad-unit" data-id="${u.id}">${t("edit")}</button>`]))
      : `<div class="acts" style="margin:0 0 12px"><button class="btn pri" data-act="ad-route">${t("add")}</button></div>` + T([t("f.type"), t("f.place"), t("f.team"), t("ad.hours")], d.routes.map(r => [esc((me.types.find(x => x.key === r.type_key) || {})[lang]), esc(r.unit || t("ad.anyplace")), esc(r.team), r.respond_hours]));
    return head(t("nav.admin"), tabs) + `<p class="sub" style="margin:-6px 0 14px">${t("ad.content")}</p>` + (d.unled.length ? `<div class="ask w" style="margin:0 0 14px">${esc(t("ad.unled", {what: d.unled.join(", ")}))}</div>` : "") + body;
  },
};
let shiftData = null, adminData = null, models = [];
const head = (h, right = "", n = "") => `<div class="head"><div class="grow"><h1>${esc(h)}${n !== "" ? ` <span class="sub num" style="font-weight:600">${n}</span>` : ""}</h1></div>${right}</div>`;
const progress = p => `<div class="meter" aria-hidden="true"><i style="width:${p.tasks ? Math.round(100 * p.done / p.tasks) : 0}%"></i></div><p class="sub">${t("pj.progress", {done: p.done, n: p.tasks})}${p.late ? `, <span class="red">${t("pj.late", {n: p.late})}</span>` : ""}${p.blocked ? ", " + t("pj.blocked", {n: p.blocked}) : ""}</p>`;

async function projectView(){
  const f = {...filt(), project: route.id}, [p, r, bar] = await Promise.all([api("projects/" + route.id), api("tasks?" + qs({limit: 500, ...f})), filterBar(false)]);
  project = p;
  const items = r.items.filter(x => route.q.status || x.status !== "cancelled"), by = id => items.filter(x => (x.phase_id || null) === id);
  const sec = (name, id, due) => { const l = by(id); return l.length || id ? group(name + (due ? ", " + when(due) : ""), l.length, l.length ? rows(l) : `<div class="box quiet">${t("list.empty")}</div>`) : ""; };
  return `<a class="link" href="#/projects">${t("nav.projects")}</a>` + head(p.name, p.can_manage ? `<button class="btn" data-act="edit-project">${t("edit")}</button><button class="btn pri" data-act="new-task">${t("new.task")}</button>` : "")
    + `<div class="card" style="margin-bottom:20px"><p class="txt">${esc(p.description)}</p>${progress(p)}<dl class="facts"><dt>${t("f.owner")}</dt><dd>${esc(p.owner_name)}</dd>${p.due_on ? `<dt>${t("f.due")}</dt><dd>${when(p.due_on)}</dd>` : ""}<dt>${t("pj.units")}</dt><dd>${esc(p.units.map(u => u.name).join(", ") || p.unit)}</dd>${p.people.length ? `<dt>${t("pj.people")}</dt><dd>${esc(p.people.map(x => x.name).join(", "))}</dd>` : ""}</dl>${p.partial ? `<p class="sub" style="margin-top:12px">${t("pj.partial")}</p>` : ""}</div>` + bar
    + p.phases.map(x => sec(x.name, x.id, x.due_on)).join("") + sec(t("pj.nophase"), null);
}
let project = null;

async function filterBar(full){
  const f = route.q, set = Object.keys(filt()).length, s = (k, first, list) => `<select data-go="${k}" class="${f[k] ? "on" : ""}" aria-label="${esc(first)}">${opt("", first, f[k])}${list}</select>`;
  const [people, projects] = await Promise.all([me.lead_of.length ? api("members").catch(() => []) : [], full ? api("projects").catch(() => []) : []]);
  const extra = [["late_answer", "filters.late_answer"], ["blocked", "filters.blocked"]].filter(([k]) => f[k]).map(([, l]) => t(l)).concat(f.run ? [t(f.run === "due" ? "filters.due_runs" : "filters.missed") + ` (${when(f.from)} – ${when(f.to)})`] : [], f.q ? [`“${f.q}”`] : []);
  return `<div class="flt fold"><button class="btn sm fold-btn" data-act="fold" aria-expanded="false">${ic("sliders")}${t("filters")}${set ? ` (${set})` : ""}</button>${extra.map(x => `<span class="tag">${esc(x)}</span>`).join("")}
    ${full ? s("place", t("f.short") + ": " + t("all"), teamOpts(me.can_summary ? me.all_teams.filter(u => u.kind !== "team" || me.teams.some(x => x.id === u.id)) : me.teams)) .replace(`value="${esc(f.place)}"`, `value="${esc(f.place)}" selected`) : ""}
    ${s("owner", t("f.owner") + ": " + t("all"), opt("me", t("f.me"), f.owner) + opt("none", t("f.noowner"), f.owner) + people.filter(p => p[0] !== me.username).map(p => opt(p[0], p[1], f.owner)).join(""))}
    ${route.q.mode === "board" ? "" : s("status", t("f.status") + ": " + t("all"), ["open", "new", "doing", "waiting", "review", "done", "cancelled"].map(x => opt(x, t("st." + x), f.status)).join(""))}
    ${s("due", t("due.any"), ["overdue", "today", "week", "none"].map(x => opt(x, t("due." + x), f.due)).join(""))}
    ${full ? s("project", t("f.project") + ": " + t("all"), projects.map(p => opt(p.id, p.name, f.project)).join("")) : ""}
    ${s("priority", t("f.priority") + ": " + t("all"), ["urgent", "high", "normal", "low"].map(x => opt(x, t("pr." + x), f.priority)).join(""))}
    ${set ? `<button class="link x" data-act="clear">${t("filters.clear")}</button>` : ""}</div>`;
}
function boardHtml(items){
  return `<div class="board" tabindex="-1">${["new", "doing", "waiting", "review", "done"].map(s => { const l = items.filter(x => x.status === s); return `<section class="bcol" data-col="${s}" aria-label="${t("st." + s)}"><h3>${stIcon(s)}${t("st." + s)}<span class="c num">${l.length}</span></h3>${l.map(x => { shown[x.id] = x;
    return `<div class="bc" data-card="${x.id}" ${x.moves.length ? 'draggable="true"' : ""}>${stBtn(x)}<div class="main"><button class="tt" data-act="open" data-task="${x.id}">${esc(x.title)}</button>${prio(x)}<div class="mt">${esc(x.owner_name || t("f.noowner"))}${x.due_at && s !== "done" ? `, <span class="${x.overdue ? "red" : ""}">${when(x.due_at)}</span>` : ""}</div></div></div>`; }).join("")}</section>`; }).join("")}</div>`;
}

/* ---------------------------------------------------------------- one task */
let cur = null;
async function drawer(){
  let d = $(".drawer");
  if (!route.q.task) { if (d) { d.remove(); cur = null; const b = lastFocus && $(`[data-task="${lastFocus}"]`); if (b) b.focus(); } return; }
  const first = !d;
  if (first) { d = document.createElement("aside"); d.className = "drawer"; d.tabIndex = -1; d.setAttribute("role", "dialog"); d.setAttribute("aria-label", t("kd.task")); d.innerHTML = `<div class="db">${skel}</div>`; document.body.append(d); d.focus(); }
  const id = route.q.task;
  try { const x = await api("tasks/" + id); if (route.q.task !== id) return; cur = x; shown[x.id] = x; d.innerHTML = taskHtml(x); if (first) d.focus(); }
  catch (e) { d.innerHTML = `<div class="dh"><span class="grow"></span><button class="ib" data-act="close" aria-label="${t("cancel")}">${ic("x")}</button></div><div class="db">${failBox(e)}</div>`; }
}
function taskHtml(x){
  const can = a => x.actions.includes(a), F = [], add = (k, v) => v && F.push(`<dt>${k}</dt><dd>${v}</dd>`), form = x.form || {};
  add(t("f.status"), can("move") && x.moves.length ? `<button class="chk" data-act="status" data-id="${x.id}">${pill(x.status)}</button>` : pill(x.status));
  add(t("f.owner"), esc(x.owner_name || t("f.noowner")) + (can("assign") && (x.kind !== "request" || x.accepted_at) ? ` <button class="chk" data-act="assign">${t("edit")}</button>` : ""));
  add(t("f.due"), x.due_at ? `<span class="${x.overdue ? "red" : ""}">${when(x.due_at)}${x.overdue ? ", " + t("t.overdue").toLowerCase() : ""}</span>` + (can("edit") ? ` <button class="chk" data-act="edit-task">${t("edit")}</button>` : "") : "");
  add(t("f.priority"), t("pr." + x.priority)); add(t("f.team"), esc(x.team)); if (x.context !== x.team) add(t("f.short"), esc(x.context));
  if (x.project) add(t("f.project"), `<a href="${href("projects", {}, x.project_id)}">${esc(x.project)}</a>`);
  add(t("d.requester"), x.kind === "routine" ? "" : esc(x.requester_name) + ", " + when(x.created_at));
  if (x.request_type) { add(t("f.type"), esc(x.request_label[lang])); x.request_fields.forEach(f => form[f.key] && add(esc(f[lang]), esc(f.options ? (f.options.find(o => o.key === form[f.key]) || {})[lang] : form[f.key]))); }
  add(t("d.accepted"), x.accepted_name && esc(x.accepted_name) + ", " + when(x.accepted_at)); add(t("f.approver"), x.needs_approval && esc(x.approver_name || t("ro.manager"))); add(t("d.approved"), x.approved_name && esc(x.approved_name) + ", " + when(x.approved_at)); add(t("d.confirmed"), x.confirmed_name && esc(x.confirmed_name) + ", " + when(x.confirmed_at));
  add(t("d.parent"), x.parent && `<button class="chk" data-act="open" data-task="${x.parent.id}">${esc(x.parent.code)} ${esc(x.parent.title)}</button>`);
  const box = [];
  if (x.kind === "request" && x.status === "new" && !x.accepted_at) box.push(`<div class="ask"><b class="${x.late_answer ? "red" : ""}">${x.late_answer ? t("t.answer.late") : t("t.answer", {when: when(x.respond_by)})}</b>${can("accept") ? `<div class="acts"><button class="btn pri" data-act="accept">${t("d.accept")}</button><button class="btn" data-act="reroute">${t("d.reroute")}</button></div>` : ""}</div>`);
  if (x.status === "waiting") box.push(`<div class="ask w"><b>${esc(t("t.waits", {who: x.waiting_on}))}</b><p class="txt">${esc(x.waiting_reason)}</p>${x.moves.includes("doing") ? `<div class="acts"><button class="btn" data-act="to" data-v="doing">${t("st.doing")}</button></div>` : ""}</div>`);
  if (x.resolution && ["review", "done"].includes(x.status)) box.push(`<div class="ask"><b>${can("confirm") ? t("d.confirm.q") : t("d.resolution.t")}</b><p class="txt">${esc(x.resolution)}</p>${can("confirm") ? `<div class="acts"><button class="btn pri" data-act="confirm">${t("d.confirm")}</button><button class="btn" data-act="reopen">${t("d.notsolved")}</button></div>` : ""}</div>`);
  if (can("approve")) box.push(`<div class="ask"><b>${t("bk.approve")}</b><div class="acts"><button class="btn pri" data-act="approve">${t("d.approve")}</button><button class="btn" data-act="return">${t("d.return")}</button></div></div>`);
  const acts = [can("resolve") && `<button class="btn pri" data-act="resolve">${t("d.resolve")}</button>`, can("submit") && `<button class="btn pri" data-act="submit" data-id="${x.id}">${t("sh.submit")}</button>`,
    can("move") && x.kind !== "request" && x.moves.includes("done") && `<button class="btn pri" data-act="to" data-v="done">${t("st.done")}</button>`, can("move") && !x.moves.includes("done") && x.kind !== "request" && x.status !== "review" && `<button class="btn pri" data-act="to" data-v="review">${t("st.review")}</button>`,
    can("proof") && `<button class="btn" data-act="photo" data-id="${x.id}">${ic("cam")}${t("d.proof.add")}</button>`, can("reroute") && x.accepted_at && `<button class="btn" data-act="reroute">${t("d.reroute")}</button>`, can("reopen") && !can("confirm") && `<button class="btn" data-act="reopen">${t("d.reopen")}</button>`, can("cancel") && `<button class="btn bad" data-act="to" data-v="cancelled">${t("d.cancel")}</button>`].filter(Boolean).join("");
  const follows = x.followers.some(f => f.username === me.username);
  return `<div class="dh"><span class="grow">${esc(x.code)} · ${t("kd." + x.kind)}${x.restricted ? " · " + t("t.restricted") : ""}</span>${x.restricted ? "" : `<button class="link" data-act="follow" data-v="${follows ? "" : 1}">${t(follows ? "d.unfollow" : "d.follow")}</button>`}<button class="ib" data-act="close" aria-label="${t("cancel")}">${ic("x")}</button></div>
  <div class="db"><h1>${esc(x.title)}${prio(x)}</h1>${box.join("")}<dl class="facts">${F.join("")}</dl>${x.description ? `<p class="txt" style="margin-top:16px">${esc(x.description)}</p>` : ""}${acts ? `<div class="acts">${acts}</div>` : ""}
  ${x.checklist.length || (can("edit_checklist") && x.kind !== "routine") ? `<section><h2>${t("d.checklist")}${x.checks ? ` ${x.checks_done}/${x.checks}` : ""}</h2><div class="box">${x.checklist.map(c => check(x, c)).join("")}${can("edit_checklist") && x.kind !== "routine" ? `<form data-quick="checklist" class="hand" style="display:flex;gap:8px"><label class="f" style="margin:0;flex:1"><span class="vis">${t("d.check.add")}</span><input name="text" placeholder="${t("d.check.add")}" maxlength="300" required></label><button class="btn">${t("add")}</button></form>` : ""}</div></section>` : ""}
  ${x.correctives.length ? `<section><h2>${t("d.correctives")}</h2>${x.correctives.map(c => `<button class="link" data-act="open" data-task="${c.id}">${esc(c.code)} ${esc(c.title)}</button><br>`).join("")}</section>` : ""}
  ${x.proofs.length || can("proof") ? `<section><h2>${t("d.proofs")}</h2><div class="phs">${x.proofs.map(p => p.kind === "photo" ? `<a href="api/proofs/${p.id}" target="_blank" rel="noopener"><img src="api/proofs/${p.id}" alt="${esc(t("ck.photo") + ", " + p.by_name + ", " + when(p.at))}" loading="lazy"></a>` : `<div class="card" style="flex:1 1 100%;padding:10px 14px"><p class="txt">${esc(p.note)}</p><span class="sub">${esc(p.by_name)}, ${when(p.at)}</span></div>`).join("")}</div>${can("proof") ? `<button class="link" data-act="proof-note">${t("d.proof.note")}</button>` : ""}</section>` : ""}
  ${x.links.length || (can("link") && me.sharepoint) ? `<section><h2>${t("d.links")}</h2>${x.links.map(l => `<div style="display:flex;align-items:center;gap:8px"><a href="${esc(l.url)}" target="_blank" rel="noopener noreferrer" style="flex:1;padding:8px 0">${esc(l.title)}${l.site ? ` <span class="sub">${esc(l.site)}</span>` : ""}</a>${l.kind === "document" && can("link") ? `<button class="ib" data-act="unlink" data-id="${l.id}" aria-label="${esc(t("remove") + ": " + l.title)}">${ic("x")}</button>` : ""}</div>`).join("")}${can("link") && me.sharepoint ? `<button class="link" data-act="doc">${t("d.link.add")}</button>` : ""}</section>` : ""}
  ${x.followers.length || can("follow") ? `<section><h2>${t(x.restricted ? "d.participants" : "d.followers")}</h2><div class="people">${x.followers.map(f => `<span>${esc(f.name)}</span>`).join("")}</div>${can("follow") ? `<button class="link" data-act="add-follower">${t("add")}</button>` : ""}</section>` : ""}
  <section><h2>${t("d.comments")}</h2>${x.comments.map(c => `<div class="cm"><b>${esc(c.author_name)}</b> <span class="sub">${when(c.at)}${c.via === "mcp" ? ", " + t("h.via.mcp") : ""}</span><p class="txt">${esc(c.text)}</p></div>`).join("")}<form data-quick="comments"><label class="f" style="margin-top:8px"><span class="vis">${t("d.comment.ph")}</span><textarea name="text" placeholder="${t("d.comment.ph")}" maxlength="4000" required style="min-height:64px"></textarea></label><div class="acts" style="margin-top:8px"><button class="btn">${t("send")}</button></div></form></section>
  <section><h2>${t("d.history")}</h2>${x.history.slice().reverse().map(h => `<div class="his"><b>${esc(h.actor)}</b> ${t("h." + h.action)}${h.after && h.after.status && h.action === "status" ? ": " + t("st." + h.after.status) : ""}${h.after && h.after.owner && ["reassigned", "accepted"].includes(h.action) ? ": " + esc(h.after.owner) : ""}${h.after && h.after.due_at && h.action === "edited" ? ": " + when(h.after.due_at) : ""}${h.after && h.after.follower ? ": " + esc(h.after.follower) : ""}${h.note ? ". " + esc(h.note) : ""}${h.via === "mcp" ? ", " + t("h.via.mcp") : ""} · ${when(h.at)}</div>`).join("")}</section></div>`;
}

/* ---------------------------------------------------------------- dialogs. A form keeps its key and what was written until it is saved */
function dialog(title, body, o = {}){
  const d = document.createElement("dialog"), key = newKey(), from = document.activeElement;
  d.innerHTML = `<form class="fm" method="dialog" novalidate><div class="ft"><h2>${esc(title)}</h2><button type="button" class="ib" data-x aria-label="${t("cancel")}">${ic("x")}</button></div><div class="fb">${body}<div class="ferr" role="alert"></div></div>${o.ok ? `<div class="fa"><button type="button" class="btn" data-x>${t("cancel")}</button><button class="btn pri">${esc(o.ok)}</button></div>` : ""}</form>`;
  document.body.append(d); d.showModal();
  const f = $("form", d), close = () => { d.close(); d.remove(); if (from && from.isConnected) from.focus(); };
  d.addEventListener("cancel", e => { e.preventDefault(); close(); });
  d.addEventListener("click", e => { if (e.target === d || e.target.closest("[data-x]")) close(); });
  if (o.init) o.init(d, close);
  f.onsubmit = async e => {
    e.preventDefault(); if (!o.save) return;
    const bad = $$("[required]", f).find(x => x.offsetParent !== null && !x.value.trim());
    $$("[aria-invalid]", f).forEach(x => x.removeAttribute("aria-invalid"));
    if (bad) { bad.setAttribute("aria-invalid", "true"); bad.focus(); return; }
    const b = $(".fa .pri", d); b.disabled = true; $(".ferr", d).textContent = "";
    try { const r = await o.save(values(f), key); close(); if (o.done) await o.done(r); else await refresh(); }
    catch (x) { if (x.code === "signed_out") return; $(".ferr", d).textContent = x.message; b.disabled = false; if (x.code === "network") b.textContent = t("retry"); const el = x.data && x.data.field && $(`[name="${x.data.field}"],[name="form.${x.data.field}"]`, f); if (el) el.focus(); if (x.code === "changed") refresh(); }
  };
  return d;
}
function values(f){
  const o = {};
  for (const el of f.elements) { if (!el.name || (el.type === "radio" && !el.checked)) continue;
    const v = el.type === "checkbox" ? el.checked : el.multiple ? [...el.selectedOptions].map(x => x.value) : el.value;
    if (el.name.startsWith("form.")) (o.form ||= {})[el.name.slice(5)] = v; else o[el.name] = v; }
  return o;
}
const F = {
  input: (n, l, o = {}) => `<label class="f"><span>${l}${o.req ? "" : o.opt === false ? "" : ` <i>${t("optional")}</i>`}</span><input name="${n}" value="${esc(o.v || "")}" type="${o.type || "text"}" ${o.req ? "required" : ""} ${o.type ? "" : 'maxlength="200"'} ${o.ph ? `placeholder="${esc(o.ph)}"` : ""} ${o.type === "number" ? 'inputmode="decimal" step="any" min="0"' : ""}></label>`,
  area: (n, l, o = {}) => `<label class="f"><span>${l}${o.req ? "" : ` <i>${t("optional")}</i>`}</span><textarea name="${n}" ${o.req ? "required" : ""} maxlength="8000">${esc(o.v || "")}</textarea></label>`,
  sel: (n, l, opts, o = {}) => `<label class="f"><span>${l}</span><select name="${n}" ${o.req ? "required" : ""} ${o.multi ? "multiple size=5" : ""} ${o.attr || ""}>${opts}</select></label>`,
  box: (n, l, v) => `<label class="cks2"><input type="checkbox" name="${n}" ${v ? "checked" : ""}><span>${l}</span></label>`,
  opts: (n, l, list, v) => `<fieldset class="f"><legend>${l}</legend><div class="opts">${list.map(([k, x]) => `<label><input type="radio" name="${n}" value="${esc(k)}" ${k === v ? "checked" : ""}><span>${esc(x)}</span></label>`).join("")}</div></fieldset>`,
};
async function owners(sel){
  const o = $('[name="owner"]', sel.form), cur = o.dataset.cur || o.value;
  if (!sel.value) return;
  try { const l = await api("people?team=" + sel.value); o.innerHTML = (l.some(p => p.username === me.username) ? "" : opt("", t("choose"))) + l.map(p => opt(p.username, p.username === me.username ? `${t("f.me")} (${p.name})` : p.name, cur || me.username)).join("");
    const ap = $('[name="approver"]', sel.form); if (ap) ap.innerHTML = opt("", t("none")) + l.map(p => opt(p.username, p.name)).join(""); } catch (e) {}
}
/* who hears of the task as the draft stands now */
function tells(f){
  const o = $('[name="owner"]', f), u = me.teams.find(x => x.id == $('[name="team_id"]', f).value), who = [];
  if (o.value && o.value !== me.username) who.push(o.selectedOptions[0].textContent);
  if (u && u.channel) who.push("Teams");
  $("[data-tells]", f).textContent = who.length ? t("dr.notifies", {who: who.join(", ")}) : t("dr.nobody");
}
const lines = v => (v || "").split("\n").map(x => x.trim()).filter(Boolean);

const D = {
  plus: () => dialog(t("new.what"), `<div class="big">${me.can_shift ? `<button type="button" class="btn" data-n="request"><span>${t("new.request")}<small>${t("new.request.h")}</small></span></button>` : ""}${me.can_create ? `<button type="button" class="btn" data-n="task"><span>${t("new.task")}<small>${t("new.task.h")}</small></span></button>` : ""}${me.can_shift ? `<button type="button" class="btn" data-n="incident"><span>${t("new.incident")}<small>${t("new.incident.h")}</small></span></button>` : `<button type="button" class="btn" data-n="request"><span>${t("new.request")}<small>${t("new.request.h")}</small></span></button>`}</div>`, {init: (d, close) => d.addEventListener("click", e => { const b = e.target.closest("[data-n]"); if (b) { close(); D[b.dataset.n](); } })}),
  task(kind = "task"){
    const inProj = route.view === "projects" && route.id && project && project.can_manage ? project : null, teams = inProj ? me.all_teams.filter(u => inProj.teams.some(p => p.id === u.id || p.id === u.place_id)) : me.teams.filter(u => u.work);
    if (!teams.length) { toast(t("no.member.h")); return; }
    const inc = kind === "incident", place = inc && (shiftData ? shiftData.place : null), first = inc ? place : (teams.find(u => me.lead_of.includes(u.id)) || teams[0]).id;
    const list = inc ? teams.filter(u => (me.places.find(p => p.id === u.place_id) || {}).kind === "location") : teams;
    dialog(t(inc ? "new.incident" : "new.task"), F.input("title", t("f.title"), {req: 1}) + F.sel("team_id", t("f.team"), teamOpts(list, first), {req: 1, attr: "data-owners"})
      + (inc ? F.area("description", t("f.desc")) + F.opts("priority", t("f.priority"), ["normal", "high", "urgent"].map(p => [p, t("pr." + p)]), "high")
        : F.sel("owner", t("f.owner"), "") + F.input("due_at", t("f.due"), {type: "datetime-local", req: 1, v: soon(24)}) + (inProj && inProj.phases.length ? F.sel("phase_id", t("f.phase"), opt("", t("none")) + inProj.phases.map(p => opt(p.id, p.name)).join("")) : "")
        + F.opts("priority", t("f.priority"), ["low", "normal", "high", "urgent"].map(p => [p, t("pr." + p)]), "normal")
        + `<details class="f"><summary>${t("f.more")}</summary>${F.area("description", t("f.desc"))}${F.area("checklist", t("f.checklist"))}${F.sel("approver", t("f.approver"), opt("", t("none")))}${F.box("proof_required", t("f.proof"))}
          ${me.can_shift ? F.box("external", t("f.external")) + `<div data-ext hidden>${F.sel("source", t("f.type"), opt("zenput", "Zenput") + opt("crunchtime", "CrunchTime"))}${F.input("source_url", t("f.external.url"), {type: "url"})}${F.input("source_ref", t("f.external.ref"))}</div>` : ""}
          ${me.lead_of.length ? F.box("restricted", t("f.restricted")) + `<div data-res hidden>${F.sel("participants", t("f.participants"), "", {multi: 1})}</div>` : ""}</details>`),
      {ok: t("save"), init: d => { const s = $("[data-owners]", d); if (!inc) { owners(s); s.onchange = () => { $('[name="owner"]', d).dataset.cur = ""; owners(s); }; }
        const ext = $('[name="external"]', d); if (ext) ext.onchange = () => $("[data-ext]", d).hidden = !ext.checked;
        const res = $('[name="restricted"]', d); if (res) res.onchange = async () => { $("[data-res]", d).hidden = !res.checked; if (res.checked) $('[name="participants"]', d).innerHTML = (await api("members")).filter(p => p[0] !== me.username).map(p => opt(p[0], p[1])).join(""); }; },
        save: (v, key) => { const b = {...v, kind, checklist: lines(v.checklist)}; if (inProj) b.project_id = inProj.id; if (inc) delete b.owner; if (v.external) b.kind = "corrective"; else { delete b.source; delete b.source_url; delete b.source_ref; } delete b.external; if (!v.restricted) delete b.participants; return api("tasks", b, key); },
        done: async r => { toast(`${r.code} · ${t("saved")}`); await refresh(); }});
  },
  incident: () => D.task("incident"),
  request(){
    const saved = (() => { try { return JSON.parse(sessionStorage.getItem("work.request") || "null"); } catch (e) { return null; } })() || {}, pl = me.places, def = saved.place || (pl.find(p => p.kind === "location") || pl[0] || {}).id;
    if (!pl.length) { toast(t("no.member.h")); return; }
    const fields = k => { const ty = me.types.find(x => x.key === k); return ty ? ty.fields.map(f => f.type === "select" ? F.opts("form." + f.key, f[lang], f.options.map(o => [o.key, o[lang]]), (saved.form || {})[f.key]) : F.input("form." + f.key, f[lang], {req: f.required, type: f.type === "number" ? "number" : "", v: (saved.form || {})[f.key]})).join("") : ""; };
    dialog(t("new.request"), F.opts("type", t("rq.type"), me.types.map(x => [x.key, x[lang]]), saved.type) + `<div data-rest ${saved.type ? "" : "hidden"}>${F.input("title", t("f.title.req"), {req: 1, v: saved.title})}<div data-fields>${fields(saved.type)}</div>`
      + (pl.length > 1 ? F.sel("place", t("f.place"), pl.map(p => opt(p.id, p.name, def)).join("")) : `<input type="hidden" name="place" value="${def}">`) + F.opts("priority", t("f.priority"), ["normal", "high", "urgent"].map(p => [p, t("pr." + p)]), saved.priority || "normal") + F.area("description", t("f.desc"), {v: saved.description}) + `</div>`,
      {ok: t("send"), init: d => { const f = $("form", d), keep = () => { try { sessionStorage.setItem("work.request", JSON.stringify(values(f))); } catch (e) {} };
        f.addEventListener("input", keep); f.addEventListener("change", e => { if (e.target.name === "type") { $("[data-rest]", d).hidden = false; $("[data-fields]", d).innerHTML = fields(e.target.value); } keep(); }); },
        save: async (v, key) => { if (!v.type) throw new Err("type", t("rq.type")); return api("requests", v, key); },
        done: async r => { try { sessionStorage.removeItem("work.request"); } catch (e) {} toast(t("rq.sent", {code: r.code, team: r.team}) + ". " + t("rq.answer", {when: when(r.respond_by)})); if (route.view === "requests") setQ({side: "out"}); else await refresh(); if (route.view === "requests") await refresh(); }});
  },
  status(id){
    const x = shown[id]; if (!x) return;
    const extra = x.actions.filter(a => ["accept", "resolve", "confirm", "approve", "submit", "reopen"].includes(a) && !(a === "submit" && x.kind !== "routine"));
    if (!x.moves.length && extra.length) { openTask(id); return; }
    dialog(x.title, `<div class="menu">${x.moves.map(s => `<button type="button" class="btn" data-s="${s}">${stIcon(s)}${t("st." + s)}</button>`).join("")}${extra.includes("resolve") ? `<button type="button" class="btn" data-s="resolve">${stIcon("done")}${t("d.resolve")}</button>` : ""}</div>`,
      {init: (d, close) => { d.addEventListener("click", e => { const b = e.target.closest("[data-s]"); if (b) { close(); b.dataset.s === "resolve" ? D.resolve(x) : D.move(x, b.dataset.s); } }); const b = $("[data-s]", d); if (b) b.focus(); }});
  },
  move(x, s){
    if (s === "waiting") dialog(t("st.waiting"), F.area("reason", t("d.waiting.why"), {req: 1}) + `<h3 style="margin-top:18px">${t("d.waiting.who")}</h3>` + F.sel("waiting_unit", t("d.waiting.unit"), opt("", t("choose")) + teamOpts(me.all_teams)) + F.input("waiting_text", t("d.waiting.other")),
      {ok: t("save"), save: (v, k) => api(`tasks/${x.id}/status`, {...v, waiting_unit: v.waiting_unit || null, status: s, version: x.version}, k)});
    else if (s === "cancelled") D.reason(t("d.cancel"), v => [`tasks/${x.id}/status`, {status: s, reason: v, version: x.version}]);
    else change(`tasks/${x.id}/status`, {status: s, version: x.version}, async () => { toast(`${t("st." + s)}: ${x.title}`); await refresh(); });
  },
  reason: (title, fn) => dialog(title, F.area("reason", t("f.reason"), {req: 1}), {ok: title, save: (v, k) => api(...fn(v.reason), k)}),
  accept: x => dialog(t("d.accept"), `<p class="sub">${t("d.accept.h")}</p>` + F.sel("owner", t("f.owner"), x.assignable.map(p => opt(p.username, p.name, me.username)).join(""), {req: 1}) + F.input("due_at", t("f.due"), {type: "datetime-local", req: 1, v: soon(x.priority === "urgent" ? 4 : 24)}), {ok: t("d.accept"), save: (v, k) => api(`tasks/${x.id}/accept`, {...v, version: x.version}, k)}),
  resolve: x => dialog(t("d.resolve"), F.area("resolution", t("d.resolution"), {req: 1}), {ok: t("d.resolve"), save: (v, k) => api(`tasks/${x.id}/resolve`, {...v, version: x.version}, k)}),
  reroute: x => dialog(t("d.reroute"), F.sel("team_id", t("f.team"), opt("", t("choose")) + teamOpts(me.all_teams.filter(u => u.id !== x.team_id && u.kind !== "location" && (me.all_teams.find(p => p.id === u.place_id) || {}).kind !== "location")), {req: 1}) + F.area("reason", t("f.reason"), {req: 1}), {ok: t("send"), save: (v, k) => api(`tasks/${x.id}/reroute`, {...v, version: x.version}, k), done: r => { if (r.left) { toast(t("d.rerouted", {code: r.code})); setQ({task: null}); } return refresh(); }}),
  assign: x => dialog(t("d.assign"), F.sel("owner", t("f.owner"), x.assignable.map(p => opt(p.username, p.name, x.owner)).join(""), {req: 1}), {ok: t("save"), save: (v, k) => api(`tasks/${x.id}/edit`, {...v, version: x.version}, k)}),
  edit: x => dialog(t("edit"), F.input("title", t("f.title"), {req: 1, v: x.title}) + F.input("due_at", t("f.due"), {type: "datetime-local", req: 1, v: localInput(x.due_at)}) + F.opts("priority", t("f.priority"), ["low", "normal", "high", "urgent"].map(p => [p, t("pr." + p)]), x.priority) + F.area("description", t("f.desc"), {v: x.description}), {ok: t("save"), save: (v, k) => api(`tasks/${x.id}/edit`, {...v, version: x.version}, k)}),
  problem: (id, item, was) => dialog(t("ck.problem"), F.area("note", t("ck.problem.q"), {req: 1}), {ok: t("save"), save: (v, k) => api(`tasks/${id}/checklist/${item}`, {...v, state: "problem", was}, k)}),
  async submit(id){
    const x = shown[id], left = x.checklist.filter(c => c.state !== "done"), send = k => api(`tasks/${id}/submit`, {confirm_open: left.length > 0}, k);
    if (!left.length) return change(`tasks/${id}/submit`, {}, async () => { toast(t("saved")); await refresh(); });
    dialog(t("sh.submit.left", {n: left.length}), `<p>${t("sh.submit.h")}</p><ul>${left.map(c => `<li>${esc(c.text)}${c.note ? ` <span class="sub">${esc(c.note)}</span>` : ""}</li>`).join("")}</ul>`, {ok: t("sh.submit"), save: (v, k) => send(k)});
  },
  handover: () => dialog(t("sh.handover.do"), F.sel("shift", t("sh.shift"), shiftData.shifts.map(s => opt(s, s)).join(""), {req: 1}) + F.area("note", t("sh.handover.ph"), {req: 1}), {ok: t("sh.handover.do"), save: (v, k) => api("handovers", {...v, place: shiftData.place}, k)}),
  doc: x => dialog(t("d.link.add"), `<p class="sub">${t("d.link.h")}</p>` + F.input("url", t("d.link.url"), {type: "url", req: 1, ph: "https://revoal.sharepoint.com/sites/…"}) + F.input("title", t("d.link.title"), {req: 1}), {ok: t("add"), save: (v, k) => api(`tasks/${x.id}/links`, v, k)}),
  proofNote: x => dialog(t("d.proof.note"), F.area("note", t("f.note"), {req: 1}), {ok: t("add"), save: (v, k) => api(`tasks/${x.id}/proofs`, v, k)}),
  async follower(x){ const l = await api("members"); dialog(t(x.restricted ? "d.participants" : "d.followers"), F.sel("username", t("choose"), l.filter(p => !x.followers.some(f => f.username === p[0])).map(p => opt(p[0], p[1])).join(""), {req: 1}), {ok: t("add"), save: (v, k) => api(`tasks/${x.id}/people`, {...v, on: true}, k)}); },
  async project(p){
    const l = await api("members"), units = me.all_teams;
    dialog(p ? t("edit") : t("new.project"), F.input("name", t("pj.name"), {req: 1, v: p && p.name}) + F.area("description", t("f.desc"), {v: p && p.description}) + (p ? "" : F.sel("unit_id", t("pj.unit"), teamOpts(units.filter(u => me.lead_of.includes(u.id) && u.kind !== "team")), {req: 1})) + F.input("due_on", t("f.due"), {type: "date", v: p && p.due_on}) + F.area("phases", t("pj.phases"), {v: p && p.phases.map(x => x.name).join("\n")})
      + F.sel("units", t("pj.units"), units.map(u => `<option value="${u.id}" ${p && p.units.some(x => x.id === u.id) ? "selected" : ""}>${esc(unitName(u))}</option>`).join(""), {multi: 1}) + F.sel("people", t("pj.people"), l.map(x => `<option value="${esc(x[0])}" ${p && p.people.some(y => y.username === x[0]) ? "selected" : ""}>${esc(x[1])}</option>`).join(""), {multi: 1}) + (p ? "" : F.box("restricted", t("f.restricted"))),
      {ok: t("save"), save: (v, k) => api("projects" + (p ? "/" + p.id : ""), {...v, version: p ? p.version : undefined, phases: lines(v.phases).map(n => ({name: n, ...((p && p.phases.find(x => x.name === n)) || {})})), people: v.people.map(u => ({username: u, role: ((p && p.people.find(x => x.username === u)) || {}).role || "member"}))}, k), done: r => { location.hash = href("projects", {}, r.id); return refresh(); }});
  },
  routine(id){
    const r = models.find(x => x.id == id) || {}, locs = me.all_teams.filter(u => u.kind !== "team" && (me.lead_of.includes(u.id) || me.admin));
    dialog(r.id ? r.name : t("rm.new"), F.input("name", t("f.title"), {req: 1, v: r.name}) + F.sel("kind", t("rm.kind"), ["opening", "closing", "followup"].map(k => opt(k, t("rk." + k), r.kind)).join("")) + (r.id ? "" : F.sel("unit_id", t("f.location"), teamOpts(locs), {req: 1})) + F.input("shift", t("sh.shift"), {req: 1, v: r.shift})
      + `<div class="fg">${F.input("start_time", t("rm.start"), {type: "time", req: 1, v: r.start_time})}${F.input("due_time", t("rm.due"), {type: "time", req: 1, v: r.due_time})}</div><fieldset class="f"><legend>${t("rm.days")}</legend><div class="opts">${(lang === "sq" ? "Hë Ma Më En Pr Sh Di" : "Mo Tu We Th Fr Sa Su").split(" ").map((d, i) => `<label><input type="checkbox" data-day="${i + 1}" ${(r.weekdays || "1234567").includes(i + 1) ? "checked" : ""}><span>${d}</span></label>`).join("")}</div></fieldset>`
      + F.area("items", t("rm.items"), {req: 1, v: (r.items || []).map(i => (i.proof ? "* " : "") + i.text).join("\n")}) + F.input("closed_days", t("rm.closed"), {v: (r.closed_days || []).join(", ")}) + F.sel("external_system", t("f.external"), opt("", t("none")) + opt("zenput", "Zenput", r.external_system) + opt("crunchtime", "CrunchTime", r.external_system)) + F.input("external_url", t("f.external.url"), {type: "url", v: r.external_url}) + F.box("active", t("rm.active"), r.id ? r.active : true),
      {ok: t("save"), save: (v, k) => api("routines" + (r.id ? "/" + r.id : ""), {...v, weekdays: $$("dialog [data-day]:checked").map(x => x.dataset.day).join(""), closed_days: v.closed_days.split(",").map(x => x.trim()).filter(Boolean), items: lines(v.items).map(x => ({text: x.replace(/^\*\s*/, ""), proof: x.startsWith("*")}))}, k)});
  },
  async bell(){
    const n = await api("notifications");
    dialog(t("nt.title"), n.items.length ? `${n.unread ? `<button type="button" class="link" data-read>${t("nt.read")}</button>` : ""}<div class="box">${n.items.map(x => `<div class="hand">${x.hidden ? `<span class="sub">${t("nt.hidden")}</span>` : `<button type="button" class="chk" data-t="${x.task_id}">${esc(x.code)} ${esc(x.title)}</button><br>${x.read_at ? "" : `<b>`}${t("nt." + x.kind)}${x.read_at ? "" : "</b>"}`} <span class="sub">${x.actor ? esc(x.actor) + ", " : ""}${when(x.at)}</span></div>`).join("")}</div>` : `<p class="empty">${t("nt.empty")}</p>`,
      {init: (d, close) => d.addEventListener("click", async e => { const b = e.target.closest("[data-t]"); if (b) { close(); openTask(b.dataset.t); api("notifications/read", {}).then(count); } if (e.target.closest("[data-read]")) { await api("notifications/read", {}); close(); count(); } })});
  },
  more: () => dialog(me.name, `<div class="menu">${nav().filter(n => !["mine", "shift", "requests"].includes(n)).concat("profile").map(n => `<a class="btn" data-x href="#/${n}">${ic(P[n] ? n : "user")}${t("nav." + n)}${n === "drafts" && drafts ? ` (${drafts})` : ""}</a>`).join("")}${me.test ? "" : `<a class="btn" href="/">${ic("out")}${t("nav.pulse")}</a>`}</div>`),
  person: () => dialog(t("ad.person"), F.input("username", t("ad.person.ph"), {req: 1}), {ok: t("add"), save: (v, k) => api("admin/people", v, k)}),
  member: () => dialog(t("ad.members"), F.sel("username", t("f.owner"), adminData.people.map(p => opt(p.username, `${p.name} (${p.username})`)).join(""), {req: 1}) + F.sel("unit_id", t("ad.unit"), adminData.units.map(u => opt(u.id, u.kind === "team" ? u.parent + " · " + u.name : u.name)).join(""), {req: 1}) + F.sel("role", t("ad.role"), ["staff", "lead", "manager", "executive"].map(r => opt(r, t("ro." + r))).join("")) + `<div class="fg">${F.input("starts_on", t("ad.from"), {type: "date"})}${F.input("ends_on", t("ad.to"), {type: "date"})}</div>`, {ok: t("add"), save: (v, k) => api("admin/memberships", v, k)}),
  unit(id){ const u = adminData.units.find(x => x.id == id) || {}; dialog(u.id ? u.name : t("ad.newunit"), (u.id ? "" : F.sel("kind", t("ad.kind"), ["location", "team", "department", "brand"].map(k => opt(k, t("uk." + k))).join("")) + F.sel("parent_id", t("ad.parent"), adminData.units.filter(x => x.kind !== "team").map(x => opt(x.id, `${x.name} (${t("uk." + x.kind)})`)).join("")) + F.input("code", t("ad.code"), {req: 1})) + F.input("name", t("f.title"), {req: 1, v: u.name}) + `<div class="fg">${F.input("company", "Business Central", {v: u.company})}${F.input("bc_code", "Location Code", {v: u.bc_code})}</div>` + F.box("verified", t("ad.verified"), u.verified) + F.box("seasonal", t("ad.seasonal"), u.seasonal) + `<div class="fg">${F.input("active_from", t("ad.from"), {type: "date", v: u.active_from})}${F.input("active_to", t("ad.to"), {type: "date", v: u.active_to})}</div>`, {ok: t("save"), save: (v, k) => api("admin/units", {...v, id: u.id}, k)}); },
  routeTo: () => dialog(t("ad.routes"), F.sel("type", t("f.type"), me.types.map(x => opt(x.key, x[lang])).join("")) + F.sel("unit_id", t("f.place"), opt("", t("ad.anyplace")) + adminData.units.filter(u => ["brand", "location", "department"].includes(u.kind)).map(u => opt(u.id, u.name)).join("")) + F.sel("team_id", t("f.team"), adminData.units.filter(u => ["department", "team"].includes(u.kind)).map(u => opt(u.id, u.kind === "team" ? u.parent + " · " + u.name : u.name)).join(""), {req: 1}) + F.input("respond_hours", t("ad.hours"), {type: "number", req: 1, v: 24}), {ok: t("save"), save: (v, k) => api("admin/routes", v, k)}),
  key: () => dialog(t("me.keys.new"), F.input("label", t("me.keys.label"), {req: 1, v: "Unicorn"}), {ok: t("me.keys.new"), save: v => api("mcp-keys", v), done: async r => { await refresh(); dialog(r.label, `<p>${t("me.keys.once")}</p><p class="key" style="margin-top:10px">${esc(r.key)}</p>`); }}),
};

/* a photo leaves the phone small: 1600 px at most, JPEG */
function photo(id, item){
  const i = document.createElement("input"); i.type = "file"; i.accept = "image/*"; i.setAttribute("capture", "environment");
  i.onchange = async () => { const f = i.files[0]; if (!f) return;
    try { const b = await createImageBitmap(f), k = Math.min(1, 1600 / Math.max(b.width, b.height)), c = document.createElement("canvas"); c.width = b.width * k; c.height = b.height * k; c.getContext("2d").drawImage(b, 0, 0, c.width, c.height);
      await change(`tasks/${id}/proofs`, {photo: c.toDataURL("image/jpeg", .8), item_id: item || null}, async () => { toast(t("saved")); await refresh(); }); } catch (e) { toast(t("err.title")); } };
  i.click();
}

/* ---------------------------------------------------------------- what a tap does */
const A = {
  refresh: () => refresh(), open: b => openTask(b.dataset.task), close: () => setQ({task: null}), status: b => D.status(b.dataset.id), checks: b => { const i = +b.dataset.id; openChecks.has(i) ? openChecks.delete(i) : openChecks.add(i); refresh(); },
  tick: b => { const d = b.dataset, to = d.was === "done" ? "open" : "done"; b.parentNode.classList.toggle("done", to === "done"); return change(`tasks/${d.id}/checklist/${d.item}`, {state: to, was: d.was}); },
  problem: b => b.dataset.was === "problem" ? change(`tasks/${b.dataset.id}/checklist/${b.dataset.item}`, {state: "open", was: "problem"}) : D.problem(b.dataset.id, b.dataset.item, b.dataset.was), photo: b => photo(b.dataset.id, b.dataset.item), submit: b => D.submit(b.dataset.id),
  plus: () => D.plus(), "new-task": () => D.task(), "new-request": () => D.request(), "new-incident": () => D.task("incident"), "new-project": () => D.project(), "edit-project": () => D.project(project), handover: () => D.handover(), receive: b => change(`handovers/${b.dataset.id}/receive`, {}),
  mode: b => setQ({mode: b.dataset.v}), side: b => setQ({side: b.dataset.v}), days: b => setQ({days: b.dataset.v}), tab: b => setQ({tab: b.dataset.v}), clear: () => { location.hash = href(route.view, route.q.mode ? {mode: route.q.mode} : {}, route.id); }, fold: b => { const o = b.parentNode.classList.toggle("fold"); b.setAttribute("aria-expanded", !o); },
  to: b => D.move(cur, b.dataset.v), accept: () => D.accept(cur), resolve: () => D.resolve(cur), reroute: () => D.reroute(cur), assign: () => D.assign(cur), "edit-task": () => D.edit(cur), doc: () => D.doc(cur), "proof-note": () => D.proofNote(cur), "add-follower": () => D.follower(cur), unlink: b => change(`tasks/${cur.id}/links/${b.dataset.id}/remove`, {}),
  confirm: () => change(`tasks/${cur.id}/confirm`, {version: cur.version}, async () => { toast(t("saved")); await refresh(); }), approve: () => change(`tasks/${cur.id}/approve`, {version: cur.version}), reopen: () => { const x = cur; D.reason(t("d.reopen"), v => [`tasks/${x.id}/reopen`, {reason: v, version: x.version}]); }, return: () => { const x = cur; D.reason(t("d.return"), v => [`tasks/${x.id}/return`, {reason: v, version: x.version}]); },
  follow: b => change(`tasks/${cur.id}/people`, {on: !!b.dataset.v}), reject: b => change(`drafts/${b.dataset.id}/reject`, {}), email: b => change("test/email-draft", {message_id: b.dataset.id}, r => { location.hash = href("drafts", {}, r.id); scrollTo(0, 0); return refresh(); }), sim: b => change("test/teams", {down: !!b.dataset.v}), resend: b => change(`integrations/retry/${b.dataset.id}`, {}),
  routine: b => D.routine(b.dataset.id), bell: () => D.bell(), more: () => D.more(), lang: async b => { mem.set("work.lang", b.dataset.v); await words(b.dataset.v); frame(); go(); }, "key-new": () => D.key(), "key-off": b => change(`mcp-keys/${b.dataset.id}/revoke`, {}), switch: () => signIn(true),
  "ad-person": () => D.person(), "ad-member": () => D.member(), "ad-unit": b => D.unit(b.dataset.id), "ad-route": () => D.routeTo(), "ad-end": b => change(`admin/memberships/${b.dataset.id}/end`, {}),
};
document.addEventListener("click", e => { const b = e.target.closest("[data-act]"); if (b && !b.disabled && A[b.dataset.act]) { e.preventDefault(); A[b.dataset.act](b); } });
document.addEventListener("change", e => { const s = e.target.closest("[data-go]"); if (s) { if (s.dataset.go === "place" && route.view === "shift") mem.set("work.place", s.value); setQ({[s.dataset.go]: s.value}); } else if (e.target.closest("form[data-draft]")) { const f = e.target.form; if (!$("[data-owners]", f)) return; (e.target.dataset.owners !== undefined ? owners(e.target) : Promise.resolve()).then(() => tells(f)); } });
document.addEventListener("submit", async e => {
  const f = e.target;
  if (f.dataset.find !== undefined) { e.preventDefault(); location.hash = href("team", {q: $("input", f).value.trim()}); }
  if (f.dataset.quick) { e.preventDefault(); const v = values(f); f.dataset.key ||= newKey(); await change(`tasks/${cur.id}/${f.dataset.quick}`, v, () => refresh(true), f.dataset.key); }
  if (f.dataset.draft) { e.preventDefault(); const v = values(f), b = {}; for (const k in v) if (v[k] !== "") b[k] = v[k]; if ($("[data-owners]", f) && (!v.team_id || !v.due_at)) { toast(t("dr.missing")); return; } change(`drafts/${f.dataset.draft}/confirm`, b, async r => { toast(r.result ? `${r.result.code} · ${t("saved")}` : t("saved")); location.hash = href("drafts"); await refresh(); }); }
});
document.addEventListener("keydown", e => { if (e.key === "Escape" && route.q.task && !$("dialog[open]")) setQ({task: null}); });
let dragId = null;
document.addEventListener("dragstart", e => { const c = e.target.closest && e.target.closest("[data-card]"); if (c) { dragId = c.dataset.card; e.dataTransfer.setData("text/plain", dragId); } });
document.addEventListener("dragover", e => { const c = e.target.closest("[data-col]"), x = shown[dragId]; $$(".bcol.over").forEach(o => o !== c && o.classList.remove("over")); if (c && x && x.moves.includes(c.dataset.col)) { e.preventDefault(); c.classList.add("over"); } });
document.addEventListener("drop", e => { const c = e.target.closest("[data-col]"), x = shown[dragId]; $$(".bcol.over").forEach(o => o.classList.remove("over")); if (c && x) { e.preventDefault(); D.move(x, c.dataset.col); } });
document.addEventListener("dragend", () => { dragId = null; $$(".bcol.over").forEach(o => o.classList.remove("over")); });

/* ---------------------------------------------------------------- frame and start */
const nav = () => ["mine", me.can_shift && "shift", "team", "requests", "projects", me.can_summary && "summary", "drafts", me.admin && "admin"].filter(Boolean);
function frame(){
  document.documentElement.lang = lang;
  $("#app").innerHTML = `<div class="frame"><nav class="side" aria-label="RHG Work">${MARK}${nav().map(n => `<a href="#/${n}" data-nav="${n}">${ic(n)}${t("nav." + n)}<span class="n num" data-n="${n}"></span></a>`).join("")}<span class="gap"></span><a href="#/profile" data-nav="profile">${ic("user")}${esc(me.name)}</a>${me.test ? "" : `<a href="/">${ic("out")}${t("nav.pulse")}</a>`}</nav>
    <div class="col">${me.test ? `<div class="test">${t("test.banner")} · ${esc(me.name)}<button class="link" data-act="switch">${t("test.switch")}</button></div>` : ""}<div class="top"><div class="grow"><form class="find" data-find role="search">${ic("find")}<input type="search" name="q" placeholder="${t("search")}" aria-label="${t("search")}"></form></div><button class="ib" data-act="bell" aria-label="${t("nt.title")}">${ic("bell")}<span class="n" id="bn" hidden></span></button><button class="btn" data-act="new-request">${t("new.request")}</button>${me.can_create ? `<button class="btn pri" data-act="new-task">${t("new.task")}</button>` : ""}</div><main tabindex="-1"></main></div></div>
    <nav class="tabs" aria-label="RHG Work"><a href="#/mine" data-nav="mine">${ic("mine")}${t("nav.mine.s")}</a>${me.can_shift ? `<a href="#/shift" data-nav="shift">${ic("shift")}${t("nav.shift.s")}</a>` : `<a href="#/team" data-nav="team">${ic("team")}${t("f.team")}</a>`}<button class="plus" data-act="plus" aria-label="${t("new.what")}">${ic("plus")}</button><a href="#/requests" data-nav="requests">${ic("requests")}${t("nav.requests")}</a><button data-act="more">${ic("more")}${t("nav.more")}</button></nav>`;
}
async function count(){
  try { const [n, d] = await Promise.all([api("notifications"), api("drafts")]); unread = n.unread; drafts = d.items.length; const b = $("#bn"); if (b) { b.hidden = !unread; b.textContent = unread > 99 ? "99+" : unread; } const x = $('[data-n="drafts"]'); if (x) x.textContent = drafts || ""; } catch (e) {}
}
async function draw(quiet){
  const m = $("main"), n = ++seq; if (!m) return;
  if (!quiet) { m.innerHTML = skel; scrollTo(0, 0); }
  try { const h = await VIEWS[route.view](); if (n !== seq) return; const y = scrollY, a = document.activeElement, back = a && m.contains(a) ? ["act", "id", "item", "task", "go", "v"].filter(k => a.dataset[k] !== undefined).map(k => `[data-${k}="${CSS.escape(a.dataset[k])}"]`).join("") : "";
    const unfold = $(".flt:not(.fold)", m); m.innerHTML = h; if (unfold && $(".flt", m)) $(".flt", m).classList.remove("fold"); if (quiet) scrollTo(0, y); if (back) { const el = $(back, m); if (el) el.focus(); } }
  catch (e) { if (n === seq && e.code !== "signed_out") m.innerHTML = e.code === "no_membership" ? empty(t("no.member"), t("no.member.h")) : failBox(e); }
}
async function refresh(){ await Promise.all([draw(true), drawer()]); count(); }
let lastKey = "";
function go(){
  route = parse();
  $$("[data-nav]").forEach(a => { const on = a.dataset.nav === route.view || (a.dataset.nav === "admin" && route.view === "integrations") || (a.dataset.nav === "shift" && route.view === "routines"); a.classList.toggle("on", on); on ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"); });
  document.title = `${t("nav." + (route.view === "routines" ? "shift" : route.view))} · RHG Work`;
  const {task, ...rest} = route.q, k = JSON.stringify([route.view, route.id, rest, lang]);          // opening a task leaves the list as it is
  if (k !== lastKey) { const same = lastKey && JSON.parse(lastKey)[0] === route.view; lastKey = k; draw(same); }
  $$(".row.sel").forEach(r => r.classList.remove("sel")); const s = task && $(`.row [data-task="${CSS.escape(task)}"]`); if (s) s.closest(".row").classList.add("sel");
  drawer();
}
async function words(l){ lang = l === "en" ? "en" : "sq"; W = await (await fetch(`i18n/${lang}.json`)).json(); }
async function signIn(force){
  let l = null; try { const r = await fetch("api/test/people"); if (r.ok) l = await r.json(); } catch (e) {}
  if (!l) { location.href = "/login?next=" + encodeURIComponent(location.pathname + location.hash); return; }           // Pulse's own sign-in
  $$("dialog,.drawer").forEach(d => d.remove());
  $("#app").innerHTML = `<div class="pick">${MARK}<h1>${t("test.pick")}</h1><p class="sub" style="margin:6px 0 18px">${t("test.pick.h")}</p><div class="box">${l.map(p => `<button class="btn" data-who="${esc(p.username)}">${esc(p.name)}<span class="sub">${esc(p.roles.map(r => `${t("ro." + r.role)}, ${r.unit}`).join("; ") || t("test.noaccess"))}</span></button>`).join("")}</div></div>`;
  $(".pick").onclick = async e => { const b = e.target.closest("[data-who]"); if (!b) return; me = null; lastKey = ""; mem.set("work.place", null); await api("test/login", {username: b.dataset.who}); if (force) history.replaceState(null, "", "#/mine"); start(); };
}
async function start(){
  await words(mem.get("work.lang") || "sq").catch(() => {});
  try { me = await api("me"); }
  catch (e) { if (e.code !== "signed_out") $("#app").innerHTML = `<div class="pick">${MARK}${e.code === "no_work" ? empty(t("no.work"), e.message, `<a class="btn" href="/">${t("nav.pulse")}</a>`) : failBox(e)}</div>`; return; }
  if (!mem.get("work.lang") && me.lang !== lang) await words(me.lang);
  shown = {}; lastKey = ""; frame(); go(); count();
}
A.refresh = () => me ? refresh() : start();
addEventListener("hashchange", go);
document.addEventListener("visibilitychange", () => { if (!document.hidden && me && !$("dialog[open]") && !(document.activeElement && document.activeElement.matches("input,textarea,select"))) refresh(); });
start();
