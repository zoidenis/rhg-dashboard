/* RHG Work: the frame around the screens (menu, search, address) and the start. Loaded last. */
"use strict";
const SECT = () => [
  ["me", ["today", "mine", me.can_create && "assigned", "inbox", "calendar"]],
  ["org", [me.can_shift && "shift", "requests", "projects", "team", "places", me.can_summary && "summary"]],
  ["sys", [me.unicorn && "unicorn", "drafts", me.admin && "admin", "profile"]],
].map(([k, l]) => [k, l.filter(Boolean)]);
const ICO = {shift: "clock", places: "place", admin: "admin", profile: "user"};
const nav = () => SECT().flatMap(s => s[1]);
const linkTo = n => n === "unicorn" ? "/unicorn" : "#/" + n;
function sideHtml(){
  const small = ui("side", 0) && !phone(), shut = ui("shut", []), pins = me.prefs.pins || [], rec = (me.prefs.recent || []).filter(r => !pins.some(p => p.id === r.id));
  const pj = (l, pin) => l.map((p, i) => `<a class="pj" href="${href("projects", {}, p.id)}" data-pj="${p.id}" ${pin ? 'draggable="true"' : ""}><i style="background:hsl(${p.id * 67 % 360} 45% 62%)"></i><span class="lbl">${esc(p.name)}</span>${pin ? `<button class="ib sm" data-act="pinmenu" data-id="${p.id}" aria-label="${esc(t("d.more") + ": " + p.name)}">${ic("more")}</button>` : ""}</a>`).join("");
  return `<div class="sh">${small ? "" : MARK}<button class="ib" data-act="side" aria-label="${t(small ? "side.open" : "side.close")}" title="${t(small ? "side.open" : "side.close")}">${ic("menu")}</button></div>
    ${me.member ? `<button class="mk" data-act="plus" title="${t("new.create")}">${ic("plus")}<span class="lbl">${t("new.create")}</span></button>` : ""}
    <div class="sn">${SECT().map(([k, l]) => { const c = shut.includes(k) && !small; return `<div class="sg"><button class="st1" data-act="shut" data-v="${k}" aria-expanded="${!c}"><span class="lbl">${t("side." + k)}</span>${ic("down")}</button>${c ? "" : l.map(n => `<a href="${linkTo(n)}" data-nav="${n}" title="${esc(t("nav." + n))}">${ic(ICO[n] || n)}<span class="lbl">${n === "profile" ? t("nav.settings") : t("nav." + n)}</span><span class="n num" data-n="${n}"></span></a>${n === "projects" && !small ? (pins.length ? `<div class="sp1">${t("side.fav")}</div>${pj(pins, true)}` : "") + (rec.length ? `<div class="sp1">${t("side.recent")}</div>${pj(rec.slice(0, 3))}` : "") : ""}`).join("")}</div>`; }).join("")}</div>
    ${me.test ? "" : `<a href="/" title="${t("nav.pulse")}">${ic("out")}<span class="lbl">${t("nav.pulse")}</span></a>`}`;
}
function side(){ const s = $(".side"); if (!s) return; const y = ($(".sn", s) || {}).scrollTop; s.innerHTML = sideHtml(); s.classList.toggle("small", !!ui("side", 0)); if ($(".sn", s)) $(".sn", s).scrollTop = y || 0; mark(); badge(); }
function frame(){
  document.documentElement.lang = lang;
  $("#app").innerHTML = `<div class="frame"><nav class="side" aria-label="RHG Work"></nav>
    <div class="col">${me.test ? `<div class="test">${t("test.banner")} · ${esc(me.name)}<button class="link" data-act="switch">${t("test.switch")}</button></div>` : ""}<header class="top"><div class="crumb" id="crumb"></div>${me.member ? `<form class="find" data-find role="search">${ic("find")}<input type="search" name="q" placeholder="${t("search")}" aria-label="${t("search")}" autocomplete="off" role="combobox" aria-expanded="false" aria-controls="found"><div id="found" role="listbox" hidden></div></form>` : ""}${me.member ? `<button class="ib dsk cr1" data-act="plus" aria-label="${t("new.create")}" title="${t("new.create")}">${ic("plus")}</button>` : ""}<a class="ib" href="#/inbox" aria-label="${t("nav.inbox")}">${ic("bell")}<span class="n" id="bn" hidden></span></a>${me.unicorn ? `<a class="ib dsk" href="/unicorn" aria-label="Unicorn AI" title="Unicorn AI">${ic("unicorn")}</a>` : ""}<a class="ib dsk ava" href="#/profile" aria-label="${esc(me.name)}" title="${esc(me.name)}">${esc(me.name.split(/\s+/).map(w => w[0]).join("").slice(0, 2).toUpperCase())}</a></header><main tabindex="-1"></main></div></div>
    <nav class="tabs" aria-label="RHG Work"><a href="#/today" data-nav="today">${ic("today")}${t("nav.today")}</a><a href="#/mine" data-nav="mine">${ic("mine")}${t("nav.mine.s")}</a><button class="plus" data-act="plus" aria-label="${t("new.create")}">${ic("plus")}</button><a href="#/inbox" data-nav="inbox">${ic("inbox")}${t("nav.inbox")}<span class="n" id="bn2" hidden></span></a><button data-act="more">${ic("menu")}${t("nav.more")}</button></nav>`;
  side();
}
D.more = () => dialog(me.name, `<div class="menu">${nav().filter(n => !["today", "mine", "inbox"].includes(n)).map(n => `<a class="btn" data-x href="${linkTo(n)}">${ic(ICO[n] || n)}${n === "profile" ? t("nav.settings") : t("nav." + n)}${n === "drafts" && drafts ? ` (${drafts})` : ""}</a>`).join("")}${me.test ? "" : `<a class="btn" href="/">${ic("out")}${t("nav.pulse")}</a>`}</div>`);
function badge(){
  for (const b of $$("#bn,#bn2")) { b.hidden = !unread; b.textContent = unread > 99 ? "99+" : unread; }
  const n = {inbox: unread, mine: tally.scope.overdue, assigned: tally.deleg.overdue, drafts}; for (const k in n) { const x = $(`.side [data-n="${k}"]`); if (x) { x.textContent = n[k] || ""; x.classList.toggle("red", ["mine", "assigned"].includes(k)); if (n[k] && k !== "inbox" && k !== "drafts") x.title = t("sm.overdue"); } }
}
async function count(){ try { const c = await api("count"); unread = c.unread; drafts = c.drafts; tally = {scope: c.scope || {}, deleg: c.deleg || {}}; badge(); const k = {mine: ["scope", "sc."], assigned: ["deleg", "dg."]}[route.view]; if (k) $$(`main [data-act=gtab]`).forEach(b => { const v = tally[k[0]][b.dataset.v]; let s = $(".num", b); if (!v) { if (s) s.remove(); return; } if (!s) { s = document.createElement("span"); s.className = "num" + (b.dataset.v === "overdue" ? " red" : ""); b.append(s); } s.textContent = v; }); } catch (e) {} }

