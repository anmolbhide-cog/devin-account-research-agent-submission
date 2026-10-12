"""The company card: a fixed set of answers to the questions a rep asks first (HQ, headcount and growth, industry,
business model, who they sell to, revenue, net income, funding, founded, ownership) with one line each, built from
the reconciled Facts of a run. Nothing here is inferred: every line carries the fact id, its confidence and the
first source URL, and a question the run could not answer is a null with a plain reason.

Shape (GET /accounts/{domain}/brief -> company_card, and GET /accounts/{domain}/company-card):
  {hq, industry, business_model, sells_to, revenue, net_income, fiscal_year_end, funding, founded, ownership, one_liner,
   engineering_locations, headcount: {total, engineering, sec_reported, growth_6m, growth_12m, series, summary},
   basis, sources: [...], name, domain}
Every leaf is {value, display, fact_id, confidence, as_of, agreement, source, url, reason} where reason is None when
the value is known and "not found" (or a more specific sentence) when it is not. revenue and net_income also carry
`prior` ({value, fiscal_year, change_pct, direction} from the prior-year fact) so the card can say which way they moved.
"""
from __future__ import annotations

from typing import Any

__all__ = ["CARD_FIELDS", "build_company_card", "card_fields", "fmt_money", "headcount_words"]

# card key -> fact field. Headcount lives under a nested key; funding merges two facts.
CARD_FIELDS: dict[str, str] = {
    "one_liner": "company.one_liner",
    "hq": "company.hq",
    "industry": "company.industry",
    "business_model": "company.business_model",
    "sells_to": "company.sells_to",
    "revenue": "company.revenue",
    "net_income": "company.net_income",
    "fiscal_year_end": "company.fiscal_year_end",
    "founded": "company.founded",
    "ownership": "company.ownership",
    "engineering_locations": "company.engineering_locations",
}
HEADCOUNT_FIELDS: dict[str, str] = {
    "total": "company.headcount.total",
    "engineering": "company.headcount.engineering",
    "sec_reported": "company.headcount.sec_reported",
    "growth_6m": "company.headcount.growth_6m",
    "growth_12m": "company.headcount.growth_12m",
    "series": "company.headcount.series",
}
FUNDING_FIELDS = ("company.funding.last_round", "company.funding.total")
PRIOR_FIELDS = {"revenue": "company.revenue.prior_year", "net_income": "company.net_income.prior_year"}
# Facts the card already answers; the overview grid shows everything else.
_ALSO_COVERED = ("company.is_public", "company.ticker", "company.legal_name", "company.headcount.by_country") + tuple(PRIOR_FIELDS.values())
SEC_SOURCES = ("sec.xbrl", "sec.10-K", "sec.tickers", "sec.submissions")

MODEL_WORDS = {"b2b": "B2B", "b2c": "B2C", "both": "B2B and B2C", "marketplace": "Marketplace", "public_sector": "Public sector"}
OWNERSHIP_WORDS = {"public": "Public", "private": "Private", "subsidiary": "Subsidiary", "nonprofit": "Nonprofit",
                   "government": "Government", "education": "Education", "unknown": "Unknown"}


def card_fields() -> set[str]:
    """Every fact field the card renders (used by the UI to keep them out of the generic grid)."""
    return set(CARD_FIELDS.values()) | set(HEADCOUNT_FIELDS.values()) | set(FUNDING_FIELDS) | set(_ALSO_COVERED)


def fmt_money(v: Any, unit: str | None = "USD") -> str:
    """187267000000 -> $187.3B; a Crustdata "lo-hi" estimate range stays a range."""
    if isinstance(v, str):
        if "-" in v and v.replace(",", "").replace("-", "").isdigit():
            lo, hi = (int(x.replace(",", "")) for x in v.split("-", 1))
            return f"{fmt_money(lo)} to {fmt_money(hi)} (estimate)"
        return v
    try:
        n = float(v)
    except (TypeError, ValueError):
        return str(v)
    sign = "-" if n < 0 else ""
    a = abs(n)
    cur = "$" if (unit or "USD").upper().startswith("USD") else ""
    if a >= 1e9:
        s = f"{a / 1e9:.1f}B"
    elif a >= 1e6:
        s = f"{a / 1e6:.1f}M"
    elif a >= 1e3:
        s = f"{a / 1e3:.0f}K"
    else:
        s = f"{a:,.0f}"
    return f"{sign}{cur}{s}" + ("" if cur else f" {unit}")


def _pct(v: Any, window: str) -> str:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return str(v)
    return f"{'+' if n > 0 else ''}{n:.1f}% over {window}"


