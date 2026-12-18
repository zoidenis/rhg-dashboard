/* Pulse: the pop-ups and the small charts every screen of the towers shares (same file in Finance, Purchasing and
   identity; keep the three copies identical).

   1. One way back. Every pop-up of the towers is a .pl-bd backdrop holding a .pl-pop. When one opens while another
      is open, the one below is put aside and the new one gets "← Back"; Back closes it and shows the one below again,
      Close (or Escape) closes them all. The screens' own pop-ups need no change for this.
   2. Pulse.pop({title, sub, icon, body, wide}): a pop-up of its own (#pzBd) for the screens that had none; it joins
      the same way back. body: HTML, or a function (el) that fills it (and may fill it again when data comes).
   3. Pulse.on(kind, fn) and data-pulse="kind|id" on any element (with role="button" tabindex="0"): a click or
      Enter opens fn(id, el). One opener per kind of object (an account, a supplier, a day…), so the same object
      opens the same way wherever it is shown.
   4. The pieces: Pulse.tiles, Pulse.panel, Pulse.bars (horizontal bars), Pulse.cols (a column per day or month,
      clickable), Pulse.list (a table whose rows open something), Pulse.fold (a table kept closed under "Table").
   5. Pulse.places: one pop-up per location, its areas side by side (see below); "loc|code" opens a location.
   6. Export: with Pulse.exporter(fn, allowed) set by the tower, every pop-up gets "Export ▾" (Excel, PDF, Send by
      email: the tower's Export menu); what the pop-up shows (cards, lists, tables, bars, columns) goes as sheets.
   Texts are English; the towers' i18n runtime translates them as they are drawn. */
