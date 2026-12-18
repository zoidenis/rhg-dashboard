/* The shared location dialog (design standard v1.1 to v1.3, 18 Dec 2026), in the Finance and Purchasing towers.

   One place opened from any tower shows one dialog with a section per area, each with its own source, period and read
   time, the one it was opened from first:
     fin  Finance · Business Central      (the tower's own renderer, Finance tower)
     sal  Sales · Oracle Simphony         (the tower's own renderer, Finance tower)
     inv  Inventory · Business Central    (the tower's own renderer, Finance tower)
     pur  Purchasing · Business Central   (drawn here, read from the Purchasing tower)
   A section a tower does not draw is a link that opens the same dialog in the tower that does, for the same place and
   dates (#loc=… in its address).

   The place is found in the registry of Settings → Location intelligence. Each section reads its own key: the Simphony
   reference, the BC department, the BC location code. The key it was opened by is its own; the other two come from its
   one registry row. No row, or no key on it: Not configured. More than one row, or a key another row shares: Link not
   clear, and another place's figures are never shown in its stead.

   Purchasing is read only when its section is opened, from what the Purchasing tower already holds; a period it has
   not read is read on request, in the background. Every answer is cut by its server to the person's role, companies
   and locations. Nothing is written anywhere.

   A tower sets: ldConfig({reg, pur, fin, ctx, sections, canPur, detail}). Every address is written in full in the
   tower's own page (nginx rewrites "/api/…" there into that tower's prefix). The page keeps this file identical in
   both towers. */
const LD = {seq: 0, reg: {}, got: {}, st: null,
  cfg: {reg: "", pur: "", fin: "/finance/", ctx: () => ({}), sections: {}, canPur: () => true, detail: null}};
