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
  let D = null, pick = "", codes = {}, view = "company", person = "";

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
  const locsFor = (rep, c) => { const have = Object.keys(locsOf(c)), up = have.map(U);
    return [...have, ...adminLocs(rep, c).filter(l => !up.includes(U(l)))].sort(); };
  const REPOPEN = new Set();
  const route = k => { const R = (D.routing || {})[k] = (D.routing || {})[k] || {to: [], cc: []}; R.extra = R.extra || {to: [], cc: []};
    R.admin = R.admin || {to: [], cc: []}; return R; };
  function repBlock(rep) {
    const R = route(rep.key), roles = D.roles || [], ok = allowed();
    const chips = (side) => [...R[side].map(k => roles.find(r => r.key === k)).filter(Boolean).map(r => `<span class="chip ${side}" title="${esc(r.label)}">${esc(short(r))}</span>`),
      ...R.admin[side].map(n => `<span class="chip ${side} a" title="Role of Administration: its pulse accounts">${esc(n)}</span>`),
      ...R.extra[side].map(e => `<span class="chip p" title="By name">${esc(e)}</span>`)].join("") || `<span class="meta">–</span>`;
    const dir = dirD(), cos = companies();
    const per = cos.map(c => { const r = resolve(dir, rep.key, [c]); return r ? `${esc(c)} ${r.to.length + r.cc.length}` : ""; }).filter(Boolean);
    const locs = rep.by_location ? cos.reduce((n, c) => n + locsFor(rep.key, c).filter(l => resolveLoc(dir, rep.key, c, l)).length, 0) : 0;
    const counts = (per.length ? "People: " + per.join(" · ") : "its own card's addresses") + (locs ? ` · ${locs} location email${locs > 1 ? "s" : ""}` : "");
    const opened = REPOPEN.has(rep.key);
    return `<details class="rc-rep" data-k="rep:${esc(rep.key)}"${opened ? " open" : ""}><summary>
      <div class="rc-rn"><b>${esc(rep.label)}</b><div class="meta">${esc(rep.tower)}${rep.by_location ? ` <span class="rc-tag">by location</span>` : ""}</div></div>
      <div class="rc-side"><div><span class="k">To</span>${chips("to")}</div><div><span class="k">Cc</span>${chips("cc")}</div></div>
      <div class="rc-cnt">${counts}<div class="ed">${opened ? "Close" : ok ? "Edit" : "Open"}</div></div></summary>
      ${opened ? `<div class="rc-ed">
        <div class="rc-sm">Roles</div>
        <div class="rc-roles">${roles.map(r => { const v = R.to.includes(r.key) ? "to" : R.cc.includes(r.key) ? "cc" : "", n = holders(r.key);
          return `<div class="rc-role"><span>${esc(r.label)}<div class="meta">${n ? `${n} ${n === 1 ? "person" : "people"}` : "nobody in this role"}</div></span>
            <span class="seg" role="group" aria-label="${esc(rep.label)}: ${esc(r.label)}">${[["", "–"], ["to", "To"], ["cc", "Cc"]].map(([x, l]) =>
              `<button type="button" class="v-${x}" data-rep="${esc(rep.key)}" data-role="${esc(r.key)}" data-v="${x}" aria-pressed="${v === x}"${ok ? "" : " disabled"}>${l}</button>`).join("")}</span></div>`; }).join("")}</div>
        <div class="rc-sm">Roles of Administration · pulse accounts</div>
        ${(D.admin_roles || []).length ? `<div class="rc-roles">${D.admin_roles.map(a => { const v = R.admin.to.includes(a.name) ? "to" : R.admin.cc.includes(a.name) ? "cc" : "", n = ((D.admin_people || {})[a.name] || []).length;
          return `<div class="rc-role"><span><span data-no-i18n>${esc(a.name)}</span><div class="meta">${n ? `${n} account${n === 1 ? "" : "s"}` : "no account in this role"}${a.department ? " · " + esc(a.department) : ""}</div></span>
            <span class="seg" role="group" aria-label="${esc(rep.label)}: ${esc(a.name)}">${[["", "–"], ["to", "To"], ["cc", "Cc"]].map(([x, l]) =>
              `<button type="button" class="v-${x}" data-rep="${esc(rep.key)}" data-arole="${esc(a.name)}" data-v="${x}" aria-pressed="${v === x}"${ok ? "" : " disabled"}>${l}</button>`).join("")}</span></div>`; }).join("")}</div>
          <p class="hint" style="margin:-4px 0 8px">An account gets the company's email when its access holds the whole company, and a restaurant's own email when it is limited to some restaurants (Administration → Accounts → Access).</p>`
          : `<p class="hint" style="margin:0 0 8px">The roles of Administration could not be read just now.</p>`}
        <div class="rc-sm">People by name</div>
        <div class="rc-ex"><label>To, besides the roles<input data-ex="${esc(rep.key)}" data-side="to" value="${esc(R.extra.to.join(", "))}" placeholder="name@rhg.al, other@rhg.al"${ok ? "" : " disabled"}></label>
          <label>Cc, besides the roles<input data-ex="${esc(rep.key)}" data-side="cc" value="${esc(R.extra.cc.join(", "))}" placeholder="name@rhg.al"${ok ? "" : " disabled"}></label></div>
        <p class="hint" style="margin:-4px 0 8px">People by name get every company's email of this report; the location emails go to the locations' own people.</p>
        <div class="rc-sm">Who gets it</div>
        <div class="scroll"><table data-nosort><tr><th>Which email</th><th>To</th><th>Cc</th></tr>${repWho(rep, dir)}</table></div>
        <div style="margin:8px 0 0"><button class="mini" data-repdef="${esc(rep.key)}"${ok ? "" : " disabled"}>Back to the suggested roles</button></div>
      </div>` : ""}</details>`;
  }
  function repWho(rep, dir) {
    const gen = s => `<span class="rc-gen">${s}</span>`, rows = [];
    companies().forEach(c => {
      const r = resolve(dir, rep.key, [c]);
      rows.push(`<tr><td><b>${esc(c)}</b></td><td style="white-space:normal">${r ? esc(r.to.join(", ")) || gen("its own card's To (else the first Cc)") : gen("the addresses in its own card")}</td><td style="white-space:normal">${r ? esc(r.cc.join(", ")) || "–" : gen("its own card's Cc")}</td></tr>`);
      if (rep.by_location) locsFor(rep.key, c).forEach(l => { const x = resolveLoc(dir, rep.key, c, l);
        if (x) rows.push(`<tr><td>${esc(c + SEP + lname(c, l))}</td><td style="white-space:normal">${esc(x.to.join(", "))}</td><td style="white-space:normal">${esc(x.cc.join(", ")) || "–"}</td></tr>`); });
    });
    return rows.join("");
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
      <div class="rc-h"><b>People by company and location</b></div>
      <details class="rc-co" data-k="${esc(G)}"${open.has(G) ? " open" : ""}><summary><b>All companies</b><span>${summary(row(G))} · added to every company</span></summary>${roleInputs(row(G), `data-co="${esc(G)}"`)}</details>
      ${cos.map(coBlock).join("")}
      <div class="rc-h"><b>Which report goes to whom</b></div>
      <p class="hint" style="margin:0 0 6px">Each report goes to roles (the people above, company by company and location by location) and, if needed, to people by name: <span class="chip to">To</span> <span class="chip cc">Cc</span>. Edit opens a report: its roles, the people added by name, and who gets it for every company.</p>
      ${["Purchasing", "Finance"].map(tw => reports.some(r => r.tower === tw) ? `<div class="rc-grp">${esc(tw)}</div>${reports.filter(r => r.tower === tw).map(repBlock).join("")}` : "").join("")}
      <div style="margin:6px 0 0"><button class="mini" id="rcDefault">Every report back to the suggested roles</button></div>
      <div class="rc-h" style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><b>Who gets what</b>
        <span class="rc-view" role="group" aria-label="Who gets what"><button type="button" data-view="company" aria-pressed="${view === "company"}">By company</button><button type="button" data-view="person" aria-pressed="${view === "person"}">By person</button></span>
        ${view === "company" ? `<select id="rcPick" aria-label="Company or location" style="padding:5px 8px;border:1px solid var(--line);border-radius:8px;background:var(--bg);font:inherit;max-width:100%">${choices.map(c => `<option value="${esc(c)}"${c === pick ? " selected" : ""}>${esc(choiceLabel(c))}</option>`).join("")}</select>`
          : `<select id="rcPerson" aria-label="Person" style="padding:5px 8px;border:1px solid var(--line);border-radius:8px;background:var(--bg);font:inherit;max-width:100%">${everyone().map(e => `<option value="${esc(e)}"${e === person ? " selected" : ""}>${esc(e)}</option>`).join("") || `<option value="">nobody set yet</option>`}</select>`}</div>
      ${view === "person" ? `<p class="hint" style="margin:0 0 6px">Every report this person gets, as To or Cc, and why: a role they hold (change it under People by company and location) or by name on the report (change it here).</p>` : ""}
      <div class="scroll"><table id="rcWho" data-nosort></table></div>
      <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:12px">
        <button class="btn dark" id="rcSave">Save recipients</button><span class="meta" id="rcMsg"></span></div>`;
    box.querySelectorAll("input[data-co]").forEach(i => i.oninput = () => { mark(i); who(); });
    // a report opened or closed: drawn again with its roles and who gets it
    box.querySelectorAll("details.rc-rep > summary").forEach(sm => sm.onclick = e => {
      e.preventDefault(); const k = sm.parentNode.dataset.k.slice(4);
      if (REPOPEN.has(k)) REPOPEN.delete(k); else REPOPEN.add(k);
      keep(); render(); const d = box.querySelector(`details[data-k="rep:${CSS.escape(k)}"] > summary`); if (d) d.focus({preventScroll: true});
    });
    box.querySelectorAll(".seg button[data-arole]").forEach(b => b.onclick = () => {
      const R = route(b.dataset.rep), role = b.dataset.arole;
      R.admin.to = R.admin.to.filter(x => x !== role); R.admin.cc = R.admin.cc.filter(x => x !== role);
      if (b.dataset.v) R.admin[b.dataset.v].push(role);
      keep(); render(); msg("Changed; Save recipients to keep it.");
    });
    box.querySelectorAll(".seg button[data-role]").forEach(b => b.onclick = () => {
      const R = route(b.dataset.rep), role = b.dataset.role;
      R.to = R.to.filter(x => x !== role); R.cc = R.cc.filter(x => x !== role);
      if (b.dataset.v) R[b.dataset.v].push(role);
      keep(); render(); msg("Changed; Save recipients to keep it.");
    });
    box.querySelectorAll("input[data-ex]").forEach(i => i.onchange = () => {
      const bad = parse(i.value).filter(x => !RE.test(x));
      if (bad.length) { msg("Not an email address: " + bad.join(", ")); i.focus(); return; }
      const R = route(i.dataset.ex), side = i.dataset.side, other = side === "to" ? "cc" : "to";
      R.extra[side] = [...new Set(parse(i.value).map(x => x.toLowerCase()))];
      R.extra[other] = R.extra[other].filter(x => !R.extra[side].includes(x));
      keep(); render(); msg("Changed; Save recipients to keep it.");
    });
    box.querySelectorAll("[data-repdef]").forEach(b => b.onclick = () => {
      const rep = reports.find(r => r.key === b.dataset.repdef), R = route(rep.key);
      R.to = [...rep.default.to]; R.cc = [...rep.default.cc]; keep(); render(); msg(`${rep.label}: suggested roles set; Save to keep them.`);
    });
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
    box.querySelector("#rcSave").onclick = save;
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
      routing[r.key] = {to: [...R.to], cc: [...R.cc], admin: {to: [...R.admin.to], cc: [...R.admin.cc]}, extra: {to: [...R.extra.to], cc: [...R.extra.cc]}}; });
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
    const cc = [...new Set([...em(R.cc), ...cos.flatMap(c => adminEm(ad.cc || [], c, "")), ...(ex.cc || [])])];
    if (!to.length && !cc.length) return null;
    return {to, cc: cc.filter(x => !to.includes(x))};
  }
  function resolveLoc(dir, rep, c, l) {
    const L = ((dir.locations[c] || {})[l]) || {}, R = dir.routing[rep] || {to: [], cc: []}, ad = R.admin || {to: [], cc: []};
    const em = roles => [...new Set(roles.flatMap(r => parse(L[r]).filter(x => RE.test(x))))];
    let to = [...new Set([...em(R.to), ...adminEm(ad.to || [], c, l)])], cc = [...new Set([...em(R.cc), ...adminEm(ad.cc || [], c, l)])];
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
  // by name on a report, from the person's view
  box.addEventListener("click", e => {
    const b = e.target.closest("button[data-pex]"); if (!b || !person) return;
    const R = route(b.dataset.pex), me = person.toLowerCase();
    R.extra.to = R.extra.to.filter(x => x !== me); R.extra.cc = R.extra.cc.filter(x => x !== me);
    if (b.dataset.v) R.extra[b.dataset.v].push(me);
    keep(); render(); msg("Changed; Save recipients to keep it.");
  });
  async function save() {
    msg("Saving…");
    try {
      const r = await fetch("/api/recipients", {method: "POST", headers: {"Content-Type": "application/json", "X-Requested-With": HDR}, body: JSON.stringify(collect())});
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || r.status);
      D = j; D.locations = D.locations || {}; render();
      msg("Saved. Both towers use it from the next email.");
    } catch (e) { msg("Could not save: " + e.message); }
  }
  window.rcLoad = load;
})();