def _signed_words(pct: float | None, what: str = "", flat_below: float = 1.0) -> str | None:
    """+3.4 -> 'grew 3.4%'; -2.0 -> 'shrank 2.0%'; |x| < flat_below -> 'flat'. `what` is prefixed ('engineering flat')."""
    if pct is None:
        return None
    try:
        n = float(pct)
    except (TypeError, ValueError):
        return None
    lead = f"{what} " if what else ""
    if abs(n) < flat_below:
        return f"{lead}flat".strip()
    verb = "grew" if n > 0 else "shrank"
    return f"{lead}{verb} {abs(n):.1f}%".strip()


def _month_word(d: str | None) -> str:
    """'2026-09-11' -> 'Sep 2026'."""
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    s = str(d or "")
    try:
        return f"{months[int(s[5:7]) - 1]} {s[:4]}"
    except (ValueError, IndexError):
        return s[:10]


def headcount_words(series: dict[str, Any] | None, growth_12m: Any = None, growth_6m: Any = None) -> str | None:
    """One plain sentence about size and direction: 'Grew 28.8% in the last 12 months (187,181 people, Sep 2026);
    engineering grew 10.4% (29,572, Nov 2025).' Growth facts win over the series-derived figure when both exist."""
    series = series if isinstance(series, dict) else {}
    pts = [p for p in (series.get("points") or []) if isinstance(p, dict)]
    g12 = growth_12m if growth_12m is not None else series.get("growth_12m_pct")
    g6 = growth_6m if growth_6m is not None else series.get("growth_6m_pct")
    parts: list[str] = []
    main = _signed_words(g12)
    if main:
        s = f"{main[0].upper()}{main[1:]} in the last 12 months"
    elif _signed_words(g6):
        w = _signed_words(g6)
        s = f"{w[0].upper()}{w[1:]} in the last 6 months"
    else:
        s = ""
    last = pts[-1] if pts else None
    if last and last.get("total") is not None:
        s = (s + f" ({int(last['total']):,} people, {_month_word(last.get('date'))})") if s else f"{int(last['total']):,} people ({_month_word(last.get('date'))})"
    if s:
        parts.append(s)
    eng_pts = [p for p in pts if p.get("engineering") is not None]
    ew = _signed_words(series.get("engineering_growth_12m_pct"), "engineering")
    if eng_pts:
        e = eng_pts[-1]
        tail = f"{int(e['engineering']):,}, {_month_word(e.get('date'))}"
        parts.append(f"{ew} ({tail})" if ew else f"engineering {tail}")
    if not parts:
        return None
    return "; ".join(parts) + "."


def _display(key: str, f: dict[str, Any]) -> str:
    v = f.get("value")
    if key == "hq":
        return str(v)
    if key == "fiscal_year_end" and isinstance(v, dict):
        return str(v.get("month_name") or v.get("label") or "")
    if key == "sec_reported":
        try:
            return f"{int(float(v)):,}"
        except (TypeError, ValueError):
            return str(v)
    if key == "series":
        return headcount_words(v) or ""
    if key == "industry" and isinstance(v, dict):
        s = str(v.get("primary") or v.get("sic_description") or v.get("naics_description") or "")
        if v.get("sic"):
            s += f" (SIC {v['sic']}" + (f", {v['sic_description']}" if v.get("sic_description") and v["sic_description"] != v.get("primary") else "") + ")"
        return s
    if key == "business_model":
        return MODEL_WORDS.get(str(v), str(v))
    if key == "sells_to" and isinstance(v, dict):
        s = str(v.get("summary") or "; ".join(f"{x.get('name')}: {x.get('who')}" for x in v.get("segments") or []))
        extras = [f"How they sell: {v['how']}" if v.get("how") else "", f"Where: {v['where']}" if v.get("where") else ""]
        extras = [e.rstrip(".") + "." for e in extras if e]
        return " ".join([s.rstrip(".") + "." if s else ""] + extras).strip()
    if key in ("revenue", "net_income"):
        return fmt_money(v, f.get("unit") or "USD")
    if key == "founded":
        return str(v)
    if key == "ownership" and isinstance(v, dict):
        kind = OWNERSHIP_WORDS.get(str(v.get("kind")), str(v.get("kind")))
        if v.get("kind") == "public" and v.get("ticker"):
            return f"{kind} ({v.get('exchange') + ': ' if v.get('exchange') else ''}{v['ticker']})"
        if v.get("kind") == "subsidiary" and v.get("parent"):
            return f"{kind} of {v['parent']}"
        return kind
    if key == "engineering_locations" and isinstance(v, list):
        return ", ".join(f"{x.get('location')} ({x.get('postings')})" for x in v if isinstance(x, dict))
    if key == "total" or key == "engineering":
        try:
            return f"{int(float(v)):,}"
        except (TypeError, ValueError):
            return str(v)
    if key == "growth_6m":
        return _pct(v, "6 months")
    if key == "growth_12m":
        return _pct(v, "12 months")
    return str(v)


