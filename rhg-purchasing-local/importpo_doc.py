"""Buying → Import orders: the approval form as a PDF (to sign or file in SharePoint with the order's name) and its
figures as Excel (the sections and every Item Ledger Entry the form was worked out from)."""
import io
from datetime import date, timedelta

import importpo
import xlsxpdf
import xlsxtable

T = xlsxpdf.text
ACTIONS = {"created": "Created", "edited": "Edited", "submitted": "Prepared and sent", "verified": "Verified",
           "approve": "Approved", "approve_changed": "Approved with changed quantities", "reject": "Rejected",
           "return": "Sent back for changes", "attached": "File attached", "removed file": "File removed",
           "linked": "Order linked"}
STEP = {"draft": "Prepared: Purchasing coordinator / Purchase manager", "verification": "Verified the consumption: Cost Controller",
        "approval": "Approved: Head of purchasing", "cfo": "Additional approval: CFO"}


def _n(v, d=2):
    if v is None or v == "":
        return "–"
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    s = f"{abs(x):,.{d}f}"
    return ("-" if x < 0 else "") + s


def _pct(v):
    return "–" if v is None else f"{v:g}%"


def signatures(v):
    """[(role, name, date, how)] of the steps taken, the last of each kind."""
    out = {}
    for e in v["events"]:
        if e["action"] == "submitted":
            out["draft"] = (e["who"], e["at"], "Sent in pulse")
        elif e["action"] == "verified":
            out["verification"] = (e["who"], e["at"], "Verified in pulse")
        elif e["action"] in ("approve", "approve_changed", "reject") and e["step"] in ("approval", "cfo"):
            out[e["step"]] = (e["who"], e["at"], ACTIONS[e["action"]] + " in pulse")
        elif e["action"] == "return":
            out.pop("approval", None), out.pop("cfo", None), out.pop("verification", None)
    return [(STEP[k], *(out.get(k) or ("", "", ""))) for k in ("draft", "verification", "approval", "cfo")]