async function draw(quiet){
  const m = $("main"), n = ++seq; if (!m) return;
  if (!quiet) { m.innerHTML = skel; scrollTo(0, 0); }
  try {
    if (!me.member && !["profile", "admin", "integrations"].includes(route.view)) { m.innerHTML = empty(t("no.member"), t(me.admin ? "no.member.admin" : "no.member.h"), me.admin ? `<a class="btn pri" href="#/admin">${t("nav.admin")}</a>` : ""); return; }
    const h = await VIEWS[route.view](); if (n !== seq) return;
    const y = scrollY, a = document.activeElement, back = a && m.contains(a) && !a.dataset.keep ? ["act", "id", "item", "task", "go", "v", "q", "k"].filter(k => a.dataset[k] !== undefined).map(k => `[data-${k}="${CSS.escape(a.dataset[k])}"]`).join("") : "", cell1 = a && a.closest && a.closest(".grid td[data-c]") ? at : null;
    const unfold = $(".flt:not(.fold)", m), sc = {}; $$("[data-scroll]", m).forEach(x => sc[x.dataset.scroll] = [x.scrollLeft, x.scrollTop]);
    const ren = $("input.ren", m); if (ren && quiet && ren === a && !ren.dataset.sent) return;                       // a title being written is left alone
    keep(m, () => { m.innerHTML = h; }); if (unfold && $(".flt", m)) $(".flt", m).classList.remove("fold"); $$("[data-scroll]", m).forEach(x => { const o = quiet && sc[x.dataset.scroll]; if (o) { x.scrollLeft = o[0]; x.scrollTop = o[1]; } });
    if (quiet) scrollTo(0, y); if (cell1) focusCell($(`.grid [data-row="${cell1[0]}"] [data-c="${cell1[1]}"]`, m), true); else { const g = $(".grid td[data-c=title]", m); if (g) g.tabIndex = 0; if (back) { const el = $(back, m); if (el) el.focus({preventScroll: true}); } }
    crumb();
  } catch (e) { if (n === seq && e.code !== "signed_out") { if (quiet && e.code === "network" && $(".gw,.box,.board", m)) return toast(e.message, t("retry"), () => refresh()); m.innerHTML = e.code === "no_membership" ? empty(t("no.member"), t("no.member.h")) : failBox(e); } }
}
async function refresh(){ await Promise.all([draw(true), drawer()]); count(); }
let lastKey = "";
const PARENT = {integrations: "admin", routines: "shift"};
function mark(){ $$("[data-nav]").forEach(a => { const on = a.dataset.nav === (PARENT[route.view] || route.view); a.classList.toggle("on", on); on ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"); }); $$("[data-pj]").forEach(a => a.classList.toggle("on", route.view === "projects" && a.dataset.pj === route.id)); }
function crumb(){ const c = $("#crumb"); if (!c) return; const s = SECT().find(x => x[1].includes(PARENT[route.view] || route.view)), v = PARENT[route.view]; c.innerHTML = `<span>${s ? t("side." + s[0]) : ""}</span>${v ? `${ic("caret")}<a href="#/${v}">${t("nav." + v)}</a>` : ""}${ic("caret")}${route.view === "projects" && route.id && project ? `<a href="#/projects">${t("nav.projects")}</a>${ic("caret")}<b>${esc(project.name)}</b>` : `<b>${route.view === "profile" ? t("nav.settings") : route.view === "routines" ? t("sh.models") : t("nav." + route.view)}</b>`}`; }
function go(){
  const was = route.view; route = parse(); closePop();
  const {task, ...rest} = route.q, vk = {mine: "mine", assigned: "assigned", team: "team", projects: route.id && "project"}[route.view], dv = vk && pref("views." + vk), first = !lastKey || JSON.parse(lastKey)[0] !== route.view;
  if (first && dv && dv.def != null && dv.list && dv.list[dv.def] && !Object.keys(rest).length && !task) { setPref("grid." + vk, dv.list[dv.def].grid || {}); if (Object.keys(dv.list[dv.def].q).length) { history.replaceState(null, "", href(route.view, dv.list[dv.def].q, route.id)); route = parse(); } }
  mark(); document.title = `${route.view === "routines" ? t("nav.shift") : t("nav." + route.view)} · RHG Work`;
  const {task: tk, ...r2} = route.q, k = JSON.stringify([route.view, route.id, r2, lang]);          // opening a task leaves the list as it is
  if (k !== lastKey) { const same = lastKey && JSON.parse(lastKey)[0] === route.view && JSON.parse(lastKey)[1] === route.id; lastKey = k; draw(same); if (!same) count(); }
  $$(".row.sel,.grid .cur,.bc.cur").forEach(r => r.classList.remove("sel", "cur")); if (tk) $$(`.row [data-task="${CSS.escape(tk)}"],.grid [data-task="${CSS.escape(tk)}"],.bc [data-task="${CSS.escape(tk)}"]`).forEach(s => { const r = s.closest(".row"); if (r) r.classList.add("sel"); else s.closest("tr,.bc").classList.add("cur"); });
  drawer();
}
/* the search shows tasks and projects while typing */
let findT;
document.addEventListener("input", e => { const i = e.target.closest("[data-find] input"); if (!i) return; clearTimeout(findT); findT = setTimeout(async () => { const v = i.value.trim(), b = $("#found"); if (v.length < 2) { b.hidden = true; i.setAttribute("aria-expanded", "false"); return; } const r = await api("lookup?" + qs({q: v})).catch(() => null); if (!r || i.value.trim() !== v) return;
  b.innerHTML = r.tasks.map(x => { shown[x.id] ||= x; return `<a role="option" href="${href(route.view, {...route.q, task: x.id}, route.id)}">${stIcon(x.status)}<span>${esc(x.title)}</span><span class="sub">${esc(x.code)}</span></a>`; }).join("") + r.projects.map(p => `<a role="option" href="${href("projects", {}, p.id)}">${ic("projects")}<span>${esc(p.name)}</span></a>`).join("") + `<button class="link">${t("search.all", {q: v})}</button>`; b.hidden = false; i.setAttribute("aria-expanded", "true"); }, 220); });
const shutFind = () => { const b = $("#found"); if (b) { b.hidden = true; $("[data-find] input").setAttribute("aria-expanded", "false"); } };
document.addEventListener("click", e => { if (!e.target.closest("[data-find]") || e.target.closest("#found a")) shutFind(); });
document.addEventListener("keydown", e => {
  const f = e.target.closest && e.target.closest("[data-find]");
  if (f && ["ArrowDown", "ArrowUp"].includes(e.key) && !$("#found").hidden) { e.preventDefault(); const l = [$("input", f), ...$$("#found a,#found button")], i = l.indexOf(document.activeElement); l[(i + (e.key === "ArrowDown" ? 1 : l.length - 1)) % l.length].focus(); }
  else if (f && e.key === "Escape") { e.stopImmediatePropagation(); shutFind(); $("input", f).focus(); }
  else if (!e.ctrlKey && !e.metaKey && !e.altKey && !$("dialog[open]") && !$(".pop") && !e.target.matches("input,textarea,select")) { if (e.key === "/") { const i = $("[data-find] input"); if (i) { e.preventDefault(); i.focus(); } } if (e.key === "n" && me && me.member) { const i = $("[data-qa] input"); e.preventDefault(); i ? i.focus() : D.task(); } }
}, true);
Object.assign(A, {
  side: () => { setUi("side", ui("side", 0) ? 0 : 1); side(); }, shut: b => { const l = ui("shut", []), k = b.dataset.v; setUi("shut", l.includes(k) ? l.filter(x => x !== k) : [...l, k]); side(); }, more: () => D.more(), refresh: () => me ? refresh() : start(),
  pinmenu: b => { const i = +b.dataset.id, l = [...me.prefs.pins], j = l.findIndex(p => p.id === i), put = n => { me.prefs.pins = n; side(); api("prefs", {key: "pins", value: n.map(p => p.id)}).catch(e => toast(e.message)); }; menu(b, [j > 0 && [-1, t("side.up"), "back"], j < l.length - 1 && [1, t("side.down"), "caret"], [0, t("pj.unpin"), "x"]].filter(Boolean), d => { const [p] = l.splice(j, 1); if (d) l.splice(j + d, 0, p); put(l); }); },
});
let dragPin = null;
document.addEventListener("dragstart", e => { const p = e.target.closest && e.target.closest("[data-pj][draggable]"); if (p) { dragPin = +p.dataset.pj; e.dataTransfer.setData("text/plain", ""); } });
document.addEventListener("dragover", e => { if (dragPin && e.target.closest("[data-pj][draggable]")) e.preventDefault(); });
document.addEventListener("drop", e => { const p = dragPin && e.target.closest("[data-pj][draggable]"); if (p && +p.dataset.pj !== dragPin) { e.preventDefault(); const l = me.prefs.pins, x = l.find(y => y.id === dragPin), n = l.filter(y => y !== x); n.splice(l.findIndex(y => y.id === +p.dataset.pj), 0, x); me.prefs.pins = n; side(); api("prefs", {key: "pins", value: n.map(y => y.id)}).catch(() => {}); } dragPin = null; });

async function words(l){ lang = l === "en" ? "en" : "sq"; W = await (await fetch(`i18n/${lang}.json`)).json(); }
async function signIn(force){
  let l = null; try { const r = await fetch("api/test/people"); if (r.ok) l = await r.json(); } catch (e) {}
  if (!l) { location.href = "/login?next=" + encodeURIComponent(location.pathname + location.hash); return; }           // Pulse's own sign-in
  $$("dialog,.drawer,.pop").forEach(d => d.remove());
  $("#app").innerHTML = `<div class="pick">${MARK}<h1>${t("test.pick")}</h1><p class="sub" style="margin:6px 0 18px">${t("test.pick.h")}</p><div class="box">${l.map(p => `<button class="btn" data-who="${esc(p.username)}">${esc(p.name)}<span class="sub">${esc(p.roles.map(r => `${t("ro." + r.role)}, ${r.unit}`).join("; ") || t("test.noaccess"))}</span></button>`).join("")}</div></div>`;
  $(".pick").onclick = async e => { const b = e.target.closest("[data-who]"); if (!b) return; me = null; lastKey = ""; mem.set("work.place", null); await api("test/login", {username: b.dataset.who}); if (force) history.replaceState(null, "", "#/today"); start(); };
}
async function start(){
  await words(mem.get("work.lang") || "sq").catch(() => {});
  try { const m = await api("me"); m.prefs = await api("prefs"); me = m; }
  catch (e) { if (e.code !== "signed_out") $("#app").innerHTML = `<div class="pick">${MARK}${e.code === "no_work" ? empty(t("no.work"), e.message, `<a class="btn" href="/">${t("nav.pulse")}</a>`) : failBox(e)}</div>`; return; }
  if (!mem.get("work.lang") && me.lang !== lang) await words(me.lang);
  shown = {}; lastKey = ""; cur = null; frame(); go();
}
addEventListener("hashchange", go);
document.addEventListener("visibilitychange", () => { if (!document.hidden && me && !$("dialog[open]") && !$(".pop") && !(document.activeElement && document.activeElement.matches("input,textarea,select"))) refresh(); });
start();
