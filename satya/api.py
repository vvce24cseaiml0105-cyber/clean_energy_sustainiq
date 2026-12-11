"""HTTP API (FastAPI). Role checks: viewer < auditor < admin."""
import json
import os

import numpy as np
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from .config import CEA_FACTORS, DEFAULT_PRICES, DIESEL_KG_CO2_PER_L, DIESEL_KWH_PER_L, hourly_factor_profile
from .report import render_report, render_seal_check
from .service import App, Forbidden

import fastapi.encoders as _enc

_enc.ENCODERS_BY_TYPE.update({np.bool_: bool, np.int64: int, np.int32: int, np.float32: float, np.ndarray: lambda a: clean(a)})

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = App(ROOT)


def clean(o):
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return None if f != f or f in (float("inf"), float("-inf")) else f
    if isinstance(o, np.ndarray):
        return clean(o.tolist())
    if isinstance(o, bytes):
        return None
    return o


class NumpyJSON(JSONResponse):
    def render(self, content):
        return json.dumps(clean(content), ensure_ascii=False, separators=(",", ":")).encode()


api = FastAPI(title="SatyaLedger", default_response_class=NumpyJSON)


@api.exception_handler(Forbidden)
async def _forbidden(_, e):
    return NumpyJSON({"error": str(e)}, status_code=403)


@api.exception_handler(ValueError)
async def _bad(_, e):
    return NumpyJSON({"error": str(e)}, status_code=400)


def user(authorization: str = Header(default=""), request: Request = None):
    tok = authorization.replace("Bearer ", "") or (request.query_params.get("token") if request else "")
    u = APP.user_from_token(tok or "")
    if not u:
        raise HTTPException(401, "Please sign in")
    return u


async def body(request: Request):
    try:
        return await request.json()
    except Exception:
        return {}


# ------------------------------------------------------------------------------------------- auth
@api.post("/api/login")
async def login(request: Request):
    b = await body(request)
    try:
        return APP.login(b.get("username", ""), b.get("password", ""))
    except Forbidden as e:
        return NumpyJSON({"error": str(e)}, status_code=401)


@api.get("/api/me")
def me(u=Depends(user)):
    return {"user": APP.public_user(u), "sites": APP.sites(u)}


@api.get("/api/constants")
def constants():
    return {"cea": CEA_FACTORS, "prices": DEFAULT_PRICES, "diesel_kg_per_l": DIESEL_KG_CO2_PER_L,
            "diesel_kwh_per_l": DIESEL_KWH_PER_L, "profile": {fy: hourly_factor_profile(fy).round(4).tolist() for fy in CEA_FACTORS},
            "groq": bool(os.environ.get("GROQ_API_KEY"))}


@api.post("/api/sites")
async def create_site(request: Request, u=Depends(user)):
    return APP.create_site(u, await body(request))


# ------------------------------------------------------------------------------------------- site
@api.get("/api/site/{sid}/overview")
def overview(sid: int, u=Depends(user)):
    return APP.overview(u, sid)


@api.get("/api/site/{sid}/coverage")
def coverage(sid: int, u=Depends(user)):
    return APP.coverage(u, sid)


@api.get("/api/site/{sid}/day/{date}")
def day(sid: int, date: str, u=Depends(user)):
    return APP.day(u, sid, date)


@api.post("/api/site/{sid}/upload")
async def upload(sid: int, request: Request, u=Depends(user)):
    APP.need(u, "admin")
    APP.site(u, sid)
    b = await body(request)
    return APP.upload(u, sid, b.get("filename", "upload.csv"), b.get("content", ""))


@api.get("/api/site/{sid}/gaps")
def gaps(sid: int, u=Depends(user)):
    return APP.gaps_view(u, sid)


@api.post("/api/site/{sid}/gaps/decide")
async def decide(sid: int, request: Request, u=Depends(user)):
    b = await body(request)
    return APP.decide(u, sid, b.get("ids", []), b.get("decision"), b.get("note", ""))


