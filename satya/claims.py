"""Claim checker (G): judge a sustainability sentence against this ledger.

Parsing: rules first; if GROQ_API_KEY is set, an LLM may parse the sentence into a structured claim.
Judging: always rules over ledger numbers, never the LLM. Wording: "consistent with this ledger", never "certified".
"""
import json
import os
import re

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
SOLAR_WORDS = r"(solar|renewable|clean|green|sun)"


def parse_rules(text):
    t = text.lower()
    period = None
    for m, k in MONTHS.items():
        if re.search(rf"\b{m}[a-z]*\b", t):
            period = k
    if re.search(r"carbon[- ]neutral|net[- ]zero|zero[- ]carbon|zero emission", t):
        return {"metric": "net_zero", "value": 0, "period": period}
    m = re.search(rf"(\d+(?:\.\d+)?)\s*%[^.]*?{SOLAR_WORDS}|{SOLAR_WORDS}[^.]*?(\d+(?:\.\d+)?)\s*%", t)
    if m:
        v = float(m.group(1) or m.group(3))
        return {"metric": "solar_share", "value": v, "period": period}
    m = re.search(r"(?:cut|reduc\w*|lower\w*|decreas\w*)[^.]*?(\d+(?:\.\d+)?)\s*%", t)
    if m:
        return {"metric": "reduction", "value": float(m.group(1)), "period": period}
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(t|tonnes?|tons?)\b", t)
    if m and re.search(r"emit|emission|co2|carbon|footprint", t):
        return {"metric": "co2_t", "value": float(m.group(1).replace(",", "")), "period": period}
    m = re.search(r"diesel[^.]*?(\d+(?:\.\d+)?)\s*%|(\d+(?:\.\d+)?)\s*%[^.]*?diesel", t)
    if m:
        return {"metric": "diesel_share", "value": float(m.group(1) or m.group(2)), "period": period}
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(kwh|mwh)[^.]*?(solar|generat)", t)
    if m:
        v = float(m.group(1).replace(",", "")) * (1000 if m.group(2) == "mwh" else 1)
        return {"metric": "solar_kwh", "value": v, "period": period}
    return {"metric": "unknown", "value": None, "period": period}


def parse_llm(text):
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        return None
    try:
        import requests
        prompt = ("Extract the sustainability claim as JSON with keys metric (one of solar_share, co2_t, "
                  "diesel_share, solar_kwh, reduction, net_zero, unknown), value (number or null), period "
                  "(month number 1-12 or null). Percent values as numbers 0-100. Only JSON.\nClaim: " + text)
        r = requests.post("https://api.groq.com/openai/v1/chat/completions", timeout=8,
                          headers={"Authorization": f"Bearer {key}"},
                          json={"model": os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"),
                                "messages": [{"role": "user", "content": prompt}], "temperature": 0,
                                "response_format": {"type": "json_object"}})
        return json.loads(r.json()["choices"][0]["message"]["content"])
    except Exception:
        return None


def judge(text, L, sold_mwh=0.0):
    parsed = parse_llm(text)
    parser = "groq-llm" if parsed else "rules"
    if not parsed or parsed.get("metric") not in {"solar_share", "co2_t", "diesel_share", "solar_kwh", "reduction", "net_zero"}:
        parsed, parser = parse_rules(text), "rules"
    d = L.df
    period = parsed.get("period")
    if period:
        d = d[d.index.month == int(period)]
    load = d["load"].sum() or 1
    used = d["solar_used"].sum()
    claimable = max(0.0, used - (sold_mwh * 1000 if not period else 0))
    facts = {
        "hourly_solar_pct": used / load * 100, "claimable_solar_pct": claimable / load * 100,
        "bill_view_solar_pct": d["solar"].sum() / load * 100, "co2_t": d["co2"].sum() / 1000,
        "diesel_pct": d["diesel_kwh"].sum() / load * 100, "solar_made_kwh": d["solar"].sum(),
    }
    scope = (["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][int(period) - 1]
             if period else "the full year")
    m, v = parsed.get("metric"), parsed.get("value")
    verdict, why, better = "Cannot check", "This ledger has no data that can test this sentence.", None

    def close(a, b, tol):
        return abs(a - b) <= tol

    if m == "solar_share" and v is not None:
        real, cl, bv = facts["hourly_solar_pct"], facts["claimable_solar_pct"], facts["bill_view_solar_pct"]
        sold_note = f", minus {sold_mwh:,.0f} MWh sold as certificates" if (sold_mwh and not period) else ""
        if v <= cl + 1:
            verdict, why = "Supported", f"Ledger shows {cl:.1f}% solar the campus can claim for {scope} ({real:.1f}% used hourly{sold_note})."
        elif v <= real + 1 or close(v, bv, 1.5) or v <= real * 1.3:
            reason = ("it counts exported solar (bill view is %.1f%%)" % bv) if close(v, bv, 1.5) and bv > real + 0.5 else \
                     ("it ignores %.0f MWh of solar attributes already sold as certificates" % sold_mwh if v <= real + 1 and sold_mwh else
                      "it overstates the hourly-matched share")
            verdict, why = "Partly true", f"Ledger shows {cl:.1f}% claimable for {scope} ({real:.1f}% used hourly{sold_note}); the claim of {v:.0f}% is higher because {reason}."
        else:
            verdict, why = "Not supported", f"Ledger shows {cl:.1f}% solar the campus can claim for {scope} ({real:.1f}% used hourly{sold_note}), far below {v:.0f}%."
        better = f"In {scope}, {cl:.0f}% of our electricity came from on-site solar we used ourselves (hourly-matched, consistent with this ledger)."
    elif m == "co2_t" and v is not None:
        real = facts["co2_t"]
        rel = abs(v - real) / real
        verdict = "Supported" if rel <= 0.03 else ("Partly true" if rel <= 0.15 else "Not supported")
        why = f"Ledger total for {scope} is {real:,.0f} t CO2 ({(v - real) / real * 100:+.0f}% difference)."
        better = f"Our {scope} emissions were {real:,.0f} t CO2 (hourly grid factors, consistent with this ledger)."
    elif m == "diesel_share" and v is not None:
        real = facts["diesel_pct"]
        verdict = "Supported" if v + 0.5 >= real else ("Partly true" if v * 1.5 >= real else "Not supported")
        why = f"Diesel supplied {real:.1f}% of energy in {scope}."
    elif m == "solar_kwh" and v is not None:
        real = facts["solar_made_kwh"]
        rel = (v - real) / real
        verdict = "Supported" if rel <= 0.02 else ("Partly true" if rel <= 0.15 else "Not supported")
        why = f"Ledger shows {real:,.0f} kWh generated in {scope} ({rel * 100:+.0f}% vs claim)."
    elif m == "net_zero":
        verdict = "Not supported"
        why = f"The ledger records {facts['co2_t']:,.0f} t CO2 for {scope}. No offsets or retired certificates are recorded that could balance it."
        better = f"We emitted {facts['co2_t']:,.0f} t CO2 in {scope} and are working to reduce it."
    elif m == "reduction":
        verdict = "Cannot check"
        why = "A reduction needs a baseline year. This ledger holds one financial year; add last year's data to test it."
    return {"text": text, "parsed": parsed, "parser": parser, "verdict": verdict, "why": why, "better": better,
            "facts": facts, "scope": scope,
            "wording": "Verdicts mean 'consistent with this ledger', not certified or assured."}