def _leaf(key: str, f: dict[str, Any] | None, reason: str | None = None) -> dict[str, Any]:
    if f is None:
        return {"value": None, "display": None, "fact_id": None, "confidence": None, "as_of": None, "agreement": None,
                "source": None, "url": None, "tier": None, "evidence": [], "reason": reason or "not found"}
    evs = [e for e in (f.get("evidence") or []) if isinstance(e, dict)]
    ev = evs[0] if evs else {}
    return {"value": f.get("value"), "display": _display(key, f), "fact_id": f.get("id"), "confidence": f.get("confidence"),
            "as_of": f.get("as_of"), "agreement": f.get("agreement"), "source": ev.get("source"), "url": ev.get("url"),
            "tier": ev.get("tier"),
            "evidence": [{"source": e.get("source"), "tier": e.get("tier"), "url": e.get("url"), "quote": e.get("quote"),
                          "observed_at": e.get("observed_at"), "retrieved_at": e.get("retrieved_at"), "extractor": e.get("extractor")} for e in evs[:4]],
            "reason": None}


def _funding(by: dict[str, dict[str, Any]], ownership: dict[str, Any] | None) -> dict[str, Any]:
    last, total = by.get(FUNDING_FIELDS[0]), by.get(FUNDING_FIELDS[1])
    if not last and not total:
        kind = ((ownership or {}).get("value") or {}).get("kind") if ownership else None
        if kind == "public":
            return _leaf("funding", None, "public company; venture funding rounds do not apply")
        return _leaf("funding", None)
    f = last or total
    lv = (last or {}).get("value") if last else None
    parts = []
    if isinstance(lv, dict) and (lv.get("type") or lv.get("amount_usd")):
        parts.append(" ".join(x for x in (str(lv.get("type") or "").strip(), fmt_money(lv["amount_usd"]) if lv.get("amount_usd") else "") if x)
                     + (f" ({str(lv['date'])[:10]})" if lv.get("date") else ""))
    if total and total.get("value") is not None:
        parts.append(f"{fmt_money(total['value'])} raised in total")
    leaf = _leaf("funding", f)
    leaf["value"] = {"last_round": lv, "total_usd": (total or {}).get("value")}
    leaf["display"] = "; ".join(parts) or leaf["display"]
    leaf["confidence"] = min(x["confidence"] for x in (last, total) if x and x.get("confidence") is not None) if (last or total) else None
    return leaf


def _prior(leaf: dict[str, Any], prior_fact: dict[str, Any] | None) -> dict[str, Any] | None:
    """{value, fiscal_year, as_of, change_pct, direction, url} for a money line, from its prior-year fact."""
    if not prior_fact or prior_fact.get("value") is None or leaf.get("value") is None:
        return None
    try:
        now, then = float(leaf["value"]), float(prior_fact["value"])
    except (TypeError, ValueError):
        return None
    evs = [e for e in (prior_fact.get("evidence") or []) if isinstance(e, dict)]
    out: dict[str, Any] = {"value": then, "display": fmt_money(then, prior_fact.get("unit") or "USD"), "as_of": prior_fact.get("as_of"),
                           "fiscal_year": _fy(prior_fact.get("as_of")), "url": evs[0].get("url") if evs else None,
                           "change_pct": None, "direction": None}
    if then != 0:
        pct = (now - then) / abs(then) * 100.0
        out["change_pct"] = round(pct, 1)
        if now < 0 <= then:
            out["direction"] = "swung to a loss"
        elif then < 0 <= now:
            out["direction"] = "swung to a profit"
        elif abs(pct) < 0.5:
            out["direction"] = "flat"
        else:
            out["direction"] = "up" if pct > 0 else "down"
    return out


def _fy(as_of: str | None) -> str | None:
    s = str(as_of or "")
    return f"FY{s[:4]}" if len(s) >= 4 and s[:4].isdigit() else None