@api.post("/api/site/{sid}/gaps/rerun")
def rerun(sid: int, u=Depends(user)):
    APP.site(u, sid)
    return APP.rerun_gaps(u, sid)


@api.post("/api/site/{sid}/weather/nasa")
def nasa(sid: int, u=Depends(user)):
    return APP.fetch_nasa(u, sid)


@api.get("/api/site/{sid}/checks")
def checks(sid: int, u=Depends(user)):
    return {"checks": APP.checks(u, sid)}


@api.get("/api/site/{sid}/verify")
def verify(sid: int, u=Depends(user)):
    return APP.verify(u, sid)


@api.post("/api/site/{sid}/tamper")
async def tamper(sid: int, request: Request, u=Depends(user)):
    b = await body(request)
    return APP.tamper(u, sid, b.get("mode", "naive"), b.get("ts"))


@api.post("/api/site/{sid}/restore")
def restore(sid: int, u=Depends(user)):
    return APP.restore(u, sid)


@api.get("/api/site/{sid}/audit")
def audit(sid: int, u=Depends(user)):
    return APP.audit_log(u, sid)


@api.get("/api/site/{sid}/trace")
def trace(sid: int, kind: str, key: str, u=Depends(user)):
    return APP.trace(u, sid, kind, key)


@api.post("/api/site/{sid}/claim")
async def claim(sid: int, request: Request, u=Depends(user)):
    return APP.claim(u, sid, (await body(request)).get("text", ""))


@api.post("/api/site/{sid}/plan")
async def plan(sid: int, request: Request, u=Depends(user)):
    b = await body(request)
    return APP.plan(u, sid, b.get("levers", {}), b.get("prices"))


@api.post("/api/site/{sid}/roadmap")
async def roadmap(sid: int, request: Request, u=Depends(user)):
    b = await body(request)
    return APP.roadmap(u, sid, b.get("levers", {}), b.get("prices"), int(b.get("campuses", 100)))


@api.get("/api/site/{sid}/efficiency")
def efficiency(sid: int, u=Depends(user)):
    return APP.efficiency(u, sid)


@api.post("/api/site/{sid}/limits/simulate")
async def limits_sim(sid: int, request: Request, u=Depends(user)):
    return APP.limits_sim(u, sid, await body(request))


@api.get("/api/site/{sid}/limits")
def limits_get(sid: int, u=Depends(user)):
    return {"limits": APP.limits_get(u, sid)}


@api.post("/api/site/{sid}/limits")
async def limits_set(sid: int, request: Request, u=Depends(user)):
    return APP.limits_set(u, sid, await body(request))


@api.get("/api/site/{sid}/export.csv")
def export(sid: int, u=Depends(user)):
    return PlainTextResponse(APP.export_csv(u, sid), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="satyaledger_site{sid}_hourly.csv"'})


@api.post("/api/reset")
def reset(u=Depends(user)):
    return APP.reset(u)


# ----------------------------------------------------------------------------------------- report
@api.get("/report/{sid}", response_class=HTMLResponse)
def report(sid: int, request: Request, u=Depends(user)):
    r = clean(APP.report(u, sid))
    base = str(request.base_url).rstrip("/")
    return HTMLResponse(render_report(r, f"{base}/seal/{sid}?s={r['year_seal']}"))


@api.get("/seal/{sid}", response_class=HTMLResponse)
def seal_check(sid: int, s: str = ""):
    return HTMLResponse(render_seal_check(clean(APP.public_seal_check(sid, s))))


WEB = os.path.join(ROOT, "web")


@api.get("/", response_class=HTMLResponse)
def index():
    with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
        return HTMLResponse(f.read(), headers={"Cache-Control": "no-store"})


api.mount("/static", StaticFiles(directory=WEB), name="static")

# 3D campus digital twin (ECOLITH Command Centre), served from the same server at /3d/
TWIN = os.path.join(ROOT, "command-centre")


@api.get("/3d", include_in_schema=False)
def twin_redirect():
    return RedirectResponse("/3d/")


if os.path.isdir(TWIN):
    api.mount("/3d", StaticFiles(directory=TWIN, html=True), name="twin")