const ldUp = x => String(x == null ? "" : x).trim().toUpperCase();
function ldConfig(o){ Object.assign(LD.cfg, o); }
(function(){                       // the look of the dialog, the same in every tower
  const css = document.createElement("style");
  css.textContent = `.ld-sec{margin:0 0 22px}
.ld-sec > h3{font-size:16px;margin:0 0 8px;padding-top:4px}
.ld-sec > h3:focus-visible{outline:2px solid var(--accent);outline-offset:3px;border-radius:4px}
.ld-st{margin-bottom:10px}
.ld-h4{font-size:13px;margin:4px 0 8px}
.std-src.idle{background:rgba(127,127,127,.1)}.std-src.idle .dot{background:var(--sub,#8a8f98)}
.pl-pop .ph:has(.ld-nav){flex-wrap:wrap}
.pl-pop .ld-nav{display:flex;flex-direction:row;gap:6px;flex-wrap:wrap;order:10;flex:1 0 100%}
.pl-pop .ld-nav button{white-space:nowrap;flex:none;margin:0}
@media(max-width:560px){.ld-sec .pz-tiles{grid-template-columns:1fr 1fr}.ld-sec .pz-tile .v{font-size:16px}}`;
  document.head.appendChild(css);
})();
async function ldJSON(r){
  const t = await r.text();
  let j; try { j = JSON.parse(t); } catch (e) { j = {error: `The server answered ${r.status}.`}; }
  if (!r.ok && j && typeof j === "object" && !j.error) j.error = `The server answered ${r.status}.`;
  if (j && typeof j === "object") j._status = r.status;
  return j;
}
async function ldRegistry(co){
  if (LD.reg[co]) return LD.reg[co];
  const j = await ldJSON(await fetch(LD.cfg.reg + "?company=" + encodeURIComponent(co)));
  if (j.error) throw new Error(j.error);
  return (LD.reg[co] = j.locations || []);
}
// the place: its key in each area
const LD_F = {ref: r => r.ref, dept: r => r.dept || r.bc, bc: r => r.bc};
const LD_KL = {ref: "Simphony reference", dept: "BC department", bc: "BC location"};
function ldIdentity(reg, o){
  const kind = o.ref ? "ref" : o.bc ? "bc" : "dept", own = o[kind] || "";
  const same = (r, k, v) => !!v && ldUp(LD_F[k](r)) === ldUp(v), nm = r => r.name || r.ref || r.bc || r.dept;
  const rows = reg.filter(r => same(r, kind, own)), keys = {};
  ["ref", "dept", "bc"].forEach(k => {
    if (k === kind) keys[k] = {v: own, state: "own"};
    else if (!rows.length) keys[k] = {v: "", state: "none"};
    else if (rows.length > 1) keys[k] = {v: "", state: "unclear", why: "rows", others: rows.map(nm)};
    else {
      const r = rows[0], v = LD_F[k](r) || "", sh = v ? reg.filter(x => x !== r && same(x, k, v)) : [];
      keys[k] = !v ? {v: "", state: "none"} : sh.length ? {v, state: "unclear", why: "shared", others: sh.map(nm)} : {v, state: "linked"};
    }
  });
  const name = rows.length === 1 ? rows[0].name || o.name || own : o.name || (rows.length > 1 ? rows.map(nm).join(" / ") : own);
  return {kind, keys, state: "linked", name, ref: keys.ref.v, dept: keys.dept.v, bc: keys.bc.v};
}
// why a section shows no figures for an unclear link ("" when the link is clear)
function ldUnclear(id, k){
  const K = id.keys && id.keys[k]; if (!K || K.state !== "unclear") return "";
  return K.why === "shared" ? `${LD_KL[k]} ${K.v} is also linked to ${K.others.join(", ")}: its figures are not this location's alone, so they are not shown.`
    : `${LD_KL[id.kind]} ${id.keys[id.kind].v} is linked to ${K.others.length} places in the registry (${K.others.join(", ")}): none is shown in its place.`;
}
function ldStatus(list){ const el = document.createElement("div"); Pulse.std.status(el, list); return `<div class="std-status ld-st" role="status">${el.innerHTML}</div>`; }
const ldISO = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const ldDay = s => { const [y, m, d] = String(s).slice(0, 10).split("-").map(Number); return new Date(y, m - 1, d); };
// the comparison dates of the figures in view, as the Purchasing section reads them: those shown, else the tower's rule
// (the same dates last year; a month against the same days of the month before), else the days just before (null)
function ldVs(c){
  if (c.cmp && c.cmp[0] && c.cmp[1]) return c.cmp;
  if (!c.a || !c.b) return null;
  const a = ldDay(c.a), b = ldDay(c.b), oneMonth = a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth();
  // a year to date (or any period from 1 January over a month long) against the same dates of the year before
  if (c.compare === "last_year" || c.mode === "ytd" || (!oneMonth && a.getMonth() === 0 && a.getDate() === 1)) return [`${a.getFullYear() - 1}${c.a.slice(4, 10)}`, `${b.getFullYear() - 1}${c.b.slice(4, 10)}`];
  if (c.mode === "month" && a.getDate() === 1 && oneMonth) {
    const pa = new Date(a.getFullYear(), a.getMonth() - 1, 1), end = new Date(a.getFullYear(), a.getMonth(), 0);
    const pb = new Date(pa.getFullYear(), pa.getMonth(), Math.min(end.getDate(), 1 + Math.round((b - a) / 864e5)));
    return [ldISO(pa), ldISO(pb)];
  }
  return null;
}
const LD_ORDER = {finance: ["fin", "sal", "inv", "pur"], sales: ["sal", "fin", "inv", "pur"], inventory: ["inv", "fin", "sal", "pur"],
  purchasing: ["pur", "fin", "sal", "inv"]};