def _money_display(leaf: dict[str, Any], prior: dict[str, Any] | None) -> str | None:
    """'$187.3B (FY2025, 10-K), up 1.2% from FY2024' for a filed figure; the estimate range is left as it is."""
    if leaf.get("value") is None or leaf.get("display") is None:
        return leaf.get("display")
    s = str(leaf["display"])
    if (leaf.get("source") or "") in SEC_SOURCES:
        fy = _fy(leaf.get("as_of"))
        s += f" ({fy}, 10-K)" if fy else " (10-K)"
        if prior and prior.get("direction"):
            d, p = prior["direction"], prior.get("change_pct")
            pfy = prior.get("fiscal_year") or "the year before"
            if d in ("up", "down") and p is not None:
                s += f", {d} {abs(p):.1f}% from {pfy}"
            elif d == "flat":
                s += f", flat against {pfy}"
            else:
                s += f", {d} from {prior['display']} in {pfy}"
    return s


def _basis(card: dict[str, Any]) -> str:
    """One sentence saying where the card's answers come from, so a rep knows how much to trust the filings path."""
    kind = ((card["ownership"].get("value") or {}).get("kind")) if card["ownership"].get("value") else None
    sec = any((leaf.get("source") or "") in SEC_SOURCES for leaf in (card["industry"], card["sells_to"], card["revenue"], card["net_income"], card["headcount"]["sec_reported"]))
    if sec:
        return ("Public company: industry, who they sell to, revenue, net income and the reported employee count come from SEC filings "
                "(the latest 10-K and its XBRL data); headcount over time comes from LinkedIn profiles via Crustdata.")
    if kind == "public":
        return ("Public company without a usable SEC filing on record: industry and who they sell to come from the company website and "
                "LinkedIn (Crustdata); revenue is an estimate when shown.")
    return ("Private company, so no SEC filings: industry and who they sell to come from the company website and LinkedIn (Crustdata); "
            "revenue is an estimate when shown; headcount over time comes from LinkedIn profiles via Crustdata.")


def build_company_card(facts: list[dict[str, Any]], account: dict[str, Any] | None = None) -> dict[str, Any]:
    """The card from a run's facts (dicts, as the API holds them). Pure; safe to call on every brief read."""
    by = {f.get("field"): f for f in facts if isinstance(f, dict)}
    account = account or {}
    card: dict[str, Any] = {"domain": account.get("domain"), "name": account.get("name")}
    for key, field in CARD_FIELDS.items():
        card[key] = _leaf(key, by.get(field))
    kind = ((card["ownership"].get("value") or {}).get("kind")) if card["ownership"].get("value") else None
    if card["net_income"]["reason"] and kind and kind != "public":
        card["net_income"]["reason"] = "not found (only public companies file it)"
    if card["revenue"]["reason"] and kind and kind != "public":
        card["revenue"]["reason"] = "not found (no filing and no estimate on record)"
    for key, pfield in PRIOR_FIELDS.items():
        prior = _prior(card[key], by.get(pfield))
        card[key]["prior"] = prior
        card[key]["display"] = _money_display(card[key], prior)
    if card["fiscal_year_end"]["reason"] and kind and kind != "public":
        card["fiscal_year_end"]["reason"] = "not found (no SEC filer record for a private company)"
    card["headcount"] = {k: _leaf(k, by.get(field)) for k, field in HEADCOUNT_FIELDS.items()}
    hc = card["headcount"]
    if hc["sec_reported"]["reason"] and kind and kind != "public":
        hc["sec_reported"]["reason"] = "not found (only public companies report it in a 10-K)"
    hc["summary"] = headcount_words(hc["series"].get("value"), hc["growth_12m"].get("value"), hc["growth_6m"].get("value"))
    card["funding"] = _funding(by, card["ownership"])
    # legal name: the first line of the card when it differs from the display name
    legal = by.get("company.legal_name")
    card["legal_name"] = legal.get("value") if legal else None
    # sources: every distinct evidence behind a card line, with the lines it supports
    seen: dict[tuple[str, str | None], dict[str, Any]] = {}
    for key, field in list(CARD_FIELDS.items()) + list(HEADCOUNT_FIELDS.items()) + [("funding", f) for f in FUNDING_FIELDS] + list(PRIOR_FIELDS.items()):
        f = by.get(field)
        for ev in (f or {}).get("evidence") or []:
            k = (ev.get("source") or "", ev.get("url"))
            row = seen.setdefault(k, {"source": k[0], "url": k[1], "tier": ev.get("tier"), "fields": []})
            if key not in row["fields"]:
                row["fields"].append(key)
    card["sources"] = sorted(seen.values(), key=lambda r: (r.get("tier") or 9, r["source"]))
    answered = [k for k in list(CARD_FIELDS) + ["funding"] if card[k]["value"] is not None] + [f"headcount.{k}" for k, v in hc.items() if isinstance(v, dict) and v.get("value") is not None]
    card["answered"] = answered
    card["basis"] = _basis(card)
    return card
