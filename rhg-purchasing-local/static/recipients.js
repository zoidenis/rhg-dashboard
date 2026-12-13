// Email recipients by company and location — the same card in Finance and Purchasing → Settings.
// One directory for both towers, kept in Purchasing next to the mail server: for every company the people
// in each role, a row for the whole group added to every company, people for single locations of a
// company, and which roles each report goes to. A location with its own people gets, for the reports
// that can be cut by location, an email of that location only.
// The tower's page holds <div class="card" id="rcCard" data-header="RHG-Finance"></div> and calls rcLoad().
(function () {
  const box = document.getElementById("rcCard");
  if (!box) return;
  const HDR = box.dataset.header || "";
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const allowed = () => typeof can !== "function" || can("settings");
  const RE = /^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$/;
  const parse = t => String(t || "").split(/[,;\s]+/).map(x => x.trim()).filter(Boolean);
  const SEP = " · ";
  let D = null, pick = "", codes = {}, view = "company", person = "", scopes = [""];

  const css = document.createElement("style");
  css.textContent = `
#rcCard details.rc-co{border:1px solid var(--line);border-radius:10px;margin:0 0 8px;background:var(--card)}
#rcCard details.rc-co>summary{cursor:pointer;padding:10px 12px;display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;list-style:none}
#rcCard details.rc-co>summary::-webkit-details-marker{display:none}
#rcCard details.rc-co>summary::before{content:"▸";color:var(--sub);font-size:11px}
#rcCard details.rc-co[open]>summary::before{content:"▾"}
#rcCard details.rc-co>summary span{font-size:11.5px;color:var(--sub);font-weight:400}
#rcCard details.rc-co .formgrid{padding:0 12px 4px;margin-bottom:8px}
#rcCard .rc-locs{margin:0 12px 12px;padding:10px 0 0;border-top:1px dashed var(--line)}
#rcCard .rc-locs details.rc-co{background:var(--bg)}
#rcCard .rc-locs .formgrid{padding:0 12px 4px}
#rcCard .rc-sub{font-size:12px;color:var(--sub);margin:0 0 8px}
#rcCard .rc-add{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
#rcCard .rc-add select,#rcCard .rc-add input{padding:6px 8px;border:1px solid var(--line);border-radius:8px;background:var(--bg);font:inherit;font-size:12.5px}
#rcCard .rc-bad input{border-color:var(--up);background:var(--up-bg)}
#rcCard table.rc-m th,#rcCard table.rc-m td{white-space:nowrap}
#rcCard table.rc-m td:first-child{white-space:normal;min-width:150px;max-width:230px}
#rcCard table.rc-m td select{padding:4px 6px;border:1px solid var(--line);border-radius:7px;background:var(--bg);font:inherit;font-size:12px}
#rcCard table.rc-m td select.to{background:var(--down-bg);color:var(--down);font-weight:600}
#rcCard table.rc-m td select.cc{background:var(--warn-bg);color:var(--warn);font-weight:600}
#rcCard .rc-h{font-size:14px;margin:18px 0 4px}
#rcCard .rc-gen{color:var(--sub);font-style:italic}
/* the reports: one line each, its roles and people as chips; Edit opens its roles and people under it */
#rcCard .rc-grp{font-size:10.5px;font-weight:700;letter-spacing:.07em;text-transform:uppercase;color:var(--sub);margin:12px 0 6px}
#rcCard details.rc-rep{border:1px solid var(--line);border-radius:10px;margin:0 0 6px;background:var(--card)}
#rcCard details.rc-rep>summary{cursor:pointer;list-style:none;padding:10px 12px;display:grid;grid-template-columns:minmax(180px,260px) 1fr auto;gap:6px 14px;align-items:start}
#rcCard details.rc-rep>summary::-webkit-details-marker{display:none}
#rcCard details.rc-rep>summary:focus-visible{outline:2px solid var(--rhg-primary,#0c475e);outline-offset:-2px;border-radius:10px}
#rcCard details.rc-rep[open]>summary{border-bottom:1px solid var(--line)}
#rcCard .rc-rn b{font-size:13.5px}#rcCard .rc-rn .meta{font-size:11.5px}
#rcCard .rc-side{display:flex;flex-direction:column;gap:4px;font-size:12px}
#rcCard .rc-side>div{display:flex;gap:4px;flex-wrap:wrap;align-items:center}
#rcCard .rc-side .k{font-size:10.5px;font-weight:700;color:var(--sub);min-width:22px}
#rcCard .chip{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;border-radius:999px;padding:2px 9px;background:var(--bg);border:1px solid var(--line);white-space:nowrap}
#rcCard .chip.to{background:var(--down-bg);color:var(--down);border-color:transparent;font-weight:600}
#rcCard .chip.cc{background:var(--warn-bg);color:var(--warn);border-color:transparent;font-weight:600}
#rcCard .chip.a{border:1px dashed currentColor}
#rcCard .rc-rep2{border:1px solid var(--line);border-radius:10px;margin:0 0 8px;background:var(--card);padding:10px 12px}
#rcCard .rc-rh{display:flex;justify-content:space-between;gap:10px;align-items:baseline;flex-wrap:wrap;margin:0 0 6px}
#rcCard .rc-rh b{font-size:13.5px}
#rcCard .lnk{all:unset;cursor:pointer;color:var(--rhg-primary,#0c475e);font-weight:600;font-size:12px}
#rcCard .lnk:focus-visible{outline:2px solid var(--rhg-primary,#0c475e);outline-offset:2px;border-radius:4px}
#rcCard .rc-line{display:flex;gap:5px;flex-wrap:wrap;align-items:center;margin:4px 0}
#rcCard .rc-line .k{font-size:10.5px;font-weight:700;color:var(--sub);min-width:24px}
#rcCard .rc-line .k.wide{min-width:0;font-weight:600;font-size:11.5px;margin-right:4px}
#rcCard .pc{display:inline-flex;align-items:center;border-radius:999px;font-size:12px;border:1px solid transparent;overflow:hidden}
#rcCard .pc.to{background:var(--down-bg);color:var(--down)}#rcCard .pc.cc{background:var(--warn-bg);color:var(--warn)}
#rcCard .pc .sw{all:unset;cursor:pointer;padding:3px 4px 3px 10px;font-weight:600;display:inline-flex;gap:5px;align-items:baseline}
#rcCard .pc .sw small{font-weight:400;opacity:.8;font-size:10.5px}
#rcCard .pc .x{all:unset;cursor:pointer;padding:3px 9px 3px 5px;font-size:14px;line-height:1;opacity:.7}
#rcCard .pc .x:hover,#rcCard .pc .x:focus-visible{opacity:1}
#rcCard .pc button:focus-visible{outline:2px solid currentColor;outline-offset:-2px;border-radius:999px}
#rcCard .pc.off{all:unset;cursor:pointer;display:inline-flex;gap:4px;font-size:12px;padding:2px 9px;border-radius:999px;border:1px dashed var(--line);color:var(--sub);text-decoration:line-through}
#rcCard .pc.off:hover{text-decoration:none;color:var(--ink)}
#rcCard .add input{border:1px dashed var(--line);background:transparent;border-radius:999px;padding:3px 10px;font:inherit;font-size:12px;width:150px}
#rcCard .add input:focus{outline:none;border-style:solid;border-color:var(--rhg-primary,#0c475e);width:220px;background:var(--card)}
#rcCard .rc-note{font-size:12px;color:var(--sub);font-style:italic;margin:2px 0}
#rcCard details.rc-locd{margin:4px 0 0}
#rcCard details.rc-locd>summary{cursor:pointer;font-size:12px;color:var(--sub)}
#rcCard .rc-off{display:flex;gap:5px;flex-wrap:wrap;align-items:center;margin:4px 0 0}
#rcCard .rc-scope{display:inline-flex;gap:6px;align-items:center;font-size:12.5px;color:var(--sub);font-weight:400}
#rcCard .rc-ms{position:relative;display:inline-block;max-width:100%}
#rcCard .rc-ms>summary{list-style:none;cursor:pointer;display:inline-flex;gap:8px;align-items:center;padding:6px 10px;border:1px solid var(--line);border-radius:8px;background:var(--card);font-size:13px;color:var(--ink);font-weight:600;max-width:min(560px,80vw)}
#rcCard .rc-ms>summary span:first-child{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#rcCard .rc-ms>summary::-webkit-details-marker{display:none}
#rcCard .rc-ms>summary:focus-visible{outline:2px solid var(--rhg-primary,#0c475e);outline-offset:1px}
#rcCard .rc-ms .car{color:var(--sub);font-size:11px}
#rcCard .rc-ms-pop{position:absolute;z-index:30;top:calc(100% + 4px);left:0;width:340px;max-width:86vw;background:var(--card);border:1px solid var(--line);border-radius:10px;box-shadow:0 12px 30px rgba(0,0,0,.18);padding:8px}
#rcCard .rc-ms-pop input[type=search]{width:100%;box-sizing:border-box;padding:6px 9px;border:1px solid var(--line);border-radius:8px;background:var(--bg);font:inherit;font-size:13px;margin:0 0 6px}
#rcCard .rc-ms-list{max-height:320px;overflow:auto}
#rcCard .rc-ms-list label{display:flex;gap:8px;align-items:center;padding:5px 6px;border-radius:6px;font-size:13px;color:var(--ink);font-weight:400;cursor:pointer}
#rcCard .rc-ms-list label:hover{background:var(--bg)}
#rcCard .rc-ms-list label.co{font-weight:600;margin-top:4px}
#rcCard .rc-ms-list label.loc{padding-left:24px}
#rcCard .rc-ms-list label.all{border-bottom:1px solid var(--line);border-radius:0;padding-bottom:7px;margin-bottom:2px}
#rcCard .rc-ms-list label[hidden]{display:none}
#rcCard .rc-ms-foot{display:flex;justify-content:space-between;border-top:1px solid var(--line);margin-top:6px;padding-top:6px}
#rcCard .rc-dim{opacity:.6}
#rcCard .chip.p{font-weight:600}#rcCard .chip.p::before{content:"@";opacity:.6}
#rcCard .rc-cnt{font-size:11.5px;color:var(--sub);text-align:right;white-space:nowrap}
#rcCard .rc-cnt .ed{color:var(--rhg-primary,#0c475e);font-weight:600}
#rcCard .rc-ed{padding:10px 12px 12px}
#rcCard .rc-roles{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:6px 14px;margin:4px 0 10px}
#rcCard .rc-role{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:4px 0;border-bottom:1px dashed var(--line);font-size:12.5px}
#rcCard .rc-role .meta{font-size:11px}
#rcCard .seg{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden;flex-shrink:0}
#rcCard .seg button{all:unset;cursor:pointer;font-size:11.5px;font-weight:600;padding:3px 9px;color:var(--sub)}
#rcCard .seg button+button{border-left:1px solid var(--line)}
#rcCard .seg button:focus-visible{outline:2px solid var(--rhg-primary,#0c475e);outline-offset:-2px}
#rcCard .seg button[aria-pressed="true"].v-to{background:var(--down-bg);color:var(--down)}
#rcCard .seg button[aria-pressed="true"].v-cc{background:var(--warn-bg);color:var(--warn)}
#rcCard .seg button[aria-pressed="true"].v-{background:var(--bg);color:var(--ink)}
#rcCard .seg button:disabled{cursor:not-allowed;opacity:.6}
#rcCard .rc-ex{display:grid;grid-template-columns:1fr 1fr;gap:8px 14px;margin:0 0 10px}
#rcCard .rc-ex label{display:flex;flex-direction:column;gap:3px;font-size:11.5px;color:var(--sub)}
#rcCard .rc-ex input{padding:6px 8px;border:1px solid var(--line);border-radius:8px;background:var(--bg);font:inherit;font-size:12.5px}
#rcCard .rc-sm{font-size:11px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:var(--sub);margin:10px 0 4px}
#rcCard .rc-view{display:inline-flex;border:1px solid var(--line);border-radius:9px;overflow:hidden}
#rcCard .rc-view button{all:unset;cursor:pointer;font-size:12.5px;padding:5px 11px}
#rcCard .rc-view button[aria-pressed="true"]{background:var(--rhg-primary,#0c475e);color:#fff;font-weight:600}
@media (max-width:760px){
  #rcCard details.rc-rep>summary{grid-template-columns:1fr}
  #rcCard .rc-cnt{text-align:left}
  #rcCard .rc-ex{grid-template-columns:1fr}
}
#rcCard .rc-tag{display:inline-block;font-size:10.5px;padding:1px 6px;border-radius:6px;background:var(--down-bg);color:var(--down);font-weight:600;margin-left:4px}
@media (max-width:640px){
  #rcCard table#rcWho tr{display:block;border-bottom:1px solid var(--line);padding:6px 0}
  #rcCard table#rcWho tr:first-child{display:none}
  #rcCard table#rcWho td{display:block;border:0;padding:2px 4px}
  #rcCard table#rcWho td:first-child{font-weight:600}
  #rcCard table#rcWho td[data-l]::before{content:attr(data-l) " ";color:var(--sub);font-size:11px;font-weight:600}
}`;
  document.head.appendChild(css);

  async function load() {
    box.querySelector("#rcMsg") && (box.querySelector("#rcMsg").textContent = "Reading…");
    try {
      const r = await fetch("/api/recipients");
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || r.status);
      D = j; D.locations = D.locations || {}; render();
      if (j.error) msg(j.error);
    } catch (e) { box.innerHTML = `<h2>Email recipients by company</h2><p class="hint">Could not read: ${esc(e.message)}</p>`; }
  }
  const msg = t => { const m = box.querySelector("#rcMsg"); if (m) m.textContent = t; };
  const ci = (obj, k) => { const key = Object.keys(obj || {}).find(x => x.toUpperCase() === String(k).toUpperCase()); return key; };

  // the companies on screen: Business Central's companies, and any kept that BC no longer lists
  function companies() {
    const seen = new Set(), out = [];
    for (const c of [...(D.companies || []), ...Object.keys(D.people || {}), ...Object.keys(D.locations || {})]) {
      if (!c || c === D.group || seen.has(c.toUpperCase())) continue;
      seen.add(c.toUpperCase()); out.push(c);
    }
    return out;
  }
  const row = c => { const k = ci(D.people, c); return k ? D.people[k] : {}; };
  const locsOf = c => { const k = ci(D.locations, c); return k ? D.locations[k] : {}; };
  // the restaurants of the registry (Finance → Location intelligence) of a company: {key, name}; the key is the
  // restaurant's BC location code (else its department or Simphony reference), so both towers find it
  const restOf = c => { const k = ci(D.restaurants, c); return k ? D.restaurants[k] : []; };
  const lname = (c, l) => { const r = restOf(c).find(x => x.key.toUpperCase() === String(l).toUpperCase()); return r && r.name !== l ? `${r.name} (${l})` : l; };
  function addOptions(c) {
    const have = Object.keys(locsOf(c)).map(x => x.toUpperCase());
    const rs = restOf(c).filter(x => !have.includes(x.key.toUpperCase()));
    const rk = restOf(c).map(x => x.key.toUpperCase());
    const other = (codes[c] || []).filter(x => !have.includes(x.toUpperCase()) && !rk.includes(x.toUpperCase()));
    const head = rs.length || other.length ? (rs.length ? "Add a restaurant or location…" : "Add a location…") : (codes[c] ? "No locations read" : "Add a location…");
    return `<option value="">${head}</option>`
      + (rs.length ? `<optgroup label="Restaurants">${rs.map(x => `<option value="${esc(x.key)}">${esc(x.name)}${x.name !== x.key ? " · " + esc(x.key) : ""}</option>`).join("")}</optgroup>` : "")
      + (other.length ? `<optgroup label="${rs.length ? "Other BC locations" : "BC locations"}">${other.map(x => `<option>${esc(x)}</option>`).join("")}</optgroup>` : "");
  }
  const filled = p => (D.roles || []).filter(r => parse(p[r.key]).length);
  const roleInputs = (p, attrs) => `<div class="formgrid">${(D.roles || []).map(r => `<label class="field">${esc(r.label)}<input ${attrs} data-role="${esc(r.key)}" value="${esc(p[r.key] || "")}"></label>`).join("")}</div>`;
  const summary = p => { const f = filled(p); return f.length ? `${f.length} role${f.length > 1 ? "s" : ""} · ${f.map(r => esc(r.label.split(SEP)[0])).join(", ")}` : "nobody yet"; };

  // ---- the reports: one line each (its roles and people by name as chips, who gets it), Edit opens it
  const short = r => r.label.split(SEP)[0];
  const dirD = () => ({people: D.people || {}, locations: D.locations || {}, routing: D.routing || {}});
  // roles of Administration (pulse accounts, identity): an account gets the company's email when its access holds the
  // whole company, a location's email when it is limited to some locations of it (the servers' _covers)
  const U = x => String(x || "").trim().toUpperCase();
  function covers(sc, c, l) {
    const comps = (sc || {}).companies ?? "*";
    if (comps !== "*" && !comps.map(U).includes(U(c))) return false;
    const L = Object.entries((sc || {}).locations || {}).find(([k]) => U(k) === U(c)), locs = L ? L[1] : "*";
    return !l ? locs === "*" : locs !== "*" && locs.map(U).includes(U(l));
  }
  const adminEm = (roles, c, l) => roles.flatMap(r => ((D.admin_people || {})[r] || []).filter(a => a.email && covers(a.scope, c, l)).map(a => a.email.toLowerCase()));
  function adminLocs(rep, c) {
    const R = route(rep), out = new Set();
    [...R.admin.to, ...R.admin.cc].forEach(r => ((D.admin_people || {})[r] || []).forEach(a => {
      const L = Object.entries((a.scope || {}).locations || {}).find(([k]) => U(k) === U(c));
      if (L && L[1] !== "*" && covers(a.scope, c, L[1][0])) L[1].forEach(x => out.add(x)); }));
    return [...out];
  }
  const byLocs = (rep, c) => Object.keys(route(rep).by).filter(k => k.includes("|") && U(k.split("|")[0]) === U(c)).map(k => k.split("|")[1]);
  const locsFor = (rep, c) => { const have = Object.keys(locsOf(c)), up = have.map(U), out = [...have];
    [...adminLocs(rep, c), ...byLocs(rep, c)].forEach(l => { if (!up.includes(U(l))) { up.push(U(l)); out.push(l); } });
    return out.sort(); };
  const byOf = (R, c, l) => { const k = U(c) + (l ? "|" + U(l) : ""); const f = Object.keys(R.by || {}).find(x => U(x) === k); return f ? R.by[f] : {to: [], cc: [], exclude: []}; };
  const REPOPEN = new Set();
  const route = k => { const R = (D.routing || {})[k] = (D.routing || {})[k] || {to: [], cc: []}; R.extra = R.extra || {to: [], cc: []};
    R.admin = R.admin || {to: [], cc: []}; R.exclude = R.exclude || []; R.by = R.by || {}; return R; };
  // ---- a report: the people who get it, To and Cc, as names; × takes one off, + Add puts one on, a click on a name
  // moves it between To and Cc. Every change is saved at once. The roles behind the names stay under "Roles".
  const nameOf = e => (D.names || {})[String(e).toLowerCase()] || e;
  function whyOf(rep, email, c, l) {
    const R = route(rep), me = String(email).toLowerCase(), out = [], roles = D.roles || [];
    const P = {}; Object.entries(D.people || {}).forEach(([k, v]) => P[U(k)] = v);
    const row = l ? ((locsOf(c) || {})[Object.keys(locsOf(c)).find(k => U(k) === U(l))] || {}) : null;
    const inRow = (rw, role) => parse((rw || {})[role]).some(x => x.toLowerCase() === me);
    [...R.to, ...R.cc].forEach(role => { const lab = short(roles.find(r => r.key === role) || {label: role});
      if (l ? inRow(row, role) : inRow(P[U(c)], role) || inRow(P[U(D.group || "*")], role)) out.push(lab); });
    [...R.admin.to, ...R.admin.cc].forEach(role => { if (((D.admin_people || {})[role] || []).some(a => (a.email || "").toLowerCase() === me && covers(a.scope, c, l || ""))) out.push(role); });
    if (!l && (R.extra.to.includes(me) || R.extra.cc.includes(me))) out.push("by name");
    return out;
  }
  function getters(rep) {
    // {email: {side, cos: [companies]}} of the company emails; a person To in one company and Cc in another shows in To
    const dir = dirD(), out = {};
    companies().forEach(c => { const r = resolve(dir, rep.key, [c]); if (!r) return;
      [["to", r.to], ["cc", r.cc]].forEach(([side, L]) => L.forEach(e => { const k = e.toLowerCase(), o = out[k] = out[k] || {side, cos: []};
        if (side === "to") o.side = "to"; if (!o.cos.includes(c)) o.cos.push(c); })); });
    return out;
  }
  function pchip(rep, email, side, where, why) {
    const ok = allowed(), n = nameOf(email);
    const tip = `${email}${where ? " · " + where : ""}${why.length ? " · " + why.join(", ") : ""}`;
    return `<span class="pc ${side}" title="${esc(tip)}"><button type="button" class="sw" data-sw="${esc(rep.key)}" data-email="${esc(email)}" data-side="${side}"${ok ? "" : " disabled"} aria-label="${esc(n)}: move to ${side === "to" ? "Cc" : "To"}"><span data-no-i18n>${esc(n)}</span>${where ? `<small data-no-i18n>${esc(where)}</small>` : ""}</button>${ok ? `<button type="button" class="x" data-x="${esc(rep.key)}" data-email="${esc(email)}" aria-label="Take ${esc(n)} off ${esc(rep.label)}">×</button>` : ""}</span>`;
  }
  // the scopes the people are shown and changed for, one or several: every company's email (""), a company ("SALT")
  // or a restaurant's own email ("SALT|LIFT")
  const sCo = sc => sc.split("|")[0], sLoc = sc => sc.includes("|") ? sc.split("|")[1] : "";
  const sLabel = sc => !sc ? "every company" : sLoc(sc) ? sCo(sc) + SEP + lname(sCo(sc), sLoc(sc)) : sc;
  // the scopes that apply to a report: a restaurant's own email only for the reports cut by restaurant
  const scopesOf = rep => scopes.filter(sc => !sLoc(sc) || rep.by_location);
  function getters1(rep, sc) {
    if (!sc) return getters(rep);
    const dir = dirD(), r = sLoc(sc) ? resolveLoc(dir, rep.key, sCo(sc), sLoc(sc)) : resolve(dir, rep.key, [sCo(sc)]);
    const out = {}; if (r) { r.to.forEach(e => out[e.toLowerCase()] = {side: "to", cos: [sc]}); r.cc.forEach(e => out[e.toLowerCase()] = out[e.toLowerCase()] || {side: "cc", cos: [sc]}); }
    return out;
  }
  function scopeGetters(rep) {
    const out = {}, list = scopesOf(rep);
    list.forEach(sc => Object.entries(getters1(rep, sc)).forEach(([e, o]) => { const x = out[e] = out[e] || {side: o.side, cos: []};
      if (o.side === "to") x.side = "to"; o.cos.forEach(c => { if (!x.cos.includes(c)) x.cos.push(c); }); }));
    return out;
  }
  // how many places the people of a report are shown for (a name that does not get it in all of them says where)
  function placesOf(rep) { const list = scopesOf(rep); return list.length === 1 && !list[0] ? companies().length : list.length; }
  // what a change at one scope writes: the report's people by name and taken off (every company), or those of the scope
  function target1(R, sc) {
    if (!sc) return {to: R.extra.to, cc: R.extra.cc, exclude: R.exclude, set: (k, v) => { if (k === "exclude") R.exclude = v; else R.extra[k] = v; }};
    const key = Object.keys(R.by).find(x => U(x) === U(sc)) || sc;
    const b = R.by[key] = R.by[key] || {to: [], cc: [], exclude: []}; ["to", "cc", "exclude"].forEach(k => b[k] = b[k] || []);
    return {to: b.to, cc: b.cc, exclude: b.exclude, set: (k, v) => { b[k] = v; }};
  }
  const excludedOf = rep => [...new Set(scopesOf(rep).flatMap(sc => target1(route(rep.key), sc).exclude))];
  function repBlock(rep) {
    const R = route(rep.key), roles = D.roles || [], ok = allowed(), cos = companies(), G = scopeGetters(rep), all = placesOf(rep);
    if (!scopesOf(rep).length) { const co = [...new Set(scopes.map(sCo))].join(", ");
      return `<div class="rc-rep2 rc-dim" data-rep="${esc(rep.key)}"><div class="rc-rh"><div><b>${esc(rep.label)}</b> <span class="meta">${esc(rep.tower)}</span></div></div>
      <p class="rc-note">No restaurant email: it goes with ${esc(co)}'s email (choose ${esc(co)} above).</p></div>`; }
    const line = side => {
      const L = Object.entries(G).filter(([, o]) => o.side === side).sort((a, b) => nameOf(a[0]).localeCompare(nameOf(b[0])));
      return `<div class="rc-line"><span class="k">${side === "to" ? "To" : "Cc"}</span>
        ${L.map(([e, o]) => pchip(rep, e, side, o.cos.length < all ? o.cos.map(sLabel).join(", ") : "", [...new Set(o.cos.flatMap(c => whyOf(rep.key, e, sCo(c), sLoc(c))))])).join("")}
        ${ok ? `<span class="add"><input data-addp="${esc(rep.key)}" data-side="${side}" list="rcAcc" placeholder="+ Add a person" aria-label="Add a person to ${esc(rep.label)}, ${side === "to" ? "To" : "Cc"}" autocomplete="off"></span>` : ""}</div>`;
    };
    const dir = dirD();
    const locRows = rep.by_location && scopes.length === 1 && !scopes[0] ? cos.flatMap(c => locsFor(rep.key, c).map(l => [c, l, resolveLoc(dir, rep.key, c, l)])).filter(x => x[2]) : [];
    const opened = REPOPEN.has(rep.key), none = !Object.keys(G).length;
    return `<div class="rc-rep2" data-rep="${esc(rep.key)}">
      <div class="rc-rh"><div><b>${esc(rep.label)}</b> <span class="meta">${esc(rep.tower)}</span>${rep.by_location ? ` <span class="rc-tag">by location</span>` : ""}</div>
        <button type="button" class="lnk" data-roles="${esc(rep.key)}" aria-expanded="${opened}">${opened ? "Hide the roles" : "Roles"}</button></div>
      ${line("to")}${line("cc")}
      ${none ? `<p class="rc-note">${scopesOf(rep).every(sLoc) ? `Nobody yet: ${esc(scopesOf(rep).map(sLabel).join(", "))} get${scopesOf(rep).length > 1 ? "" : "s"} no email of its own; add a person to start one.` : "Nobody yet: it goes to the addresses set in its own card."}</p>` : ""}
      ${locRows.length ? `<details class="rc-locd"${OPENLOC.has(rep.key) ? " open" : ""} data-locd="${esc(rep.key)}"><summary>${locRows.length} restaurant${locRows.length > 1 ? "s" : ""} also get their own email: ${esc(locRows.map(([c, l]) => lname(c, l)).join(", "))}</summary>
        ${locRows.map(([c, l, x]) => `<div class="rc-line"><span class="k wide" data-no-i18n>${esc(c + SEP + lname(c, l))}</span>${x.to.map(e => pchip(rep, e, "to", "", whyOf(rep.key, e, c, l))).join("")}${x.cc.map(e => pchip(rep, e, "cc", "", whyOf(rep.key, e, c, l))).join("")}</div>`).join("")}</details>` : ""}
      ${excludedOf(rep).length ? `<div class="rc-off"><span class="meta">Taken off${scopes[0] || scopes.length > 1 ? " here" : ""}:</span> ${excludedOf(rep).map(e => `<button type="button" class="pc off" data-back="${esc(rep.key)}" data-email="${esc(e)}" title="${esc(e)} · put back"${ok ? "" : " disabled"}><span data-no-i18n>${esc(nameOf(e))}</span> ↺</button>`).join("")}</div>` : ""}
      ${opened ? `<div class="rc-ed">
        <p class="hint" style="margin:0 0 6px">The roles bring the people above, company by company (People by company and location, below) and the pulse accounts of the roles of Administration. A change here changes who gets this report.</p>
        <div class="rc-sm">Roles of the email list</div>
        <div class="rc-roles">${roles.map(r => { const v = R.to.includes(r.key) ? "to" : R.cc.includes(r.key) ? "cc" : "", n = holders(r.key);
          return `<div class="rc-role"><span>${esc(r.label)}<div class="meta">${n ? `${n} ${n === 1 ? "person" : "people"}` : "nobody in this role"}</div></span>
            <span class="seg" role="group" aria-label="${esc(rep.label)}: ${esc(r.label)}">${[["", "–"], ["to", "To"], ["cc", "Cc"]].map(([x, l]) =>
              `<button type="button" class="v-${x}" data-rep="${esc(rep.key)}" data-role="${esc(r.key)}" data-v="${x}" aria-pressed="${v === x}"${ok ? "" : " disabled"}>${l}</button>`).join("")}</span></div>`; }).join("")}</div>
        <div class="rc-sm">Roles of Administration · pulse accounts</div>
        ${(D.admin_roles || []).length ? `<div class="rc-roles">${D.admin_roles.map(a => { const v = R.admin.to.includes(a.name) ? "to" : R.admin.cc.includes(a.name) ? "cc" : "", n = ((D.admin_people || {})[a.name] || []).length;
          return `<div class="rc-role"><span><span data-no-i18n>${esc(a.name)}</span><div class="meta">${n ? `${n} account${n === 1 ? "" : "s"}` : "no account in this role"}${a.department ? " · " + esc(a.department) : ""}</div></span>
            <span class="seg" role="group" aria-label="${esc(rep.label)}: ${esc(a.name)}">${[["", "–"], ["to", "To"], ["cc", "Cc"]].map(([x, l]) =>
              `<button type="button" class="v-${x}" data-rep="${esc(rep.key)}" data-arole="${esc(a.name)}" data-v="${x}" aria-pressed="${v === x}"${ok ? "" : " disabled"}>${l}</button>`).join("")}</span></div>`; }).join("")}</div>`
          : `<p class="hint" style="margin:0 0 8px">The roles of Administration could not be read just now.</p>`}
        <div style="margin:8px 0 0"><button class="mini" data-repdef="${esc(rep.key)}"${ok ? "" : " disabled"}>Back to the suggested roles</button></div>
      </div>` : ""}</div>`;
  }
  const OPENLOC = new Set();
  let SCOPEOPEN = false;
  function scopeOptions() {
    // [[value, label, company]]: every company's email, each company, its restaurants (the list, the registry, those set by name)
    const cos = companies(), opts = [["", "Every company", ""]];
    cos.forEach(c => {
      opts.push([c, c, c]);
      const seen = new Set(), ls = [];
      const add = l => { if (l && !seen.has(U(l))) { seen.add(U(l)); ls.push(l); } };
      Object.keys(locsOf(c)).forEach(add); restOf(c).forEach(r => add(r.key));
      (D.reports || []).forEach(r => byLocs(r.key, c).forEach(add));
      ls.sort((a, b) => lname(c, a).localeCompare(lname(c, b))).forEach(l => opts.push([c + "|" + l, lname(c, l), c]));
    });
    scopes = scopes.filter(sc => opts.some(o => U(o[0]) === U(sc)));
    if (!scopes.length) scopes = [""];
    return opts;
  }
  function scopePicker() {
    const opts = scopeOptions(), on = v => scopes.some(sc => U(sc) === U(v));
    const text = scopes.length === 1 ? sLabel(scopes[0]).replace(/^every company$/, "Every company") : `${scopes.length} selected: ${scopes.map(sLabel).join(", ")}`;
    return `<details class="rc-ms" id="rcScopeBox"${SCOPEOPEN ? " open" : ""}><summary aria-label="Companies and restaurants"><span data-no-i18n>${esc(text)}</span><span class="car" aria-hidden="true">▾</span></summary>
      <div class="rc-ms-pop"><input type="search" id="rcScopeQ" placeholder="Find a company or restaurant" aria-label="Find a company or restaurant" autocomplete="off">
        <div class="rc-ms-list" role="group" aria-label="Companies and restaurants">${opts.map(([v, l, c]) => `<label class="${!v ? "all" : v.includes("|") ? "loc" : "co"}" data-k="${esc((c + " " + l).toLowerCase())}"><input type="checkbox" data-scope="${esc(v)}"${on(v) ? " checked" : ""}> <span data-no-i18n>${esc(l)}</span></label>`).join("")}</div>
        <div class="rc-ms-foot"><button type="button" class="lnk" data-scopeall="1">Every company</button><button type="button" class="lnk" data-scopedone="1">Done</button></div></div></details>`;
  }
  // the people that can be added: every pulse account with an email, and every address of the list
  function candidates() {
    const out = new Map();
    Object.entries(D.names || {}).forEach(([e, n]) => out.set(e.toLowerCase(), n));
    everyone().forEach(e => { if (!out.has(e)) out.set(e, nameOf(e)); });
    return [...out.entries()].sort((a, b) => String(a[1]).localeCompare(String(b[1])));
  }
  // how many different people hold a role, in every company and location
  function holders(role) {
    const dir = dirD(), out = new Set();
    Object.values(dir.people).forEach(p => parse(p[role]).forEach(e => out.add(e.toLowerCase())));
    Object.values(dir.locations).forEach(L => Object.values(L).forEach(p => parse(p[role]).forEach(e => out.add(e.toLowerCase()))));
    return out.size;
  }
  // every address in the list: the people of the roles and those added by name on a report
  function everyone() {
    const dir = dirD(), out = new Set();
    const add = t => parse(t).filter(x => RE.test(x)).forEach(e => out.add(e.toLowerCase()));
    Object.values(dir.people).forEach(p => Object.values(p).forEach(add));
    Object.values(dir.locations).forEach(L => Object.values(L).forEach(p => Object.values(p).forEach(add)));
    Object.values(dir.routing).forEach(R => ["to", "cc"].forEach(s => ((R.extra || {})[s] || []).forEach(add)));
    Object.values(D.admin_people || {}).forEach(L => L.forEach(a => add(a.email || "")));
    return [...out].sort();
  }
  function render() {
    const roles = D.roles || [], reports = D.reports || [], cos = companies(), G = D.group || "*";
    const open = new Set([...box.querySelectorAll("details[open]")].map(d => d.dataset.k));
    if (view === "person" && !everyone().includes(person)) person = everyone()[0] || "";
    const byLoc = reports.filter(r => r.by_location).map(r => r.label.split(SEP)[0]);
    const choices = [...cos, ...cos.flatMap(c => Object.keys(locsOf(c)).sort().map(l => c + SEP + l))];
    const choiceLabel = x => { const i = x.lastIndexOf(SEP); return i > 0 && cos.includes(x.slice(0, i)) ? x.slice(0, i) + SEP + lname(x.slice(0, i), x.slice(i + SEP.length)) : x; };
    if (!pick || !choices.includes(pick)) pick = cos[0] || "";
    const coBlock = c => {
      const L = locsOf(c), names = Object.keys(L).sort();
      return `<details class="rc-co" data-k="${esc(c)}"${open.has(c) ? " open" : ""}><summary><b>${esc(c)}</b><span>${summary(row(c))}${names.length ? ` · ${names.length} location${names.length > 1 ? "s" : ""}: ${esc(names.map(l => lname(c, l)).join(", "))}` : ""}</span></summary>
        ${roleInputs(row(c), `data-co="${esc(c)}"`)}
        <div class="rc-locs"><p class="rc-sub"><b>Restaurants and locations of ${esc(c)}</b> · people set here (a unit manager, a head chef…) get their own email with only that restaurant's or location's figures for ${esc(byLoc.join(", "))}; the company email does not change.${restOf(c).length ? " Restaurants come from Settings → Location intelligence." : ""}</p>
          ${names.map(l => `<details class="rc-co" data-k="${esc(c + SEP + l)}"${open.has(c + SEP + l) ? " open" : ""}><summary><b>${esc(lname(c, l))}</b><span>${summary(L[l])}</span></summary>
            ${roleInputs(L[l], `data-co="${esc(c)}" data-loc="${esc(l)}"`)}
            <div style="padding:0 12px 10px"><button class="mini" data-rmloc="${esc(l)}" data-co="${esc(c)}">Remove ${esc(lname(c, l))}</button></div></details>`).join("")}
          <div class="rc-add"><select data-addco="${esc(c)}" aria-label="Add a restaurant or location of ${esc(c)}">${addOptions(c)}</select>
            <button class="mini" data-addbtn="${esc(c)}">Add</button><span class="meta" data-addmsg="${esc(c)}"></span></div></div></details>`;
    };
    box.innerHTML = `
      <div class="card-head"><div><h2>Email recipients by company</h2>
        <p class="hint">One list for both towers. For every company, the people in each role; each report goes to the roles set below, one email per company with that company's people. <b>All companies</b> is added to every company (for example a group CFO). A <b>location</b> of a company (a restaurant, the warehouse) can have people of its own: they get an email with only their location's figures for the reports marked <span class="rc-tag">by location</span>. When a company has nobody in the roles of a report, the report keeps the addresses of its own card, as before; a brand's own addresses stay in To of the brand performance email.</p></div>
        <span class="rhg-pill info" style="white-space:nowrap" title="${esc(D.updated_at ? `Saved ${D.updated_at.replace("T", " ").slice(0, 16)}${D.updated_by ? " by " + D.updated_by : ""}; kept in Purchasing` : "Kept in Purchasing")}">${D.updated_at ? "Saved " + esc(new Date(D.updated_at).toLocaleDateString("en-GB", {day: "numeric", month: "short"})) : "Not set yet"}</span></div>
      <div class="rc-h" style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><b>Who receives which report</b>
        <span class="rc-scope">For ${scopePicker()}</span></div>
      <p class="hint" style="margin:0 0 8px">${scopes.length > 1 ? `The emails of ${esc(scopes.map(sLabel).join(", "))}. People added or taken off here change each of them; a restaurant counts only for the reports cut by restaurant.`
        : scopes[0] ? (sLoc(scopes[0]) ? `The restaurant's own email of the reports cut by restaurant, with only ${esc(sLabel(scopes[0]))}'s figures. People added or taken off here change this email only.` : `${esc(scopes[0])}'s email of every report. People added or taken off here change ${esc(scopes[0])}'s email only.`)
        : "Every company's email of each report. People added or taken off here change it for every company; choose companies or restaurants (several at once) to change only theirs."} A click on a name moves it between To and Cc; × takes it off; + Add puts on a pulse account or any address. Saved at once.</p>
      <datalist id="rcAcc">${candidates().map(([e, n]) => `<option value="${esc(e)}">${esc(n)}</option>`).join("")}</datalist>
      ${["Purchasing", "Finance"].map(tw => reports.some(r => r.tower === tw) ? `<div class="rc-grp">${esc(tw)}</div>${reports.filter(r => r.tower === tw).map(repBlock).join("")}` : "").join("")}
      <div style="margin:6px 0 0"><button class="mini" id="rcDefault">Every report back to the suggested roles</button></div>
      <div class="rc-h"><b>Roles: people by company and location</b></div>
      <details class="rc-co" data-k="${esc(G)}"${open.has(G) ? " open" : ""}><summary><b>All companies</b><span>${summary(row(G))} · added to every company</span></summary>${roleInputs(row(G), `data-co="${esc(G)}"`)}</details>
      ${cos.map(coBlock).join("")}

      <div class="rc-h" style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><b>Who gets what</b>
        <span class="rc-view" role="group" aria-label="Who gets what"><button type="button" data-view="company" aria-pressed="${view === "company"}">By company</button><button type="button" data-view="person" aria-pressed="${view === "person"}">By person</button></span>
        ${view === "company" ? `<select id="rcPick" aria-label="Company or location" style="padding:5px 8px;border:1px solid var(--line);border-radius:8px;background:var(--bg);font:inherit;max-width:100%">${choices.map(c => `<option value="${esc(c)}"${c === pick ? " selected" : ""}>${esc(choiceLabel(c))}</option>`).join("")}</select>`
          : `<select id="rcPerson" aria-label="Person" style="padding:5px 8px;border:1px solid var(--line);border-radius:8px;background:var(--bg);font:inherit;max-width:100%">${everyone().map(e => `<option value="${esc(e)}"${e === person ? " selected" : ""}>${esc(e)}</option>`).join("") || `<option value="">nobody set yet</option>`}</select>`}</div>
      ${view === "person" ? `<p class="hint" style="margin:0 0 6px">Every report this person gets, as To or Cc, and why: a role they hold (change it under People by company and location) or by name on the report (change it here).</p>` : ""}
      <div class="scroll"><table id="rcWho" data-nosort></table></div>
      <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:12px">
        <button class="btn dark" id="rcSave">Save recipients</button><span class="meta" id="rcMsg"></span></div>`;
    box.querySelectorAll("input[data-co]").forEach(i => i.oninput = () => { mark(i); who(); });
    box.querySelectorAll(".seg button[data-arole]").forEach(b => b.onclick = () => {
      const R = route(b.dataset.rep), role = b.dataset.arole;
      R.admin.to = R.admin.to.filter(x => x !== role); R.admin.cc = R.admin.cc.filter(x => x !== role);
      if (b.dataset.v) R.admin[b.dataset.v].push(role);
      persist();
    });
    box.querySelectorAll(".seg button[data-role]").forEach(b => b.onclick = () => {
      const R = route(b.dataset.rep), role = b.dataset.role;
      R.to = R.to.filter(x => x !== role); R.cc = R.cc.filter(x => x !== role);
      if (b.dataset.v) R[b.dataset.v].push(role);
      persist();
    });
    box.querySelectorAll("[data-repdef]").forEach(b => b.onclick = () => {
      const rep = reports.find(r => r.key === b.dataset.repdef), R = route(rep.key);
      R.to = [...rep.default.to]; R.cc = [...rep.default.cc]; persist();
    });
    const sb = box.querySelector("#rcScopeBox");
    if (sb) {
      sb.addEventListener("toggle", () => { SCOPEOPEN = sb.open; if (sb.open) { const q = box.querySelector("#rcScopeQ"); if (q) q.focus(); } });
      box.querySelector("#rcScopeQ").oninput = e => { const q = e.target.value.trim().toLowerCase(); sb.querySelectorAll(".rc-ms-list label").forEach(l => l.hidden = !!q && !l.dataset.k.includes(q)); };
      sb.querySelectorAll("input[data-scope]").forEach(i => i.onchange = () => {
        const v = i.dataset.scope;
        if (!v) scopes = [""];                                       // every company: alone
        else { scopes = scopes.filter(x => x && U(x) !== U(v)); if (i.checked) scopes.push(v); if (!scopes.length) scopes = [""]; }
        keep(); render(); const q = box.querySelector("#rcScopeQ"); if (q) q.focus();
      });
    }
    box.querySelectorAll("details.rc-locd").forEach(d => d.addEventListener("toggle", () => { if (d.open) OPENLOC.add(d.dataset.locd); else OPENLOC.delete(d.dataset.locd); }));
    box.querySelectorAll(".rc-view button").forEach(b => b.onclick = () => { view = b.dataset.view; keep(); render(); });
    if (box.querySelector("#rcPick")) box.querySelector("#rcPick").onchange = e => { pick = e.target.value; who(); };
    if (box.querySelector("#rcPerson")) box.querySelector("#rcPerson").onchange = e => { person = e.target.value; who(); };
    box.querySelector("#rcDefault").onclick = () => {
      reports.forEach(rep => { const R = route(rep.key); R.to = [...rep.default.to]; R.cc = [...rep.default.cc]; });
      keep(); render(); msg("Suggested roles set for every report (people by name kept); Save to keep them.");
    };
    // locations: the codes Business Central holds for the company, read when the select is first used
    box.querySelectorAll("select[data-addco]").forEach(s => s.onfocus = s.onmousedown = () => loadCodes(s.dataset.addco));
    box.querySelectorAll("[data-addbtn]").forEach(b => b.onclick = () => {
      const c = b.dataset.addbtn, sel = box.querySelector(`select[data-addco="${CSS.escape(c)}"]`), l = (sel.value || "").trim();
      if (!l) { box.querySelector(`[data-addmsg="${CSS.escape(c)}"]`).textContent = "Choose a restaurant or location first."; return; }
      keep(); const k = ci(D.locations, c) || c; (D.locations[k] = D.locations[k] || {})[l] = {};
      render(); const d = box.querySelector(`details[data-k="${CSS.escape(c + SEP + l)}"]`); if (d) { d.open = true; d.closest("details[data-k]") && (box.querySelector(`details[data-k="${CSS.escape(c)}"]`).open = true); }
      msg(`${lname(c, l)} added to ${c}. Fill its people and Save.`);
    });
    box.querySelectorAll("[data-rmloc]").forEach(b => b.onclick = () => {
      keep(); const k = ci(D.locations, b.dataset.co); if (k) delete D.locations[k][b.dataset.rmloc];
      render(); msg(`${lname(b.dataset.co, b.dataset.rmloc)} removed; Save to keep it.`);
    });
    box.querySelector("#rcSave").onclick = () => save(false);
    const ok = allowed();
    box.querySelectorAll("input,select[data-addco],[data-addbtn],[data-rmloc],#rcSave,#rcDefault").forEach(x => { x.disabled = !ok; if (!ok) x.title = "Your role cannot change Settings."; });
    box.querySelectorAll("input[data-co]").forEach(mark);
    who();
  }
  async function loadCodes(c) {
    if (codes[c]) return;
    codes[c] = [];
    try {
      const r = await fetch("/api/recipients/locations?company=" + encodeURIComponent(c));
      const j = await r.json();
      codes[c] = (j.locations || []).filter(Boolean);
    } catch (e) { codes[c] = []; }
    const sel = box.querySelector(`select[data-addco="${CSS.escape(c)}"]`);
    if (!sel) return;
    const keepV = sel.value;
    sel.innerHTML = addOptions(c);
    if (keepV) sel.value = keepV;
  }
  function mark(i) { const bad = parse(i.value).filter(x => !RE.test(x)); i.closest(".field").classList.toggle("rc-bad", !!bad.length); i.title = bad.length ? "Not an email address: " + bad.join(", ") : ""; }

  // what is on screen now, as the server stores it
  function collect() {
    const people = {}, locations = {}, routing = {};
    box.querySelectorAll("input[data-co]").forEach(i => {
      const c = i.dataset.co, l = i.dataset.loc, v = i.value.trim();
      if (l) { const t = ((locations[c] = locations[c] || {})[l] = locations[c][l] || {}); if (v) t[i.dataset.role] = v; }
      else if (v) (people[c] = people[c] || {})[i.dataset.role] = v;
    });
    (D.reports || []).forEach(r => { const R = route(r.key);
      routing[r.key] = {to: [...R.to], cc: [...R.cc], admin: {to: [...R.admin.to], cc: [...R.admin.cc]}, extra: {to: [...R.extra.to], cc: [...R.extra.cc]},
                        exclude: [...R.exclude], by: JSON.parse(JSON.stringify(R.by))}; });
    return {people, locations, routing};
  }
  // keep what was typed before the card is drawn again
  function keep() { if (!box.querySelector("input[data-co]")) return; const c = collect(); D.people = c.people; D.locations = c.locations; D.routing = c.routing; }
  // the same rules as the servers' resolve_in and location_targets_in
  function resolve(dir, rep, cos) {
    const P = {}; Object.entries(dir.people).forEach(([k, v]) => P[k.toUpperCase()] = v);
    const R = dir.routing[rep] || {to: [], cc: []};
    const em = roles => [...new Set([...cos, D.group || "*"].flatMap(c => roles.flatMap(r => parse((P[String(c).toUpperCase()] || {})[r]).filter(x => RE.test(x)))))];
    const ex = R.extra || {to: [], cc: []}, ad = R.admin || {to: [], cc: []};
    const to = [...new Set([...em(R.to), ...cos.flatMap(c => adminEm(ad.to || [], c, "")), ...(ex.to || [])])];
    let cc = [...new Set([...em(R.cc), ...cos.flatMap(c => adminEm(ad.cc || [], c, "")), ...(ex.cc || [])])];
    const xcc = (ex.cc || []).map(x => x.toLowerCase());
    let T = to.filter(x => !xcc.includes(x.toLowerCase()));
    const drop = new Set((R.exclude || []).map(x => x.toLowerCase()));
    cos.forEach(c => { const b = byOf(R, c, ""), bcc = (b.cc || []).map(x => x.toLowerCase());
      T = [...new Set([...T, ...(b.to || [])])].filter(x => !bcc.includes(x.toLowerCase())); cc = [...new Set([...cc, ...(b.cc || [])])];
      (b.exclude || []).forEach(x => drop.add(x.toLowerCase())); });
    const keepE = x => !drop.has(x.toLowerCase());
    return resolved(T.filter(keepE), cc.filter(keepE));
  }
  function resolved(to, cc) {
    if (!to.length && !cc.length) return null;
    return {to, cc: cc.filter(x => !to.includes(x))};
  }
  function resolveLoc(dir, rep, c, l) {
    const LC = dir.locations[Object.keys(dir.locations).find(k => U(k) === U(c))] || {};
    const L = LC[Object.keys(LC).find(k => U(k) === U(l))] || {}, R = dir.routing[rep] || {to: [], cc: []}, ad = R.admin || {to: [], cc: []};
    const em = roles => [...new Set(roles.flatMap(r => parse(L[r]).filter(x => RE.test(x))))];
    const b = byOf(R, c, l), bcc = (b.cc || []).map(x => x.toLowerCase());
    let to = [...new Set([...em(R.to), ...adminEm(ad.to || [], c, l), ...(b.to || [])])].filter(x => !bcc.includes(x.toLowerCase()));
    let cc = [...new Set([...em(R.cc), ...adminEm(ad.cc || [], c, l), ...(b.cc || [])])];
    const drop = new Set([...(R.exclude || []), ...(b.exclude || [])].map(x => x.toLowerCase()));
    to = to.filter(x => !drop.has(x.toLowerCase())); cc = cc.filter(x => !drop.has(x.toLowerCase()));
    if (!to.length) { to = cc.slice(0, 1); cc = cc.slice(1); }
    return to.length ? {to, cc: cc.filter(x => !to.includes(x))} : null;
  }
  function who() {
    const dir = collect(), t = box.querySelector("#rcWho");
    if (!t) return;
    if (view === "person") { t.innerHTML = byPerson(dir); return; }
    const gen = s => `<span class="rc-gen">${s}</span>`;
    const isLoc = pick.includes(SEP), [c, l] = isLoc ? [pick.slice(0, pick.lastIndexOf(SEP)), pick.slice(pick.lastIndexOf(SEP) + SEP.length)] : [pick, ""];
    t.innerHTML = `<tr><th>Report</th><th>To</th><th>Cc</th></tr>` + (D.reports || []).map(rep => {
      let to, cc;
      if (isLoc) {
        const r = rep.by_location ? resolveLoc(dir, rep.key, c, l) : null;
        if (!rep.by_location) { to = gen("company email only"); cc = ""; }
        else if (!r) { to = gen(`no ${esc(lname(c, l))} email: nobody in these roles`); cc = ""; }
        else { to = esc(r.to.join(", ")); cc = esc(r.cc.join(", ")); }
      } else {
        const r = resolve(dir, rep.key, [c]), brand = rep.key === "brand_performance";
        if (!r) { to = brand ? gen("the brand's own addresses") : gen("the addresses in its own card"); cc = gen(brand ? "the Cc in its own card" : "its own card's Cc"); }
        else {
          to = [brand ? gen("the brand's own addresses") : "", esc(r.to.join(", "))].filter(Boolean).join(", ") || gen("its own card's To (else the first Cc)");
          cc = esc(r.cc.join(", "));
        }
      }
      return `<tr><td>${esc(rep.label)}${rep.by_location ? ` <span class="rc-tag">by location</span>` : ""}</td><td data-l="To" style="white-space:normal">${to}</td><td data-l="Cc" style="white-space:normal">${cc || "–"}</td></tr>`;
    }).join("");
  }
  // one person: every report they get and why (a role at a company or location, or by name on the report)
  function byPerson(dir) {
    const me = person.toLowerCase(), roles = D.roles || [];
    if (!me) return `<tr><td class="rc-gen">Nobody is set yet.</td></tr>`;
    const P = {}; Object.entries(dir.people).forEach(([k, v]) => P[k.toUpperCase()] = v);
    const has = (row, role) => parse((row || {})[role]).some(x => x.toLowerCase() === me);
    const rl = k => short(roles.find(r => r.key === k) || {label: k});
    return `<tr><th>Report</th><th>Gets it</th><th>Why</th></tr>` + (D.reports || []).map(rep => {
      const R = dir.routing[rep.key] || {to: [], cc: [], extra: {to: [], cc: []}}, why = [], sides = new Set();
      ["to", "cc"].forEach(side => R[side].forEach(role => {
        const where = [];
        if (has(P[String(D.group || "*").toUpperCase()], role)) where.push("every company");
        companies().forEach(c => { if (has(P[c.toUpperCase()], role)) where.push(c);
          if (rep.by_location) Object.keys(locsOf(c)).forEach(l => { if (has(locsOf(c)[l], role)) where.push(c + SEP + lname(c, l) + " (its own email)"); }); });
        if (where.length) { sides.add(side); why.push(`${side === "to" ? "To" : "Cc"} as ${esc(rl(role))}: ${esc(where.join(", "))}`); }
      }));
      ["to", "cc"].forEach(side => ((R.admin || {})[side] || []).forEach(role => {
        const where = [], mine = ((D.admin_people || {})[role] || []).filter(a => (a.email || "").toLowerCase() === me);
        mine.forEach(a => companies().forEach(c => { if (covers(a.scope, c, "")) where.push(c);
          else if (rep.by_location) adminLocs(rep.key, c).forEach(l => { if (covers(a.scope, c, l)) where.push(c + SEP + lname(c, l) + " (its own email)"); }); }));
        if (where.length) { sides.add(side); why.push(`${side === "to" ? "To" : "Cc"} as ${esc(role)} (pulse account): ${esc(where.join(", "))}`); }
      }));
      ["to", "cc"].forEach(side => { if (((R.extra || {})[side] || []).includes(me)) { sides.add(side); why.push(`${side === "to" ? "To" : "Cc"} by name: every company`); } });
      const gets = sides.size ? ["to", "cc"].filter(x => sides.has(x)).map(x => `<span class="chip ${x}">${x === "to" ? "To" : "Cc"}</span>`).join(" ") : `<span class="meta">–</span>`;
      const byName = ((R.extra || {}).to || []).includes(me) ? "to" : ((R.extra || {}).cc || []).includes(me) ? "cc" : "";
      return `<tr><td><b>${esc(rep.label)}</b><div class="meta">${esc(rep.tower)}</div></td><td>${gets}</td>
        <td style="white-space:normal"><div>${why.join("<br>") || `<span class="rc-gen">does not get it</span>`}</div>
        <div style="margin-top:4px;display:flex;gap:6px;align-items:center;flex-wrap:wrap"><span class="meta">By name</span><span class="seg" role="group" aria-label="${esc(rep.label)}: ${esc(person)} by name">${[["", "–"], ["to", "To"], ["cc", "Cc"]].map(([x, l]) =>
          `<button type="button" class="v-${x}" data-pex="${esc(rep.key)}" data-v="${x}" aria-pressed="${byName === x}"${allowed() ? "" : " disabled"}>${l}</button>`).join("")}</span></div></td></tr>`;
    }).join("");
  }
  // ---- the people of a report: move, take off, put back, add (saved at once)
  function persist() { keep(); save(true); }
  const repOf = k => (D.reports || []).find(r => r.key === k) || {key: k};
  function putOn(rep, email, side) {
    const R = route(rep), e = String(email).toLowerCase(), other = side === "to" ? "cc" : "to";
    scopesOf(repOf(rep)).forEach(sc => { const T = target1(R, sc);
      T.set("exclude", T.exclude.filter(x => x !== e)); T.set(other, T[other].filter(x => x !== e));
      const now = target1(R, sc); if (!now[side].includes(e)) T.set(side, [...now[side], e]); });
  }
  function takeOff(rep, email) {
    const R = route(rep), e = String(email).toLowerCase();
    scopesOf(repOf(rep)).forEach(sc => { const T = target1(R, sc);
      T.set("to", T.to.filter(x => x !== e)); T.set("cc", T.cc.filter(x => x !== e));
      const still = !!getters1(repOf(rep), sc)[e], now = target1(R, sc);
      if (still && !now.exclude.includes(e)) T.set("exclude", [...now.exclude, e]); });
  }
  function putBack(rep, email) {
    const R = route(rep), e = String(email).toLowerCase();
    scopesOf(repOf(rep)).forEach(sc => { const T = target1(R, sc); T.set("exclude", T.exclude.filter(x => x !== e)); });
  }
  box.addEventListener("click", e => {
    const b = e.target.closest("button"); if (!b || !box.contains(b) || b.disabled) return;
    if (b.dataset.roles) { const k = b.dataset.roles; if (REPOPEN.has(k)) REPOPEN.delete(k); else REPOPEN.add(k); keep(); render(); return; }
    if (b.dataset.sw) { putOn(b.dataset.sw, b.dataset.email, b.dataset.side === "to" ? "cc" : "to"); persist(); return; }
    if (b.dataset.x) { takeOff(b.dataset.x, b.dataset.email); persist(); return; }
    if (b.dataset.back) { putBack(b.dataset.back, b.dataset.email); persist(); return; }
    if (b.dataset.scopeall) { scopes = [""]; keep(); render(); return; }
    if (b.dataset.scopedone) { SCOPEOPEN = false; keep(); render(); }
  });
  function addFrom(inp) {
    const v = inp.value.trim(); if (!v) return;
    const c = candidates().find(([e, n]) => e === v.toLowerCase() || String(n).toLowerCase() === v.toLowerCase());
    const email = c ? c[0] : RE.test(v) ? v.toLowerCase() : "";
    if (!email) { msg(`"${v}" is not a pulse account or an email address.`); inp.focus(); return; }
    putOn(inp.dataset.addp, email, inp.dataset.side); persist();
  }
  box.addEventListener("change", e => { const i = e.target.closest("input[data-addp]"); if (i) addFrom(i); });
  document.addEventListener("click", e => { const sb = box.querySelector("#rcScopeBox"); if (sb && sb.open && !sb.contains(e.target)) { sb.open = false; SCOPEOPEN = false; } });
  box.addEventListener("keydown", e => { const i = e.target.closest("input[data-addp]"); if (i && e.key === "Enter") { e.preventDefault(); addFrom(i); } });
  // by name on a report, from the person's view
  box.addEventListener("click", e => {
    const b = e.target.closest("button[data-pex]"); if (!b || !person) return;
    const R = route(b.dataset.pex), me = person.toLowerCase();
    R.extra.to = R.extra.to.filter(x => x !== me); R.extra.cc = R.extra.cc.filter(x => x !== me);
    if (b.dataset.v) R.extra[b.dataset.v].push(me);
    persist();
  });
  async function save(quiet) {
    msg("Saving…");
    try {
      const r = await fetch("/api/recipients", {method: "POST", headers: {"Content-Type": "application/json", "X-Requested-With": HDR}, body: JSON.stringify(collect())});
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || r.status);
      D = j; D.locations = D.locations || {}; render();
      msg(quiet ? "Saved." : "Saved. Both towers use it from the next email.");
    } catch (e) { msg("Could not save: " + e.message); }
  }
  window.rcLoad = load;
})();