const LD_T = {fin: "Finance · Business Central", sal: "Sales · Oracle Simphony", inv: "Inventory · Business Central", pur: "Purchasing · Business Central"};
const LD_N = {fin: "Finance", sal: "Sales", inv: "Inventory", pur: "Purchasing"};
// o: {ref | dept | bc, from: finance | sales | inventory | purchasing, name, first: a section to put first, ctx: the
// company and dates when they come with it (another tower's link)}
async function locOpen(o){
  const seq = ++LD.seq, ctx = o.ctx || LD.cfg.ctx(o.from);
  ctx.from = ctx.from || o.from;
  // opened by a link (the Action Center, another tower): only the section asked for is read; the others wait until
  // they are opened, so a case never starts the reads of every area
  const st = LD.st = {seq, o, ctx, drawn: false, open: {pur: o.from === "purchasing" || o.first === "pur"},
    id: {name: o.name || o.ref || o.dept || o.bc || o.any, ref: o.ref || "", dept: o.dept || "", bc: o.bc || "", state: "reading"}, pur: {}};
  Object.keys(LD.cfg.sections).forEach(k => { st[k] = {reading: true}; st.open[k] = !ctx.link || k === o.first; });
  ldDraw(false);
  try {
    const reg = await ldRegistry(ctx.company);
    // a place given as "a BC location code, or the Simphony reference of a restaurant with none"
    if (o.any) { const v = ldUp(o.any); if (reg.some(r => ldUp(r.bc) === v)) o.bc = o.any; else if (reg.some(r => ldUp(r.ref) === v)) o.ref = o.any; else o.bc = o.any; }
    st.id = ldIdentity(reg, o);
  } catch (e) { if (o.any) o.bc = o.any; st.id = Object.assign(st.id, {bc: st.id.bc || o.bc || "", state: "unread", error: e.message}); }
  if (seq !== LD.seq) return;
  ldDraw(true);
  st.part = async (k, read) => {
    try { const d = await read(); if (d && seq === LD.seq) st[k] = {d}; }
    catch (e) { if (seq === LD.seq) st[k] = {error: e.message}; }
    if (seq === LD.seq) ldDraw(true);
  };
  await Promise.all([...Object.keys(LD.cfg.sections).filter(k => st.open[k]).map(k => ldRead1(st, k)),
    st.open.pur ? ldPurLoad(st, false) : Promise.resolve()]);
}
function ldRead1(st, k){
  const S = LD.cfg.sections[k], go = S && S.read && S.read(st, st.seq);
  if (!go) return Promise.resolve();
  return st.part(k, () => go);
}
// a section opened by the person (one that waited): read now
function ldOpenSec(k){
  const st = LD.st; if (!st || st.open[k]) return;
  if (k === "pur") { ldPurOpen(); return; }
  if (!LD.cfg.sections[k]) return;
  st.open[k] = true; st[k] = {reading: true}; ldDraw(true);
  if (st.part) ldRead1(st, k);
  setTimeout(() => { const h = document.getElementById(`ld-${k}-h`); if (h) h.focus({preventScroll: true}); }, 0);
}
function ldIdle(st, k){
  return ldStatus([{name: k === "sal" ? "Oracle Simphony" : "Business Central", state: "idle", label: "Not loaded",
      note: "Opened for one case: only its own section was read. This one is read when you open it."}])
    + `<p style="margin:0 0 4px"><button type="button" class="mini dark" data-ldopen="${k}">Show ${LD_N[k].toLowerCase()}</button></p>`;
}
function ldDraw(again){
  const st = LD.st; if (!st) return;
  const c = st.ctx, id = st.id;
  let order = (LD_ORDER[c.from] || LD_ORDER.finance).slice();
  if (st.o.first && order.includes(st.o.first)) order = [st.o.first, ...order.filter(k => k !== st.o.first)];
  const ids = [id.ref ? `Simphony ${id.ref}` : "", id.dept ? `BC department ${id.dept}` : "", id.bc ? `BC location ${id.bc}` : ""].filter(Boolean).join(" · ");
  const cur = c.currency || ["inv", "pur", "fin", "sal"].map(k => st[k] && st[k].d && st[k].d.currency).find(Boolean) || "";
  const sub = `<span data-no-i18n>${esc(c.company)} · ${esc(Pulse.std.range(c.a, c.b))}${c.cmp ? ` ${Pulse.std.lang() === "sq" ? "kundrejt" : "vs"} ${esc(Pulse.std.range(c.cmp[0], c.cmp[1]))}` : ""}${cur ? ` · ${esc(cur)}` : ""}</span>`
    + (ids ? ` · ${esc(ids)}` : "") + (c.held ? ` · <span class="std-part">Last successful read</span>` : "");
  const draw = k => k === "pur" ? ldPur(st) : !LD.cfg.sections[k] ? ldLink(st, k) : st.open[k] === false ? ldIdle(st, k) : LD.cfg.sections[k].draw(st);
  // opened from the Action Center: the way back to the same case (its tab, filters and the case open)
  const back = st.o.ret ? `<button type="button" class="close" data-ldret="1">← Action Center</button>` : "";
  const sec = k => `<section class="ld-sec" id="ld-${k}" aria-labelledby="ld-${k}-h"><h3 id="ld-${k}-h" tabindex="-1">${LD_T[k]}</h3>${draw(k)}</section>`;
  Pulse.pop({title: esc(id.name || "Location"), label: id.name || "Location", sub, replace: again && st.drawn,
    focus: again ? null : `#ld-${order[0]}-h`,
    actions: back + `<nav class="ld-nav" aria-label="Sections">${order.map(k => `<button type="button" class="close" data-ldgo="${k}">${LD_N[k]} ›</button>`).join("")}</nav>`,
    body: order.map(sec).join("")});
  st.drawn = true;
}
// a section another tower draws: the same dialog there, for this place and these dates
function ldLink(st, k){
  const c = st.ctx, id = st.id, o = st.o, p = new URLSearchParams();
  const key = o.bc ? ["bc", o.bc] : o.ref ? ["ref", o.ref] : o.dept ? ["dept", o.dept] : ["any", o.any];
  p.set(key[0], key[1]); p.set("first", k); p.set("company", c.company || ""); p.set("from", c.a || ""); p.set("to", c.b || "");
  if (c.cmp) { p.set("vs_from", c.cmp[0]); p.set("vs_to", c.cmp[1]); }
  if (c.currency) p.set("cur", c.currency);
  if (o.ret) p.set("ret", o.ret);
  if (id.name) p.set("name", id.name);
  return ldStatus([{name: k === "sal" ? "Oracle Simphony" : "Business Central", state: "idle", label: "In the Finance tower",
      note: "This section is shown in the Finance tower, for the same location and dates. It is not read from here."}])
    + `<p style="margin:0 0 4px"><a class="mini" href="${esc(LD.cfg.fin)}#loc=${esc(p.toString())}" data-ldlink="${k}">Open in the Finance tower ›</a></p>`;
}
// another tower's link (#loc=…): the dialog for that place and those dates, with the section asked for first
function ldFromHash(){
  const h = location.hash || "";
  if (!/^#loc=/.test(h)) return false;
  const p = new URLSearchParams(h.slice(5));
  try { history.replaceState(null, "", location.pathname + location.search); } catch (e) {}
  const a = p.get("from"), b = p.get("to"), vs = p.get("vs_from") && p.get("vs_to") ? [p.get("vs_from"), p.get("vs_to")] : null;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(a || "") || !/^\d{4}-\d{2}-\d{2}$/.test(b || "") || !(p.get("bc") || p.get("ref") || p.get("dept") || p.get("any"))) return false;
  const first = p.get("first") || "";
  const from = {fin: "finance", sal: "sales", inv: "inventory", pur: "purchasing"}[first] || "finance";
  locOpen({bc: p.get("bc") || "", ref: p.get("ref") || "", dept: p.get("dept") || "", any: p.get("any") || "", name: p.get("name") || "",
    from, first, ret: p.get("ret") || "",
    ctx: {from, company: p.get("company") || "", a, b, cmp: vs, mode: "range", period: `${a}..${b}`, compare: "prior", currency: p.get("cur") || "", held: false, link: true}});
  return true;
}
document.addEventListener("click", e => {
  const b = e.target.closest("[data-ldgo]");
  if (b) {
    if (LD.st && LD.st.open[b.dataset.ldgo] === false) ldOpenSec(b.dataset.ldgo);
    const h = document.getElementById(`ld-${b.dataset.ldgo}-h`); if (!h) return;
    h.scrollIntoView({block: "start", behavior: "smooth"}); h.focus({preventScroll: true});
    return;
  }
  const op = e.target.closest("[data-ldopen]"); if (op) { ldOpenSec(op.dataset.ldopen); return; }
  if (e.target.closest("[data-ldret]") && LD.st) { ldBack(LD.st.o.ret); return; }
  if (e.target.closest("[data-ldread]")) { if (LD.st) ldPurLoad(LD.st, true); return; }
  const d = e.target.closest("[data-lddetail]");
  if (d && LD.cfg.detail) { const code = d.dataset.lddetail; document.querySelectorAll(".pl-bd.show").forEach(x => x.classList.remove("show")); LD.cfg.detail(code); }
});