def render_pdf(v):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle, KeepTogether

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm,
                            bottomMargin=12 * mm, title=T(f"Import approval form {v['po_no'] or v['id']}"))
    st = {"h1": ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=14, leading=17, spaceAfter=2),
          "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=10.5, leading=13, spaceBefore=8, spaceAfter=4),
          "p": ParagraphStyle("p", fontName="Helvetica", fontSize=8, leading=10),
          "s": ParagraphStyle("s", fontName="Helvetica", fontSize=7, leading=8.6, textColor=colors.HexColor("#555555")),
          "c": ParagraphStyle("c", fontName="Helvetica", fontSize=7, leading=8.4)}
    P = lambda t, s="c": Paragraph(T(str(t if t is not None else "")).replace("&", "&amp;").replace("<", "&lt;"), st[s])  # noqa: E731
    line = colors.HexColor("#c9c4b8")
    head_bg = colors.HexColor("#efe9dc")

    def table(rows, widths, head=True, align_from=None):
        t = Table([[P(c) if not hasattr(c, "wrap") else c for c in r] for r in rows], colWidths=widths, repeatRows=1 if head else 0)
        style = [("GRID", (0, 0), (-1, -1), 0.4, line), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                 ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                 ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
        if head:
            style.append(("BACKGROUND", (0, 0), (-1, 0), head_bg))
        t.setStyle(TableStyle(style))
        return t

    ev, s, inp = v["eval"] or {}, v["snapshot"], v["inputs"]
    H, hd, po, tot = inp.get("header") or {}, ev.get("header") or {}, s.get("po") or {}, ev.get("totals") or {}
    vend = s.get("vendor") or {}
    fx = s.get("fx") or {}
    cur, loc = tot.get("currency") or "", tot.get("local") or "ALL"
    story = [P("Import purchase approval form (PO Import)", "h1"),
             P(f"Formular Miratimi për Blerje Importi · form no. {v['id']} · {v['company']} · status: {v['status_label']}"
               f" · printed {date.today().isoformat()}", "s"), Spacer(1, 4)]
    nxt = ""
    if hd.get("arrival") and hd.get("next_order_days") is not None:
        nxt = (date.fromisoformat(hd["arrival"]) + timedelta(days=int(hd["next_order_days"] or 0))).isoformat()
    a_rows = [["Field", "Value", "Field", "Value"],
              ["Company in BC", v["company"], "Purchase order in BC", v["po_no"] or "(not created yet)"],
              ["Vendor", f"{vend.get('no') or v['vendor_no']} {vend.get('name') or v['vendor_name']}", "Country of origin", po.get("country") or vend.get("country") or "–"],
              ["Purchaser Code", po.get("purchaser") or "–", "Receiving location", hd.get("location") or "–"],
              ["Requested receipt date", po.get("requested") or "–", "Vendor lead time (days)", _n(hd.get("lead_days"), 0)],
              ["Delivery terms (Incoterms)", po.get("incoterms") or H.get("incoterms") or vend.get("incoterms") or "–",
               "Currency and rate", f"{cur} · 1 {cur} = {_n(fx.get('rate'), 4)} {loc} (BC, from {fx.get('date') or '–'})" if fx.get("rate") and cur != loc else loc],
              ["Payment terms", po.get("terms") or vend.get("terms") or "–", "Next order planned", f"{nxt} ({_n(hd.get('next_order_days'), 0)} days after arrival)" if nxt else "–"]]
    story += [P("Section A — The order", "h2"), table(a_rows, [45 * mm, 85 * mm, 45 * mm, 98 * mm])]
    lines = ev.get("lines") or []
    it_rows = [["#", "Item", "Description", "UoM", "Quantity", f"Unit price ({cur})", f"Value ({cur})", "Shelf life (days)", "Storage"]]
    for n, x in enumerate(lines, 1):
        it_rows.append([n, x["item"], x["description"], x["uom"], _n(x["C"]["g"], 2), _n(x["D"]["price"], 2), _n(x["D"]["value"], 2),
                        _n(x["C"]["shelf_days"], 0), importpo.STORAGE.get(x["C"]["storage"], "–")])
    it_rows.append(["", "", "Total", "", "", "", _n(tot.get("value"), 2), "", ""])
    story += [Spacer(1, 4), table(it_rows, [8 * mm, 22 * mm, 85 * mm, 12 * mm, 24 * mm, 26 * mm, 28 * mm, 24 * mm, 44 * mm])]
    # B
    W = hd.get("windows") or {}
    b_rows = [["Item", "Purchases", "Recorded (assembly + sale)", "Adjustments − / +", "Real consumption", "Theoretical (sales × recipes)",
               f"Out of {hd.get('location') or 'MAGAZINE'} to locations", "Same months last year (real)", "Months covered, last year (real)",
               "Difference", "Result"]]
    for x in lines:
        B = x["B"]
        w, ly, se, th = B["base"], B["ly"] or {}, B["season"] or {}, B["theory"]
        res = {"ok": "Go on: real consumption", "lower": "Go on: the lower of the two", "stop": "Stop: Cost Controller verifies",
               "no_basis": "Stop: no real consumption"}[B["status"]]
        if B["verified"]:
            res += f" · verified {_n(B['verified']['monthly'], 2)}/month by {B['verified']['by']}"
        b_rows.append([f"{x['item']} {x['description']}", f"{_n(w['purchases'])} ({_n(w['m']['purchases'])}/mo)",
                       f"{_n(w['recorded'])} ({_n(w['m']['recorded'])}/mo)", f"−{_n(w['neg'])} / +{_n(w['pos'])}",
                       f"{_n(w['real'])} ({_n(w['m']['real'])}/mo)",
                       f"{_n(th['qty'])} ({_n(th['m'])}/mo) · {_pct(th['diff'])}" if th else "not in any recipe sold",
                       f"{_n(w['tout'])} ({_n(w['m']['tout'])}/mo)", f"{_n(ly.get('real'))} ({_n((ly.get('m') or {}).get('real'))}/mo)" if ly else "–",
                       f"{_n(se.get('real'))} ({_n((se.get('m') or {}).get('real'))}/mo)" if se else "–", _pct(B["diff"]), res])
    story += [P(f"Section B — Need analysis (all locations; {W.get('base', [''])[0]} to {W.get('base', [''])[-1]}, "
                f"{len(W.get('base') or [])} months; real = opening stock + purchases − closing stock)", "h2"),
              table(b_rows, [40 * mm, 22 * mm, 24 * mm, 20 * mm, 24 * mm, 30 * mm, 22 * mm, 22 * mm, 22 * mm, 15 * mm, 32 * mm]),
              P(f"Difference = |recorded − real| ÷ real. Up to {v['params']['diff_ok']:g}%: go on with the real consumption; "
                f"{v['params']['diff_ok']:g}–{v['params']['diff_stop']:g}%: the lower of the two with the reason; above "
                f"{v['params']['diff_stop']:g}% (or the theoretical use off by more): stop until the Cost Controller verifies "
                f"the recipes and the postings. Purchases come first: they rest on invoices.", "s")]
    # C
    c_rows = [["Item", "a monthly", "b months", "c safety", "d stock now", "e open orders", "f = a·b+c−d−e", "g ordered",
               "h months held", "i shelf life (months)", "j h ≤ 70%·i", "Max cover", "k g vs f", "Reason"]]
    for x in lines:
        C = x["C"]
        c_rows.append([f"{x['item']} {x['description']}", _n(C["a"]), _n(C["b"]), _n(C["c"]), _n(C["d"]), _n(C["e"]), _n(C["f"]),
                       _n(C["g"]), _n(C["h"]), _n(C["i"]), "Yes" if C["j"] else "No" if C["j"] is False else "–",
                       ("–" if C["max_cover"] is None else f"{C['max_cover']:g} · {'ok' if C['cover_ok'] else 'above'}"),
                       _pct(C["k"]), C["reason"] or ("required" if C["need_reason"] else "")])
    story += [P(f"Section C — Quantity (b = lead time {_n(hd.get('lead_days'), 0)} + {_n(hd.get('next_order_days'), 0)} days "
                f"to the next order = {_n(hd.get('cover_months'))} months{'; seasonality applied' if hd.get('season') else ''})", "h2"),
              table(c_rows, [42 * mm, 17 * mm, 15 * mm, 16 * mm, 18 * mm, 18 * mm, 20 * mm, 18 * mm, 17 * mm, 18 * mm, 16 * mm, 18 * mm, 15 * mm, 25 * mm])]
    # D
    d_rows = [["Item", f"Price ({cur})", f"Price ({loc})", "Last direct cost (card)", "Last purchase (actual cost)", "Change",
               "Price list", f"Extra costs ({loc})", f"Landed per unit ({loc})", f"Landed total ({loc})"]]
    for x in lines:
        D = x["D"]
        lp = D.get("last_purchase") or {}
        pl = "; ".join(f"{_n(c['price'])} {c.get('currency') or loc}" + (f" min {_n(c['min_qty'], 0)}" if c.get("min_qty") else "")
                       for c in (D.get("contracts") or [])[:2]) or "none"
        d_rows.append([f"{x['item']} {x['description']}", _n(D["price"]), _n(D["price_local"]), _n(D["last_direct"]),
                       f"{_n(lp.get('unit'))} ({lp.get('date') or '–'})" if lp else "–", _pct(D["change"]), pl,
                       _n(D.get("extras_local")), _n(D.get("landed_unit")), _n(D.get("landed_total"))])
    ex = H.get("extra") or {}
    d_rows.append(["Total", _n(tot.get("value")), _n(tot.get("value_local")), "", "", "", "",
                   _n(tot.get("extras")), "", _n(tot.get("landed"))])
    story += [P("Section D — Price and full cost", "h2"),
              table(d_rows, [50 * mm, 22 * mm, 24 * mm, 26 * mm, 32 * mm, 16 * mm, 34 * mm, 22 * mm, 24 * mm, 24 * mm]),
              P(f"Extra costs (estimates, {loc}): transport {_n(ex.get('transport'))}, customs {_n(ex.get('customs'))}, excise "
                f"{_n(ex.get('excise'))}, other {_n(ex.get('other'))}; allocated by value. Stock value after arrival (capital "
                f"tied up): {_n(tot.get('capital'))} {loc}. Alternative offer: {H.get('alt_vendor') or '–'}"
                f"{(' at ' + str(H.get('alt_price'))) if H.get('alt_price') else ''}.", "s")]
    # E
    e_rows = [["Risk", "Assessment", "Measure"]] + [[r["label"], r["level"] or "–", r["measure"]] for r in ev.get("risks") or []]
    story += [KeepTogether([P("Section E — Risks and checklist", "h2"), table(e_rows, [85 * mm, 30 * mm, 158 * mm])])]
    ck = [[("[x]" if ok else "[ ]" if ok is not None else "[–]"), t] for t, ok in ev.get("checks") or []]
    story += [Spacer(1, 4), table(ck, [10 * mm, 263 * mm], head=False)]
    # F
    sig = [["Role", "Name", "Date", "Signature"]] + [[r, n, a.replace("T", " ") if a else "", h] for r, n, a, h in signatures(v)]
    dec = v.get("decision") or {}
    outcome = {"approved": "Approved", "approved_changed": "Approved with changed quantity", "rejected": "Rejected"}.get(dec.get("outcome"), "–")
    if dec.get("qty"):
        outcome += ": " + ", ".join(f"{k} {_n(q)}" for k, q in dec["qty"].items())
    comments = [f"{e['at'].replace('T', ' ')} {e['who']}: {e['comment']}" for e in v["events"]
                if e["comment"] and e["action"] in ("submitted", "verified", "approve", "approve_changed", "reject", "return")]
    story += [KeepTogether([P("Section F — Signatures", "h2"), table(sig, [95 * mm, 60 * mm, 38 * mm, 80 * mm]),
                            Spacer(1, 4), P(f"Decision: {outcome}", "p")] + [P(c, "s") for c in comments])]
    story += [Spacer(1, 6), P(f"Read from Business Central on {str(s.get('read_at') or '').replace('T', ' ')} (item ledger entries "
                              f"since {s.get('ledger_from') or '–'}, {s.get('ledger_rows') or 0} entries). Nothing is written to "
                              f"Business Central: release the order there after approval and file this form in SharePoint "
                              f"(RHG-Blerje → 06_Importe_dhe_Dogana) with the order's name.", "s")]
    files = v.get("files") or []
    if files:
        story.append(P("Attached in pulse: " + "; ".join(f["name"] for f in files), "s"))
    doc.build(story)
    return buf.getvalue()


def render_xlsx(v, ledger):
    ev = v["eval"] or {}
    lines = ev.get("lines") or []
    tot = ev.get("totals") or {}
    b = {"title": "Section B", "header": ["Item", "Description", "UoM", "Purchases", "Recorded", "Assembly consumption", "Sale",
                                           "Negative adj.", "Positive adj.", "Opening stock", "Closing stock", "Real consumption",
                                           "Real per month", "Theoretical", "Out of the receiving location", "Last year real",
                                           "Covered months last year real", "Difference %", "Result"],
         "formats": ["text", "text", "text"] + ["qty"] * 14 + ["num", "text"],
         "rows": [[x["item"], x["description"], x["uom"], x["B"]["base"]["purchases"], x["B"]["base"]["recorded"],
                   x["B"]["base"]["asm"], x["B"]["base"]["sale"], x["B"]["base"]["neg"], x["B"]["base"]["pos"],
                   x["B"]["base"]["opening"], x["B"]["base"]["closing"], x["B"]["base"]["real"], x["B"]["base"]["m"]["real"],
                   (x["B"]["theory"] or {}).get("qty"), x["B"]["base"]["tout"], (x["B"]["ly"] or {}).get("real"),
                   (x["B"]["season"] or {}).get("real"), x["B"]["diff"], x["B"]["status"]] for x in lines]}
    c = {"title": "Section C and D", "header": ["Item", "a monthly", "b months", "c safety", "d stock", "e open orders", "f worked out",
                                                 "g ordered", "h months held", "i shelf life months", "j within 70%", "k %", "Reason",
                                                 f"Price {tot.get('currency') or ''}", f"Price {tot.get('local') or 'ALL'}",
                                                 "Last direct cost", "Change %", "Landed total"],
         "formats": ["text"] + ["qty"] * 9 + ["text", "num", "text", "qty", "qty", "qty", "num", "num"],
         "rows": [[x["item"], x["C"]["a"], x["C"]["b"], x["C"]["c"], x["C"]["d"], x["C"]["e"], x["C"]["f"], x["C"]["g"], x["C"]["h"],
                   x["C"]["i"], {True: "Yes", False: "No"}.get(x["C"]["j"], ""), x["C"]["k"], x["C"]["reason"], x["D"]["price"],
                   x["D"]["price_local"], x["D"]["last_direct"], x["D"]["change"], x["D"].get("landed_total")] for x in lines]}
    led = {"title": "Item Ledger Entries", "header": ["Entry No.", "Posting date", "Entry type", "Item", "Location", "Quantity",
                                                       "Cost amount (actual)", "Document No."],
           "formats": ["int", "date", "text", "text", "text", "qty", "num", "text"], "rows": ledger}
    notes = [f"Import approval form no. {v['id']} · {v['company']} · order {v['po_no'] or '(not created yet)'} · {v['status_label']}",
             f"Read from Business Central on {(v['snapshot'] or {}).get('read_at') or ''}; every location of the company.",
             "Real consumption = opening stock + purchases − closing stock; the stock at a month end is today's stock less "
             "every movement after it. Recorded = Assembly Consumption + Sale. Theoretical = sales × today's recipes (Finance).",
             "Nothing is written to Business Central."]
    return xlsxtable.render([b, c, led], notes)