(function () {
  "use strict";
  if (window.Pulse) return;
  const CSS = `
.pz-back{background:transparent;border:1px solid #2b5a6c;color:#fff;border-radius:8px;padding:6px 12px;cursor:pointer;font:inherit}
.pz-back:focus-visible,.pl-pop .ph .close:focus-visible{outline:2px solid #a0d8ea;outline-offset:2px}
.pz-tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:12px}
.pz-tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:9px 11px;min-width:0}
.pz-tile[data-pulse],.pz-tile[data-act]{cursor:pointer}.pz-tile[data-pulse]:hover,.pz-tile[data-act]:hover{border-color:var(--accent)}
.pz-tile .l{font-size:11px;color:var(--sub)}.pz-tile .v{font-size:18px;font-weight:800;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.pz-tile .v.up{color:var(--up)}.pz-tile .v.warn{color:var(--warn)}.pz-tile .v.down{color:var(--down)}.pz-tile .s{font-size:11px;color:var(--sub);overflow-wrap:anywhere}
.pz-panel{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin-top:12px;min-width:0;overflow-x:auto}
.pz-panel>.pz-h{display:flex;justify-content:space-between;align-items:baseline;gap:8px;flex-wrap:wrap;margin-bottom:8px}
.pz-panel>.pz-h h3{margin:0;font-size:14px}.pz-panel>.pz-h .meta{font-size:11.5px}
.pz-lg{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:11.5px;color:var(--sub);margin:0 0 6px}
.pz-sw{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:6px;vertical-align:-1px}
.pz-hb{display:grid;gap:2px}
.pz-hr{display:grid;grid-template-columns:minmax(80px,min(200px,34%)) minmax(70px,1fr) auto;gap:12px;align-items:center;padding:5px 8px;border-radius:8px}
.pz-hr[data-pulse],.pz-hr[data-act]{cursor:pointer}.pz-hr[data-pulse]:hover,.pz-hr[data-act]:hover,.pz-hr:focus-visible{background:var(--bg);outline:none}
.pz-hr:focus-visible{box-shadow:inset 0 0 0 2px var(--accent)}
.pz-hr .k{font-size:13px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pz-hr .b{display:flex;gap:2px;height:14px;min-width:0}.pz-hr .b span{height:100%;border-radius:2px}
.pz-hr .b span:first-child{border-radius:4px 2px 2px 4px}.pz-hr .b span:last-child{border-radius:2px 4px 4px 2px}.pz-hr .b span:only-child{border-radius:4px}
.pz-hr .t{font-size:12.5px;white-space:nowrap;text-align:right;font-variant-numeric:tabular-nums}
.pz-cols svg{width:100%;height:auto;display:block}.pz-cols text{font-size:10px;fill:var(--sub)}
.pz-cols g[data-pulse],.pz-cols g[data-act]{cursor:pointer}.pz-cols g[data-pulse]:hover rect.m,.pz-cols g[data-act]:hover rect.m{opacity:.8}
.pz-cols g:focus-visible{outline:none}.pz-cols g:focus-visible rect.hit{stroke:var(--accent);stroke-width:2}
.pz-list tr[data-pulse],.pz-list tr[data-act]{cursor:pointer}.pz-list tr[data-pulse]:hover td,.pz-list tr[data-act]:hover td{background:var(--bg)}
details.pz-fold{margin-top:10px}details.pz-fold>summary{cursor:pointer;font-size:12.5px;color:var(--sub);padding:4px 0}
.pz-cases{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin:0 0 12px}
.pz-case{all:unset;box-sizing:border-box;display:block;border:1px solid var(--line);border-radius:10px;padding:10px 12px;cursor:pointer;background:var(--card)}
.pz-case:hover,.pz-case:focus-visible{border-color:var(--accent)}.pz-case .n{font-size:20px;font-weight:700}.pz-case .n.zero{color:var(--sub)}
.pz-case .t{font-size:13px;font-weight:600;margin:2px 0}.pz-case .w{font-size:12px;color:var(--sub)}
.pz-areas{display:flex;gap:6px;flex-wrap:wrap;padding:12px 18px 0}
.pz-areas button{all:unset;box-sizing:border-box;cursor:pointer;font-size:12px;font-weight:600;padding:6px 12px;border-radius:999px;border:1px solid var(--line);background:var(--card);color:var(--ink)}
.pz-areas button:hover{border-color:var(--accent)}.pz-areas button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.pz-areas button.on{background:var(--accent);border-color:var(--accent);color:var(--card);cursor:default}
.pz-areas button.none{opacity:.45;cursor:default}
:where(:root){--ch-0:#3b6fd8;--ch-1:#c47f1f;--ch-2:#7a5bbf;--ch-3:#00978b;--ch-4:#9a9ca1}
@media (prefers-color-scheme: dark){:where(:root:not([data-theme="light"])){--ch-0:#5b86e0;--ch-1:#b97a22;--ch-2:#8c72d4;--ch-3:#1aa196;--ch-4:#6b6e74}}
:where(:root[data-theme="dark"]){--ch-0:#5b86e0;--ch-1:#b97a22;--ch-2:#8c72d4;--ch-3:#1aa196;--ch-4:#6b6e74}
@media (max-width:640px){.pz-areas{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;padding:10px 12px 2px}.pz-areas button{flex:none}.pz-hr{grid-template-columns:minmax(0,1fr) auto;gap:4px 10px}.pz-hr .b{grid-column:1/-1;grid-row:2}}`;
  const st = document.createElement("style");
  st.textContent = CSS;
  (document.head || document.documentElement).appendChild(st);

  const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const num = (v, d) => v == null || isNaN(v) ? "–" : Number(v).toLocaleString("en-US", {maximumFractionDigits: d || 0, minimumFractionDigits: d || 0});
  const money = v => v == null || isNaN(v) ? "–" : Math.abs(v) >= 1e6 ? num(v / 1e6, 1) + " M" : Math.abs(v) >= 1e4 ? num(Math.round(v / 1e3)) + " k" : num(Math.round(v));

  // ---- Export: what a pop-up shows, as the sheets of a workbook (the tower's xlsxTable: Excel, PDF or email)
  let exporter = null, exportAllowed = () => true;
  function addExport(bd){
    const ph = bd.querySelector(".pl-pop .ph");
    if (!ph || !exporter || ph.querySelector("[data-pzexp]") || !exportAllowed()) return;
    const b = document.createElement("button");
    b.type = "button"; b.className = "close exp"; b.textContent = "Export ▾"; b.setAttribute("data-pzexp", "1");
    b.setAttribute("aria-haspopup", "menu"); b.title = "Excel, PDF or send by email: what this pop-up shows";
    const close = [...ph.querySelectorAll(":scope > .close:not(.exp), :scope > [data-pzclose]")].pop();   // next to Close
    ph.insertBefore(b, close || null);
  }
  // the text of a cell: lines kept apart with " · ", buttons and inputs left out
  function cellText(el, value){
    const c = el.cloneNode(true);
    // value: a card's figure, whose currency is written small beside it (the standard of the overviews), stays a number
    c.querySelectorAll("button, input, select, textarea, svg, .pz-sw" + (value ? ", small" : "")).forEach(x => x.remove());
    const h = c.innerHTML.replace(/<(br|\/?div|\/?p|\/li|\/h[1-6])\b[^>]*>/gi, " · ").replace(/<[^>]+>/g, " ");
    const t = document.createElement("textarea"); t.innerHTML = h;
    return t.value.replace(/\s+/g, " ").replace(/( · )+/g, " · ").replace(/^\s*·\s*|\s*·\s*$/g, "").replace(/\s+·/g, " ·").trim();
  }
  // a number stays a number (a percentage as a percentage cell); anything else is text
  function cellValue(text){
    const n = text.replace(/\u2212/g, "-").replace(/[,\s]/g, "").replace(/^\+/, "");
    if (/^-?\d+(\.\d+)?%$/.test(n)) return {pct: Number(n.slice(0, -1)) / 100, t: text};
    // an identifier written with leading zeros (an item or document 00123) stays text: as a number it would be 123
    if (/^-?0\d/.test(n)) return text;
    return /^-?\d+(\.\d+)?$/.test(n) ? Number(n) : text;
  }
  function heading(el, body){
    const box = el.closest(".pz-panel, .pl-panel, .card, .sv-sec, .rg-sec");
    const h = box && body.contains(box) ? box.querySelector("h3, h2, h4") : null;
    if (h && !el.contains(h)) return cellText(h);
    for (let x = el; x && x !== body; x = x.parentElement)
      for (let y = x.previousElementSibling; y; y = y.previousElementSibling) {
        const hh = y.matches("h2, h3, h4") ? y : y.querySelector && y.querySelector("h2, h3, h4");
        if (hh) return cellText(hh);
      }
    return "";
  }
  function sheetOf(title, header, rows){
    const w = Math.max(header.length, ...rows.map(r => r.length));
    rows = rows.map(r => r.concat(Array(w - r.length).fill("")));
    header = header.concat(Array(w - header.length).fill(""));
    const formats = header.map((_, i) => {
      const v = rows.map(r => r[i]).filter(x => x !== "" && x != null);
      if (v.length && v.every(x => x && typeof x === "object")) return "pct";
      return v.length && v.every(x => typeof x === "number") ? (v.every(x => Number.isInteger(x)) ? "num" : "qty") : "text";
    });
    rows = rows.map(r => r.map((x, i) => x && typeof x === "object" ? (formats[i] === "pct" ? x.pct : x.t) : x));
    return {title: (title || "Sheet").slice(0, 31), header, rows, formats};
  }
  // shown, or folded away in a <details> (a table kept closed under "Table" is still what the screen holds)
  function shownEl(el, top){
    for (let x = el; x && x !== top.parentElement; x = x.parentElement) {
      if (x.tagName === "DETAILS") continue;
      if (x.hidden || getComputedStyle(x).display === "none") return false;
    }
    return true;
  }
  function popSheets(pop){
    const body = pop.querySelector(".pl-body") || pop, out = [];
    const popTitle = cellText(pop.querySelector(".ph h2") || document.createElement("i")) || "Table";
    const tiles = [...body.querySelectorAll(".pz-tile, .pl-tile, .kpi")].filter(t => !t.closest("table") && shownEl(t, body));
    if (tiles.length) out.push(sheetOf("Summary", ["Figure", "Value", "Note"], tiles.map(t =>
      [cellText(t.querySelector(".l") || t), cellValue(cellText(t.querySelector(".v") || t, true)), cellText(t.querySelector(".s") || document.createElement("i"))])));
    // the Summary's values mix numbers and text: a percentage there stays as written
    body.querySelectorAll("table, .pz-hb, .pz-cols").forEach(el => {
      if (el.closest(".pz-tile, .pl-tile") || (el.tagName === "TABLE" && el.parentElement.closest("table")) || !shownEl(el, body)) return;
      const title = heading(el, body) || popTitle;
      if (el.tagName === "TABLE") {
        const trs = [...el.rows].filter(r => r.cells.length);
        if (!trs.length) return;
        const first = [...trs[0].cells].every(c => c.tagName === "TH") ? trs.shift() : null;
        const head = first ? [...first.cells].flatMap(c => [cellText(c)].concat(Array(Math.max(0, (c.colSpan || 1) - 1)).fill(""))) : [];
        const rows = trs.filter(r => !r.classList.contains("rg-det")).map(r => [...r.cells].flatMap(c => [cellValue(cellText(c))].concat(Array(Math.max(0, (c.colSpan || 1) - 1)).fill(""))));
        if (rows.length) out.push(sheetOf(title, head, rows));
      } else if (el.classList.contains("pz-hb")) {
        const rows = [...el.querySelectorAll(".pz-hr")].map(r => [cellText(r.querySelector(".k") || r), cellValue(cellText(r.querySelector(".t") || document.createElement("i"))),
          (r.querySelector(".b") || {}).title || ""]);
        if (rows.length) out.push(sheetOf(title, ["", "Value", "Detail"], rows));
      } else {
        const rows = [...el.querySelectorAll("g > title")].map(t => { const v = t.textContent, i = v.indexOf(": "); return i < 0 ? [v, ""] : [v.slice(0, i), v.slice(i + 2)]; });
        if (rows.length) out.push(sheetOf(title, ["", "Value"], rows));
      }
    });
    if (out.length > 8) {                                // a workbook keeps eight sheets: the rest together, by section
      const rest = out.splice(7);
      out.push(sheetOf("More", ["Section"].concat(rest[0].header), rest.flatMap(sh => sh.rows.map(r => [sh.title].concat(r)))));
    }
    return out;
  }
  document.addEventListener("click", ev => {
    const b = ev.target.closest("[data-pzexp]"); if (!b || !exporter) return;
    const pop = b.closest(".pl-pop"), ph = pop && pop.querySelector(".ph");
    const title = ph ? cellText(ph.querySelector("h2") || ph) : "Pop-up", sub = ph && ph.querySelector(".sub") ? cellText(ph.querySelector(".sub")) : "";
    const sheets = popSheets(pop);
    if (!sheets.length) { alert("This pop-up shows nothing to export yet."); return; }
    const p = exporter(`${title}${sub ? " · " + sub : ""}`.slice(0, 150), sheets,
      [title, sub, "What the pop-up showed, " + new Date().toLocaleString("en-GB"), "Read from the tower; nothing was changed in Business Central."].filter(Boolean));
    if (p && p.catch) p.catch(e => alert("Could not export: " + e.message));
  });

  // ---- the way back, over every .pl-bd of the page
  const stack = [];                       // the backdrops put aside, the newest last
  let going = false;                      // Back is closing the top one
  const shown = () => [...document.querySelectorAll(".pl-bd.show")];
  function addBack(bd){
    const ph = bd.querySelector(".pl-pop .ph"); if (!ph || ph.querySelector(".pz-back")) return;
    const b = document.createElement("button");
    b.type = "button"; b.className = "pz-back"; b.textContent = "← Back"; b.setAttribute("data-pzback", "1");
    ph.insertBefore(b, ph.firstChild);
  }
  function watch(bd){
    if (bd.__pz) return;
    bd.__pz = true;
    let was = bd.classList.contains("show");
    new MutationObserver(() => {
      const now = bd.classList.contains("show");
      if (now === was) return;
      was = now;
      if (now) {
        const others = shown().filter(x => x !== bd);
        others.forEach(o => { if (!stack.includes(o)) stack.push(o); o.__pzQuiet = true; o.classList.remove("show"); });
        if (stack.length) addBack(bd);
        addExport(bd);
      } else {
        if (bd.__pzQuiet) { bd.__pzQuiet = false; return; }       // put aside under a new one
        if (going) {
          going = false;
          const prev = stack.pop();
          if (prev) { prev.__pzReturn = true; prev.classList.add("show"); }
        } else {
          while (stack.length) stack.pop();                         // Close or Escape: all of them
        }
      }
    }).observe(bd, {attributes: true, attributeFilter: ["class"]});
    // the screens draw their pop-ups again (another item, more data): Back stays
    const p = bd.querySelector(".pl-pop");
    if (p) new MutationObserver(() => { if (stack.length && bd.classList.contains("show")) addBack(bd); addExport(bd); }).observe(p, {childList: true});
  }
  function scan(){ document.querySelectorAll(".pl-bd").forEach(watch); }
  new MutationObserver(scan).observe(document.documentElement, {childList: true, subtree: true});
  document.addEventListener("click", ev => {
    const b = ev.target.closest("[data-pzback]"); if (!b) return;
    ev.preventDefault(); ev.stopPropagation();
    const bd = b.closest(".pl-bd"); if (!bd) return;
    going = true; bd.classList.remove("show");
  }, true);

  // ---- Pulse's own pop-up
  let own = null, ownFill = null;
  const ownBack = [];
  function frame(){
    if (own) return own;
    own = document.createElement("div");
    own.className = "pl-bd"; own.id = "pzBd";
    own.innerHTML = `<div class="pl-pop" id="pzPop" role="dialog" aria-modal="true"></div>`;
    document.body.appendChild(own);
    watch(own);
    // closing Pulse's own pop-up forgets its trail
    new MutationObserver(() => {
      if (own.classList.contains("show")) return;
      ownBack.length = 0; ownFill = null;
      // closed: the focus goes back to what opened it (unless another pop-up took its place)
      let back = own.__opener; const key = own.__openerKey; own.__opener = own.__openerKey = null;
      // drawn again while the pop-up was open (a read came back): the same control in the same place
      if (back && !document.contains(back) && key)
        back = [...(document.getElementById(key.box) || document).querySelectorAll("[data-pulse]")].find(x => x.getAttribute("data-pulse") === key.pulse) || null;
      setTimeout(() => { if (back && document.contains(back) && !document.querySelector(".pl-bd.show")) back.focus({preventScroll: true}); }, 0);
    }).observe(own, {attributes: true, attributeFilter: ["class"]});
    own.addEventListener("click", ev => { if (ev.target === own || ev.target.closest("[data-pzclose]")) own.classList.remove("show"); });
    return own;
  }
  document.addEventListener("keydown", ev => { if (ev.key === "Escape" && own && own.classList.contains("show")) own.classList.remove("show"); });
  function pop(o){
    const bd = frame(), p = bd.querySelector(".pl-pop");
    if (!bd.classList.contains("show") && !o.replace) {                                     // focus returns there on close
      const a = document.activeElement; bd.__opener = a;
      bd.__openerKey = a && a.getAttribute && a.getAttribute("data-pulse") ? {pulse: a.getAttribute("data-pulse"), box: (a.parentElement && a.parentElement.closest("[id]") || {}).id || ""} : null;
    }
    // a pop-up opened from Pulse's own: the one below is kept to come back to (it is drawn again); o.replace draws the
    // one open again (its figures arrived), keeping its place, its scroll and the focus
    if (bd.classList.contains("show") && ownFill && !o.replace) { const prev = ownFill; pushOwn(prev); }
    const keepTop = o.replace && bd.classList.contains("show") ? bd.scrollTop : null;
    const keepFocus = keepTop != null && p.contains(document.activeElement) ? document.activeElement.id : "";
    ownFill = o;
    p.setAttribute("aria-label", o.label || o.title || "");
    p.style.width = o.wide === false ? "min(760px,100%)" : "";
    p.innerHTML = `<div class="ph">${ownBack.length ? `<button type="button" class="pz-back" data-pzownback="1">← Back</button>` : ""}${o.icon ? `<div class="ic">${o.icon}</div>` : ""}
      <div><h2>${o.title || ""}</h2><div class="sub">${o.sub || ""}</div></div><div class="sp"></div>${o.actions || ""}
      <button class="close" type="button" data-pzclose="1">Close ✕</button></div><div class="pl-body"></div>`;
    const body = p.querySelector(".pl-body");
    if (typeof o.body === "function") o.body(body); else body.innerHTML = o.body || "";
    if (!bd.classList.contains("show")) bd.classList.add("show");
    if (keepTop != null) {
      bd.scrollTop = keepTop;
      const f = keepFocus && document.getElementById(keepFocus); if (f && p.contains(f)) f.focus({preventScroll: true});
      return body;
    }
    bd.scrollTop = 0;
    const f = (o.focus && p.querySelector(o.focus)) || p.querySelector("[data-pzownback]") || p.querySelector("[data-pzclose]"); if (f) f.focus({preventScroll: true});
    return body;
  }
  function pushOwn(o){ ownBack.push(o); }
  document.addEventListener("click", ev => {
    const b = ev.target.closest("[data-pzownback]"); if (!b) return;
    ev.preventDefault();
    const prev = ownBack.pop(); if (!prev) return;
    ownFill = null; pop(prev);
  });

  // ---- openers by kind
  const kinds = {};
  function on(kind, fn){ kinds[kind] = fn; }
  function open(kind, id, el){
    const fn = kinds[kind]; if (!fn) return false;
    fn(id, el || null); return true;
  }
  function act(el){
    const v = el.getAttribute("data-pulse") || "", i = v.indexOf("|");
    return open(i < 0 ? v : v.slice(0, i), i < 0 ? "" : v.slice(i + 1), el);
  }
  document.addEventListener("click", ev => {
    const el = ev.target.closest("[data-pulse]"); if (!el) return;
    const ctl = ev.target.closest("a[href],input,select,textarea,button,label");     // a control of its own inside the row
    if (ctl && ctl !== el && el.contains(ctl)) return;
    if (act(el)) ev.preventDefault();
  });
  document.addEventListener("keydown", ev => {
    if (ev.key !== "Enter" && ev.key !== " ") return;
    const el = ev.target.closest && ev.target.closest("[data-pulse]"); if (!el || el !== ev.target) return;
    if (act(el)) ev.preventDefault();
  });

  // ---- the pieces
  const attr = a => a ? (/^data-/.test(a) ? ` ${a} role="button" tabindex="0"` : ` data-pulse="${esc(a)}" role="button" tabindex="0"`) : "";
  function tiles(list){
    return `<div class="pz-tiles">${list.filter(Boolean).map(t => `<div class="pz-tile"${attr(t.open)}><div class="l">${esc(t.l)}</div><div class="v ${t.cls || ""}">${t.v == null ? "–" : t.v}</div><div class="s">${t.s || ""}</div></div>`).join("")}</div>`;
  }
  function panel(title, html, meta){
    return `<div class="pz-panel"><div class="pz-h"><h3>${esc(title)}</h3>${meta ? `<span class="meta">${meta}</span>` : ""}</div>${html}</div>`;
  }
  function legend(items){ return `<div class="pz-lg">${items.map(([c, t]) => `<span><span class="pz-sw" style="background:${c}"></span>${esc(t)}</span>`).join("")}</div>`; }
  // items: [{key, label, segs: [[value, colour, name]], text, open}]
  function bars(items, leg, o){
    o = o || {};
    const max = Math.max(1e-9, ...items.map(it => it.segs.reduce((a, s) => a + Math.max(0, s[0] || 0), 0)));
    return (leg ? legend(leg) : "") + `<div class="pz-hb">` + (items.map(it => `<div class="pz-hr"${attr(it.open)}><div class="k" title="${esc(it.key)}">${esc(it.label || it.key)}</div>
      <div class="b" title="${esc(it.segs.filter(s => s[0]).map(s => `${s[2]}: ${num(s[0], o.dec)}`).join(" · "))}">${it.segs.filter(s => s[0] > 0).map(s => `<span style="width:${(s[0] / max * 100).toFixed(2)}%;background:${s[1]}"></span>`).join("")}</div>
      <div class="t">${it.text || ""}</div></div>`).join("") || `<p class="meta">${esc(o.none || "None.")}</p>`) + `</div>`;
  }
  // a column per point: pts [{label, sub, segs: [[value, colour, name]], line, open, tip}]; stacked, the line a dashed mark
  function cols(pts, leg, o){
    o = o || {};
    if (!pts.length) return `<p class="meta">${esc(o.none || "Nothing to show.")}</p>`;
    const W = o.w || 900, H = o.h || 180, top = 16, bot = 22, n = pts.length, bw = W / n, h = H - top - bot;
    const tot = p => p.segs.reduce((a, s) => a + Math.max(0, s[0] || 0), 0);
    const max = Math.max(1e-9, ...pts.map(p => Math.max(tot(p), p.line || 0)));
    const every = Math.ceil(n / (o.labels || 16));
    const g = pts.map((p, i) => {
      const x = i * bw, w = Math.max(2, bw - 3);
      let y = top + h, rects = "";
      p.segs.forEach(s => { const v = Math.max(0, s[0] || 0), hh = v / max * h; if (!hh) return; y -= hh; rects += `<rect class="m" x="${x + 1}" y="${y}" width="${w - 2}" height="${hh}" rx="2" fill="${s[1]}"/>`; });
      const ln = p.line != null ? `<line x1="${x}" x2="${x + w}" y1="${top + h - p.line / max * h}" y2="${top + h - p.line / max * h}" stroke="var(--ink)" stroke-width="2" stroke-dasharray="4 3"/>` : "";
      const tip = p.tip || `${p.label}: ` + p.segs.filter(s => s[0]).map(s => `${s[2]} ${num(s[0], o.dec)}`).join(", ");
      const a = p.open ? (/^data-/.test(p.open) ? ` ${p.open}` : ` data-pulse="${esc(p.open)}"`) + ` role="button" tabindex="0"` : "";
      return `<g${a}><title>${esc(tip)}</title><rect class="hit" x="${x}" y="${top}" width="${bw}" height="${h}" fill="transparent"/>${rects}${ln}
        ${i % every === 0 ? `<text x="${x + w / 2}" y="${H - 6}" text-anchor="middle">${esc(p.label)}</text>` : ""}</g>`;
    }).join("");
    return (leg ? legend(leg) : "") + `<div class="pz-cols"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(o.aria || "")}">
      <line x1="0" x2="${W}" y1="${top + h}" y2="${top + h}" stroke="var(--line)"/><line x1="0" x2="${W}" y1="${top}" y2="${top}" stroke="var(--line)" stroke-dasharray="2 3"/>
      <text x="${W}" y="${top - 4}" text-anchor="end">${esc(o.maxLabel ? o.maxLabel(max) : money(max))}</text>${g}</svg></div>`;
  }
  // rows: [{cells: [html…], open}], head: [[label, numeric?]…]
  function list(head, rows, o){
    o = o || {};
    const shown = o.limit ? rows.slice(0, o.limit) : rows;
    return `<div class="scroll pz-list"${o.max ? ` style="max-height:${o.max}px"` : ""}><table data-nosort><tr>${head.map(([l, n]) => `<th${n ? ` class="num"` : ""}>${esc(l)}</th>`).join("")}</tr>` +
      (shown.map(r => `<tr${r.open ? (/^data-/.test(r.open) ? ` ${r.open}` : ` data-pulse="${esc(r.open)}"`) + ` tabindex="0"` : ""}>${r.cells.map((c, i) => `<td${head[i] && head[i][1] ? ` class="num"` : ""}>${c == null ? "" : c}</td>`).join("")}</tr>`).join("")
        || `<tr><td colspan="${head.length}" class="meta">${esc(o.none || "None.")}</td></tr>`) + `</table></div>`
      + (o.limit && rows.length > o.limit ? `<p class="meta">${esc(`The first ${num(o.limit)} of ${num(rows.length)}.`)}</p>` : "");
  }
  // a table of the screen kept closed under "Table": wrap(id) moves an existing element in
  function fold(inner, open){ return `<details class="pz-fold"${open ? " open" : ""}><summary>Table</summary>${inner}</details>`; }
  function foldEl(el, label){
    if (!el || el.closest("details.pz-fold")) return;
    const d = document.createElement("details"); d.className = "pz-fold";
    d.innerHTML = `<summary>${esc(label || "Table")}</summary>`;
    el.parentNode.insertBefore(d, el); d.appendChild(el);
  }
  function cases(list){
    return `<div class="pz-cases">${list.map(c => `<button class="pz-case" type="button"${c.open ? (/^data-/.test(c.open) ? ` ${c.open}` : ` data-pulse="${esc(c.open)}"`) : ""}><div class="n ${c.n ? "" : "zero"}">${num(c.n)}</div><div class="t">${esc(c.t)}</div>${c.w ? `<div class="w">${esc(c.w)}</div>` : ""}</button>`).join("")}</div>`;
  }

  // ---- one pop-up per location: its areas side by side
  // Each location pop-up of a tower (Finance: results, today, sales, stock, cash…; Purchasing: spend, buying,
  // suppliers…) gets the same row of areas under its header; a click shows the same place in another area, in place
  // of this one (Back still leads where it led). Pulse.places({ids(area, key) → Set of upper-case codes of the place,
  // areas: [{k, t, draw, pop, keyOf(args)?, holds(), ready(), find(ids) → key | null, load?() → Promise, open(key)}]}).
  // draw is the name of the screen's (global) function that draws that pop-up: it is wrapped to add the row.
  let places = null;
  const UP = x => String(x == null ? "" : x).toUpperCase();
  const safe = (f, d) => { try { return f(); } catch (e) { return d; } };
  function placeIds(a, key){ return safe(() => places.ids(a, key), null) || new Set([UP(key)].filter(Boolean)); }
  function placeRow(a, key){
    const pop = document.getElementById(a.pop); if (!pop) return;
    const old = pop.querySelector(":scope > .pz-areas"); if (old) old.remove();
    const ph = pop.querySelector(":scope > .ph"); if (!ph || key == null) return;
    const ids = placeIds(a, key); if (!ids.size) return;
    const list = places.areas.filter(b => safe(() => b.holds() && (b === a || (b.ready() ? b.find(ids) != null : !!b.load)), false));
    if (list.length < 2) return;
    const el = document.createElement("div");
    el.className = "pz-areas"; el.setAttribute("role", "tablist"); el.setAttribute("aria-label", "Areas of the location"); el.__ids = ids;
    el.innerHTML = list.map(b => `<button type="button" role="tab" aria-selected="${b === a}" class="${b === a ? "on" : ""}" data-pzarea="${esc(b.k)}">${esc(b.t)}</button>`).join("");
    ph.insertAdjacentElement("afterend", el);
  }
  function placesInit(cfg){
    places = cfg;
    cfg.areas.forEach(a => {
      const fn = window[a.draw]; if (typeof fn !== "function") return;
      window[a.draw] = function () { const r = fn.apply(this, arguments); safe(() => placeRow(a, a.keyOf ? a.keyOf(arguments) : arguments[0])); return r; };
    });
  }
  async function placeFind(b, ids, btn){
    if (!safe(() => b.ready(), false) && b.load) {
      const t = btn ? btn.textContent : "";
      if (btn) { btn.disabled = true; btn.textContent = "Reading…"; }
      try { await b.load(); } catch (e) { /* the screen shows why */ }
      if (btn) { btn.textContent = t; btn.disabled = false; }
    }
    return safe(() => b.ready() ? b.find(ids) : null, null);
  }
  document.addEventListener("click", async ev => {
    const btn = ev.target.closest("[data-pzarea]"); if (!btn || !places) return;
    const row = btn.closest(".pz-areas"), b = places.areas.find(x => x.k === btn.dataset.pzarea);
    if (!b || btn.classList.contains("on") || btn.classList.contains("none") || btn.disabled) return;
    const bd = row.closest(".pl-bd"), key = await placeFind(b, row.__ids, btn);
    if (key == null) { btn.classList.add("none"); btn.title = "Not in this area for the period in view"; return; }
    if (bd && !bd.classList.contains("show")) return;              // closed while reading
    if (bd) { bd.__pzQuiet = true; bd.classList.remove("show"); }  // in its place: the trail below stays
    b.open(key);
  });
  // "loc|code": the location in the first area that has it (the screen's own first)
  on("loc", async code => {
    if (!places) return;
    const ids = placeIds(null, code), have = places.areas.filter(b => safe(() => b.holds(), false));
    const first = places.prefer ? safe(() => places.prefer(), null) : null;
    have.sort((x, y) => (y.k === first) - (x.k === first));
    for (const b of have) { const k = safe(() => b.ready() ? b.find(ids) : null, null); if (k != null) { b.open(k); return; } }
    for (const b of have) { if (!b.load) continue; const k = await placeFind(b, ids); if (k != null) { b.open(k); return; } }
  });

  // the tower's export of sheets (xlsxTable) and who may use it; every pop-up open now gets the button too
  function exporterInit(fn, allowed){ exporter = fn; exportAllowed = allowed || (() => true); shown().forEach(addExport); }

  // ---------------------------------------------------------------- the standard of the overviews (design audit v1)
  // Finance and Purchasing Overview, 17 Dec 2026: one line of context under the title, the source status in four
  // states, and a change that says its direction in words and an arrow, coloured by what is good for that figure.
  // The texts are whole English phrases, so the Albanian runtime (i18n-runtime.js) translates each one whole.
  const STD_STATE = {ok: "Complete read", reading: "Reading", partial: "Partial read", held: "Last successful read",
                     unavailable: "Unavailable"};
  // good: "up" when a rise is good (revenue, profit, cash), "down" when a fall is (costs, overdue, exceptions),
  // "neutral" when neither (D04: a fall in revenue was green)
  function stdDelta(now, base, good, vs) {
    const tail = vs ? ` <span class="std-vs">${esc(vs)}</span>` : "";
    if (now == null || base == null || !isFinite(now) || !isFinite(base) || base === 0)
      return `<span class="std-d flat">no comparison</span>`;
    const p = (now - base) / Math.abs(base) * 100, r = Math.abs(p) < 0.05 ? 0 : p;
    const cls = r === 0 || good === "neutral" ? "flat" : ((r > 0) === (good !== "down") ? "good" : "bad");
    const word = r > 0 ? "up" : r < 0 ? "down" : "unchanged";
    return `<span class="std-d ${cls}" title="${word}"><span aria-hidden="true">${r > 0 ? "↑" : r < 0 ? "↓" : "→"}</span> ${r > 0 ? "+" : r < 0 ? "−" : ""}${num(Math.abs(r), 1)}%</span>${tail}`;
  }
  // dates nobody can misread (17 Dec 2026, 17 dhj 2026), in the language of the page: written in that language here
  // and marked data-no-i18n, since the runtime would otherwise turn "Dec" into "Dhj" (the standard writes "dhj")
  const STD_MON = {en: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
                   sq: ["jan", "shk", "mar", "pri", "maj", "qer", "kor", "gus", "sht", "tet", "nën", "dhj"]};
  const stdLang = () => /^sq/i.test(document.documentElement.lang || "") ? "sq" : "en";
  function stdDate(iso, noYear) {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
    if (!m) return "";
    return `${+m[3]} ${STD_MON[stdLang()][+m[2] - 1]}${noYear ? "" : " " + m[1]}`;
  }
  // a span of days: 1–17 Dec 2026, 25 Nov – 17 Dec 2026, 20 Dec 2025 – 3 Jan 2026, one day as 17 Dec 2026
  function stdRange(a, b) {
    if (!a) return "";
    if (!b || a === b) return stdDate(a);
    if (a.slice(0, 7) === b.slice(0, 7)) return `${+a.slice(8, 10)}–${stdDate(b)}`;
    return a.slice(0, 4) === b.slice(0, 4) ? `${stdDate(a, true)} – ${stdDate(b)}` : `${stdDate(a)} – ${stdDate(b)}`;
  }
  // the period chip: the dates read against the dates compared with
  const stdVs = (cur, cmp) => cmp && cmp[0] ? `${stdRange(cur[0], cur[1])} ${stdLang() === "sq" ? "kundrejt" : "vs"} ${stdRange(cmp[0], cmp[1])}` : stdRange(cur[0], cur[1]);
  // a read time: today as 21:45, another day as 21:45, 16 Dec
  function stdAt(iso) {
    const d = iso ? new Date(iso) : null;
    if (!d || isNaN(d)) return "";
    const p2 = x => String(x).padStart(2, "0"), hm = `${p2(d.getHours())}:${p2(d.getMinutes())}`, now = new Date();
    return d.toDateString() === now.toDateString() ? hm
      : `${hm}, ${stdDate(`${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`, d.getFullYear() === now.getFullYear())}`;
  }
  // list: [{name, state: ok | reading | partial | held | unavailable, at: ISO time of the read, note, retry,
  //         label (a state named after the part read), asked (the filters chosen), scope (the filters of the figures shown)}]
  function stdStatus(el, list) {
    if (!el) return;
    el.innerHTML = (list || []).map(x => `<div class="std-src ${esc(x.state)}"><span class="dot" aria-hidden="true"></span>
      <span><b>${esc(x.label || STD_STATE[x.state] || x.state)}</b> · ${esc(x.name)}${x.at ? ` · <span class="std-at">read at <span data-no-i18n>${esc(stdAt(x.at))}</span></span>` : ""}${x.note ? `<br><span class="std-note">${esc(x.note)}</span>` : ""}${x.asked ? `<br><span class="std-note std-asked"><b>Filters chosen</b>: <span>${esc(x.asked)}</span></span>` : ""}${x.scope ? `<br><span class="std-note std-shown"><b>${esc(x.asked ? "Figures shown" : (x.scopeLabel || "This result is for"))}</b>: <span>${esc(x.scope)}</span></span>` : ""}</span>
      ${x.retry ? `<button type="button" class="mini" data-std-retry="1">Retry</button>` : ""}</div>`).join("");
    el.setAttribute("role", "status");
    if (el.closest(".view")) document.body.classList.toggle("std-other", (list || []).some(x => x.asked));   // a screen's status
  }
  // the filters of the figures shown, in the order of the filter bar: [company, scope, period vs comparison, currency].
  // A part is a text, or {text, raw: true} for one already in the page's language (dates). On a phone the last chip
  // opens the filters themselves (Filters / Filtrat), which are folded away there so the cards are seen first.
  function stdContext(el, parts) {
    if (!el) return;
    el.innerHTML = (parts || []).filter(Boolean).map(p => typeof p === "object"
      ? `<span class="std-chip"${p.raw ? " data-no-i18n" : ""}>${esc(p.text)}</span>` : `<span class="std-chip">${esc(p)}</span>`).join("")
      + `<button type="button" class="std-chip std-filt" data-std-filters aria-controls="${esc(el.dataset.filters || "")}" aria-expanded="${document.body.classList.contains("std-fopen")}">`
      + `<span aria-hidden="true">⚙</span> Filters</button>`;
  }
  function stdFilters(open) {
    const on = open == null ? !document.body.classList.contains("std-fopen") : !!open;
    document.body.classList.toggle("std-fopen", on);
    document.querySelectorAll("[data-std-filters]").forEach(b => b.setAttribute("aria-expanded", String(on)));
    const box = document.querySelector("main > .filters");
    if (on && box) { const f = box.querySelector("select, input, button"); if (f) f.focus({preventScroll: false}); }
  }
  document.addEventListener("click", e => { if (e.target.closest && e.target.closest("[data-std-filters]")) stdFilters(); });
  document.addEventListener("keydown", e => {   // Escape in the open filters folds them and goes back to their button
    if (e.key !== "Escape" || !document.body.classList.contains("std-fopen")) return;
    if (!(e.target.closest && e.target.closest("main > .filters")) || document.querySelector(".rsel-list:not([hidden]), .dimf-list:not([hidden])")) return;
    stdFilters(false); const b = document.querySelector("[data-std-filters]"); if (b) b.focus();
  });
  // KPI cards that open something: reachable and opened with the keyboard as a button (D14, D23)
  function stdCards(root) {
    (root || document).querySelectorAll(".kpi.clickable").forEach(c => {
      if (c.dataset.stdCard) return;
      c.dataset.stdCard = "1"; c.tabIndex = 0; c.setAttribute("role", "button");
      c.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); c.click(); } });
    });
  }

  window.Pulse = {pop, on, open, tiles, panel, legend, bars, cols, list, fold, foldEl, cases, esc, num, money, scan, places: placesInit,
    exporter: exporterInit, sheets: popSheets,
    std: {delta: stdDelta, status: stdStatus, context: stdContext, cards: stdCards, at: stdAt, date: stdDate,
          range: stdRange, vs: stdVs, filters: stdFilters, lang: stdLang}};
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", scan); else scan();
})();
