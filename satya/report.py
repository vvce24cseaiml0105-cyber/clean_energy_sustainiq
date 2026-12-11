"""Printable annual report with the year seal and a QR code that re-verifies the ledger."""
import html


def qr_svg(text):
    try:
        import qrcode
        import qrcode.image.svg
        img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
        return img.to_string(encoding="unicode")
    except Exception:
        return f"<div style='font:12px monospace;word-break:break-all;width:180px'>{html.escape(text)}</div>"


CSS = """
body{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;color:#191919;max-width:960px;margin:24px auto;padding:0 24px}
h1{font-size:26px;margin:0}.sub{color:#666}.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:20px 0}
.tile{border:1px solid #e7e7e7;border-radius:12px;padding:14px}.big{font-size:28px;font-weight:700}.lbl{color:#666;font-size:13px}
table{border-collapse:collapse;width:100%;font-size:13px;font-variant-numeric:tabular-nums}td,th{border-bottom:1px solid #e7e7e7;padding:6px;text-align:right}
th:first-child,td:first-child{text-align:left}.seal{display:flex;gap:24px;align-items:center;border:2px solid #191919;border-radius:14px;padding:16px;margin-top:20px}
.mono{font-family:ui-monospace,Consolas,monospace;font-size:12px;word-break:break-all}.ok{color:#006c10;font-weight:700}.bad{color:#dc3c3d;font-weight:700}
.note{color:#666;font-size:12px;margin-top:18px}@media print{button{display:none}}
"""


def render_report(r, verify_url):
    t, sh, q = r["totals"], r["shares"], r["quality"]
    rows = "".join(
        f"<tr><td>{m}</td><td>{g:,.1f}</td><td>{d:,.2f}</td><td>{s:,.0f}</td></tr>"
        for m, g, d, s in zip(r["monthly"]["month"], r["monthly"]["grid_co2"], r["monthly"]["diesel_co2"], r["monthly"]["solar_used"]))
    checks = "".join(f"<tr><td>{html.escape(c['title'])}</td><td style='text-align:left'>{c['status'].upper()}</td>"
                     f"<td style='text-align:left'>{html.escape(c['value'])}</td></tr>" for c in r["checks"])
    status = "<span class='ok'>✔ Ledger verified intact</span>" if r["verified"] else "<span class='bad'>✖ Verification FAILED</span>"
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>SatyaLedger report · {html.escape(r['site'])}</title>
<style>{CSS}</style></head><body>
<button onclick="print()" style="float:right">Print / PDF</button>
<h1>Campus Carbon Ledger · {html.escape(r['site'])}</h1><div class="sub">{r['fy']} · report #{r['id']} · SatyaLedger · {status}</div>
<div class="grid">
<div class="tile"><div class="big">{t['co2_t']:,.0f} t</div><div class="lbl">CO₂ (hourly factors)</div></div>
<div class="tile"><div class="big">{sh['hourly_solar']*100:.1f}%</div><div class="lbl">solar actually used (hourly)</div></div>
<div class="tile"><div class="big">{t['solar_unused_kwh']/1000:,.0f} MWh</div><div class="lbl">solar exported, not claimed</div></div>
<div class="tile"><div class="big">{t['hidden_co2_t']:+,.1f} t</div><div class="lbl">CO₂ hidden by yearly averaging</div></div>
</div>
<p>Energy {t['load_kwh']/1000:,.0f} MWh · grid {t['grid_kwh']/1000:,.0f} MWh · diesel {t['diesel_l']:,.0f} L ·
estimated hours {q['estimated_hours']} (materiality {q['materiality']*100:.2f}%) · missing hours {q['missing_hours']}</p>
<h3>Monthly</h3><table><tr><th>Month</th><th>Grid CO₂ t</th><th>Diesel CO₂ t</th><th>Solar used kWh</th></tr>{rows}</table>
<h3>Double-counting checks</h3><table>{checks}</table>
<div class="seal">{qr_svg(verify_url)}<div><b>Year seal (SHA-256 Merkle root)</b>
<div class="mono">{r['year_seal']}</div><p>Scan to re-verify this ledger. If any reading changed after sealing, the page names it.</p>
<div class="mono">{html.escape(verify_url)}</div></div></div>
<p class="note">Figures are consistent with this ledger. They are not a certification or third-party assurance.
Method: {html.escape(r['methodology']['grid_co2'])}. Diesel: {html.escape(r['methodology']['diesel_co2'])}.</p>
</body></html>"""


def render_seal_check(r):
    ok = r["match"]
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Seal check</title><style>{CSS}</style></head><body>
<h1>{'✔' if ok else '✖'} {'Seal matches. Ledger intact.' if ok else 'Seal does NOT match'}</h1>
<p class="sub">{html.escape(r['site'])} · {r['fy']}</p>
<p>Seal on report:</p><div class="mono">{html.escape(r['seal_on_report'] or '-')}</div>
<p>Seal recomputed now:</p><div class="mono">{r['current_seal']}</div>
<p>{'' if r['ledger_intact'] else f"<span class='bad'>{r['changed']} reading(s) changed after sealing.</span>"}</p>
</body></html>"""