// back to the Action Center: the page it came from when it is that one (the browser keeps its state), else the Action
// Center opened on the same tab, filters and case (#ret=…: data it reads, never an address)
function ldBack(ret){
  let fromAc = false;
  try { fromAc = !!document.referrer && new URL(document.referrer).origin === location.origin && /^\/actions(\.html)?$/.test(new URL(document.referrer).pathname); } catch (e) {}
  if (fromAc && history.length > 1) history.back();
  else location.href = "/actions#ret=" + encodeURIComponent(ret || "");
}
// ---------------------------------------------------------------- Purchasing · Business Central
// The purchases of the BC location of the place for the dates in view, read only when this section is opened.
function ldPurCode(st){
  const id = st.id;
  if (id.state === "unread") return st.o.bc || "";       // opened by its BC location: the registry is not needed for it
  return id.bc || "";
}
function ldPurQ(st, read){
  const c = st.ctx, p = new URLSearchParams(), vs = ldVs(c);
  p.set("company", c.company); p.set("location", ldPurCode(st)); p.set("from", c.a); p.set("to", c.b);
  if (vs) { p.set("vs_from", vs[0]); p.set("vs_to", vs[1]); }
  if (read) p.set("read", "1");
  return p.toString();
}
function ldPurOpen(){
  const st = LD.st; if (!st || st.open.pur) return;
  st.open.pur = true; ldDraw(true); ldPurLoad(st, false);
  setTimeout(() => { const h = document.getElementById("ld-pur-h"); if (h) h.focus({preventScroll: true}); }, 0);
}
async function ldPurLoad(st, read){
  const id = st.id, seq = st.seq;
  if (id.state === "reading") return;
  if (!LD.cfg.canPur() || !ldPurCode(st) || (id.state !== "unread" && ldUnclear(id, "bc"))) { ldDraw(true); return; }
  const q = ldPurQ(st, false);
  if (!read && LD.got["pur" + q]) { st.pur = {d: LD.got["pur" + q]}; ldDraw(true); return; }
  st.pur = {reading: true, d: st.pur.d}; ldDraw(true);
  for (let ask = read; ; ask = false) {
    let j;
    try { j = await ldJSON(await fetch(LD.cfg.pur + "?" + ldPurQ(st, ask))); }
    catch (e) { j = {error: e.message}; }
    if (seq !== LD.seq) return;
    if (j.error) { st.pur = {d: j}; break; }
    st.pur = {d: j, reading: !!j.pending};
    if (!j.pending) {
      // an authorised answer for the same company, place and dates is used again while the page is open
      if (j.spend && j.spend.state === "ok" && j.orders && ["ok", "failed"].includes(j.orders.state)) LD.got["pur" + q] = j;
      break;
    }
    ldDraw(true);
    await new Promise(res => setTimeout(res, 4000));
    if (seq !== LD.seq || !document.querySelector(".pl-bd.show #ld-pur")) return;
  }
  ldDraw(true);
}
function ldPur(st){
  const id = st.id, s = st.pur, code = ldPurCode(st), C = st.ctx.currency || "";
  const head = (state, label, note, at) => ldStatus([{name: "Business Central", state, label, note, at}]);
  if (id.state === "reading") return head("reading", null, "Finding the location in the registry…");
  if (id.state === "unread" && !st.o.bc) return head("unavailable", "Not read", `The registry could not be read (${id.error}).`);
  const u = id.state === "unread" ? "" : ldUnclear(id, "bc"); if (u) return head("partial", "Link not clear", u);
  if (!code) return head("unavailable", "Not configured", "This location has no BC location code in the registry (Settings → Location intelligence), so its purchases cannot be shown here.");
  if (!LD.cfg.canPur()) return head("unavailable", "Not in your role", "Your role does not include Purchasing.");
  if (!st.open.pur) return head("idle", "Not loaded", "Purchases are read only when this section is opened, from what the Purchasing tower already holds.")
    + `<p style="margin:0 0 4px"><button type="button" class="mini dark" data-ldopen="pur">Show purchases</button></p>`;
  const d = s.d;
  if (!d) return head("reading", null, "Reading the purchases of this location…");
  if (d._status === 403 || d.access) return head("unavailable", d.access === "location" || d.access === "company" ? "Not shown" : "Not in your role",
    d.access ? d.error : "Your role does not include Purchasing.");
  if (d.error) return head("unavailable", "Not read", d.error);
  const per = Pulse.std.vs(d.period, d.compare), CUR2 = d.currency || C, sp = d.spend || {}, or = d.orders || {};
  const money = v => `${fmt(v)} <small>${esc(CUR2)}</small>`;
  const readBtn = `<p style="margin:0 0 4px"><button type="button" class="mini dark" data-ldread="pur"${s.reading ? " disabled" : ""}>${s.reading ? "Reading from Business Central…" : "Read from Business Central"}</button></p>`;
  if (sp.state !== "ok") {
    const long = (d.days || 0) > 62;
    const busy = s.reading || d.pending;
    return head(busy ? "reading" : "unavailable", busy ? null : "Not read yet", [per,
        busy ? `reading the purchases of ${code} in the background; the dialog stays usable` : "the Purchasing tower has not read these dates yet; nothing was read on opening",
        long ? `a period of ${d.days} days: its first read takes a few minutes` : "", d.read_error ? `the last read failed: ${d.read_error}` : ""].filter(Boolean).join(" · "))
      + (busy ? "" : readBtn);
  }
  const cmp = sp.compare || {};
  const partial = cmp.state === "not_held" || cmp.state === "pending" || or.state === "failed" || or.state === "not_held" || or.state === "pending";
  const vsTxt = `${Pulse.std.lang() === "sq" ? "kundrejt" : "vs"} ${Pulse.std.range(d.compare[0], d.compare[1])}`;
  const spendSub = cmp.state === "ok" ? Pulse.std.delta(sp.cur, cmp.prev, "down", vsTxt)
    : cmp.state === "none" ? `<span class="std-d flat">no comparison</span> <span class="std-vs">nothing bought at ${esc(code)} in <span data-no-i18n>${esc(Pulse.std.range(d.compare[0], d.compare[1]))}</span></span>`
    : `<span class="std-d flat">no comparison</span> <span class="std-vs">the comparison dates are not read yet</span>`;
  const tiles = [
    {l: "Purchase spend", v: money(sp.cur), s: spendSub},
    {l: "Documents · items", v: `${fmt(sp.documents)} · ${fmt(sp.items)}`, s: `${fmt(sp.lines)} lines posted at ${esc(code)}`},
    {l: "Price rises", v: sp.price_up && sp.price_up[0] ? `+${money(sp.price_up[1])}` : sp.price_up ? "0" : "Not read",
      s: sp.price_up ? `${fmt(sp.price_up[0])} items dearer than in the comparison` : "the comparison dates are not read yet", cls: sp.price_up ? (sp.price_up[1] > 0 ? "up" : "") : "std-nr"}];
  const top = (sp.top_items || []).filter(x => x && x[0]);
  const items = top.length ? Pulse.panel("Largest items at this location", Pulse.list([["Item"], ["Spend", 1]], top.map(x => ({cells: [esc(x[0]), fmt(x[1])]})))) : "";
  // the orders: their state when they were read, apart from the spend of the period
  let orders;
  if (or.state === "ok") {
    const other = Object.entries(or.other_currencies || {}).map(([k, v]) => ` + ${fmt(v)} ${esc(k)}`).join("");
    orders = `<h4 class="ld-h4">Open orders · as Business Central holds them at <span data-no-i18n>${esc(Pulse.std.at(or.as_of))}</span></h4>`
      // the time of the state goes with each figure, so the export carries it too
      + Pulse.tiles([{l: "Open purchase orders", v: fmt(or.open), s: `${money(or.value)}${other} · as of ${esc(Pulse.std.at(or.as_of))}`},
        {l: "Received, not invoiced", v: money(or.awaiting), s: `${fmt(or.awaiting_orders)} order${or.awaiting_orders === 1 ? "" : "s"} · as of ${esc(Pulse.std.at(or.as_of))}`, cls: or.awaiting > 0 ? "warn" : ""}])
      + (or.left_out ? `<p class="hint" style="margin:0 0 8px">${or.left_out === 1 ? "1 order with lines at other locations, or with no location, is left out: its value is not this location's alone."
        : `${fmt(or.left_out)} orders with lines at other locations, or with no location, are left out: their value is not this location's alone.`}</p>` : "");
  } else {
    orders = `<h4 class="ld-h4">Open orders</h4><p class="hint" style="margin:0 0 8px">${or.state === "failed" ? `Not read: ${esc(String(or.error || "Business Central did not answer").replace(/\.+$/, ""))}. The orders are not shown, not zero.`
      : or.state === "pending" ? "Reading the orders…" : "Not read yet: they are read with the button below."}</p>`;
  }
  const note = `${per} · ${CUR2} · spend is the lines posted at ${code}: an invoice shared with other locations adds only its own lines here`;
  return head(s.reading ? "reading" : partial ? "partial" : "ok", null, note, sp.read_at)
    + Pulse.tiles(tiles) + orders + items
    + (or.state !== "ok" && or.state !== "pending" || cmp.state === "not_held" ? readBtn : "")
    + (LD.cfg.detail ? `<p style="margin:4px 0 0"><button type="button" class="mini" data-lddetail="${esc(code)}">Purchases in detail ›</button></p>` : "");
}
