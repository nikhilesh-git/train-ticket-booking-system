"""FastAPI server: catalog, live queue session, race replay, live experiments."""
import json, pathlib, threading, time
from datetime import date as _date
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .catalog import Catalog, CROWD_MAX, demand
from .engine import (MODES, MODE_LABEL, Arrival, Sim, draw_payment, make_trace, run_mode)
from .experiments import BASE, SWEEPABLE, compare, sweep
from .layout import CLASSES, capacity, seat_label
from .race import thread_race
import random

ROOT = pathlib.Path(__file__).resolve().parent
RESULTS = ROOT.parent / "results" / "results.json"
app = FastAPI(title="TrainQ: virtual queue booking")
cat = Catalog()
lock = threading.RLock()


def r3(d):
    return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in d.items()}


# ------------------------------------------------------------------------------------------------
# catalog
# ------------------------------------------------------------------------------------------------
@app.get("/api/stations")
def stations(q: str = Query("", max_length=40)):
    return cat.stations(q)


@app.get("/api/search")
def search(frm: str, to: str, date: Optional[str] = None):
    wd = None
    if date:
        try:
            wd = (_date.fromisoformat(date).weekday() + 1) % 7     # dataset order: SUN=0 ... SAT=6
        except ValueError:
            raise HTTPException(422, "date must be YYYY-MM-DD")
    return {"trains": cat.search(frm, to, wd)}


@app.get("/api/train/{number}")
def train(number: str, frm: Optional[str] = None, to: Optional[str] = None):
    t = cat.train(number)
    if not t:
        raise HTTPException(404, "unknown train")
    return {**t, "card": cat.card_for(number, frm, to)}


@app.get("/api/featured")
def featured():
    """Real trains from the dataset with their modelled demand, for one-click demos."""
    out = []
    for tt in ("SF", "EXP", "PASS"):
        out += cat.varied(3, tt)
    return {"trains": out, "model": {"base": {"SF": 3.2, "EXP": 2.4, "PASS": 1.1}, "crowd_max": CROWD_MAX}}


# ------------------------------------------------------------------------------------------------
# live queue session (one shared demo session, advanced by the wall clock)
# ------------------------------------------------------------------------------------------------
class Live:
    sim: Optional[Sim] = None
    speed = 20.0
    wall0 = 0.0
    virt0 = 0.0
    paused = False
    meta: dict = {}
    me_name: Optional[str] = None


L = Live()


class StartReq(BaseModel):
    train: str
    cls: str = "SL"
    frm: Optional[str] = None
    to: Optional[str] = None
    gateways: int = Field(5, ge=1, le=50)
    mean_pay: float = Field(2.0, gt=0, le=60)
    fail_rate: float = Field(0.10, ge=0, le=1)
    crowd: Optional[int] = Field(None, ge=1, le=CROWD_MAX)
    my_rank: Optional[int] = Field(None, ge=1)
    pref: Optional[str] = None
    me_fails: bool = False
    speed: float = Field(20.0, gt=0, le=200)
    mode: str = "queue"
    seed: int = 7
    window: float = Field(6.0, gt=0, le=120)


def _now(L):
    if L.sim is None:
        return 0.0
    if L.paused:
        return L.sim.clock
    return L.virt0 + (time.monotonic() - L.wall0) * L.speed


@app.post("/api/live/start")
def live_start(r: StartReq):
    c = cat.card_for(r.train, r.frm, r.to)
    if not c:
        raise HTTPException(404, "unknown train")
    cl = next((x for x in c["classes"] if x["cls"] == r.cls), None)
    if not cl:
        raise HTTPException(422, "class not available on this train")
    if r.mode not in MODES:
        raise HTTPException(422, "bad mode")
    if r.pref not in (None, "LB", "MB", "UB", "SL", "SU"):
        raise HTTPException(422, "bad berth preference")
    crowd = r.crowd or cl["users"]
    rank = min(r.my_rank or max(1, int(crowd * 0.35)), crowd + 1)
    inv_key = f'{c["number"]}-{r.cls}'
    inv = {inv_key: {"seats": cl["seats"], "cls": r.cls}}
    bots = make_trace(crowd, inv_key, "burst", r.window, None, r.seed, r.mean_pay, r.fail_rate, prefs=True, prefix="u")
    # the viewer arrives as the `rank`-th user of the crowd
    t_me = bots[min(rank - 1, len(bots) - 1)].t + 1e-6
    rng = random.Random(r.seed + 99)
    pt, res = draw_payment(rng, r.mean_pay, 0.0, 0.0)
    if r.me_fails:
        res = "FAILED"
    me = Arrival("YOU", t_me, inv_key, pt, res, r.pref)
    with lock:
        sim = Sim(r.mode, bots + [me], inv, n_gateways=r.gateways, seed=r.seed, sample_dt=None)
        L.sim, L.speed, L.paused = sim, r.speed, False
        L.wall0, L.virt0 = time.monotonic(), 0.0
        L.me_name = "YOU"
        L.meta = {"train": c["number"], "name": c["name"], "type": c["type_name"], "cls": r.cls,
                  "cls_label": CLASSES[r.cls]["label"], "inv": inv_key, "seats": cl["seats"], "crowd": crowd,
                  "rank": rank, "gateways": r.gateways, "mode": r.mode, "mode_label": MODE_LABEL[r.mode],
                  "from": c["from"], "to": c["to"], "dep": c["dep"], "arr": c["arr"], "km": c["km"],
                  "berths": CLASSES[r.cls]["berths"], "per_bay": CLASSES[r.cls]["per_bay"],
                  "pattern": CLASSES[r.cls]["pattern"], "mean_pay": r.mean_pay, "pref": r.pref}
        sim.run(0.0)
    return {"ok": True, "meta": L.meta}


@app.get("/api/live/state")
def live_state():
    with lock:
        if L.sim is None:
            return {"active": False}
        L.sim.run(_now(L))
        st = L.sim.live_state(L.meta["inv"], L.me_name)
        me = st.get("me")
        if me and me.get("seat"):
            me["seat_info"] = seat_label(L.meta["cls"], me["seat"])
        st.update({"active": True, "speed": L.speed, "paused": L.paused, "meta": L.meta,
                   "finished": L.sim.pending() == 0})
        return st


class SpeedReq(BaseModel):
    speed: Optional[float] = Field(None, gt=0, le=200)
    paused: Optional[bool] = None


@app.post("/api/live/control")
def live_control(r: SpeedReq):
    with lock:
        if L.sim is None:
            raise HTTPException(409, "no live session")
        now = _now(L)
        L.sim.run(now)
        if r.speed:
            L.speed = r.speed
        if r.paused is not None:
            L.paused = r.paused
        L.virt0, L.wall0 = L.sim.clock, time.monotonic()
        return {"speed": L.speed, "paused": L.paused}


@app.post("/api/live/reset")
def live_reset():
    with lock:
        L.sim = None
    return {"ok": True}


# ------------------------------------------------------------------------------------------------
# race: same crowd through all three systems, events returned for replay
# ------------------------------------------------------------------------------------------------
class RaceReq(BaseModel):
    users: int = Field(300, ge=10, le=700)
    seats: int = Field(100, ge=5, le=300)
    gateways: int = Field(5, ge=1, le=30)
    mean_pay: float = Field(2.0, gt=0, le=20)
    fail_rate: float = Field(0.10, ge=0, le=1)
    patience: float = Field(60.0, ge=2, le=600)
    seed: int = 3


@app.post("/api/race")
def race(r: RaceReq):
    p = {**BASE, "users": r.users, "seats": r.seats, "gateways": r.gateways, "mean_pay": r.mean_pay,
         "fail_rate": r.fail_rate, "patience": r.patience}
    inv = {"T": {"seats": r.seats, "cls": None}}
    tr = make_trace(r.users, "T", "burst", p["window"], None, r.seed, r.mean_pay, r.fail_rate)
    out = {"params": r.model_dump(), "modes": {}}
    for m in MODES:
        sim = run_mode(m, tr, inv, r.gateways, seed=r.seed, record=True, patience=r.patience)
        s = sim.summary()
        out["modes"][m] = {"label": MODE_LABEL[m], "summary": r3(s), "events": sim.events,
                           "samples": sim.samples, "n_users": len(sim.users)}
    out["end"] = max(max((e[0] for e in v["events"]), default=0) for v in out["modes"].values())
    return out


@app.post("/api/race/threads")
def race_threads(users: int = Query(150, ge=10, le=400), seats: int = Query(40, ge=5, le=200)):
    return {"naive": thread_race("naive", users, seats, seed=int(time.time()) % 1000),
            "atomic": thread_race("atomic", users, seats, seed=int(time.time()) % 1000)}


# ------------------------------------------------------------------------------------------------
# experiments
# ------------------------------------------------------------------------------------------------
class SweepReq(BaseModel):
    param: str
    values: list[float] = Field(min_length=2, max_length=8)
    seeds: int = Field(4, ge=1, le=8)
    base: dict = {}


@app.post("/api/experiment")
def experiment(r: SweepReq):
    if r.param not in SWEEPABLE:
        raise HTTPException(422, "param must be one of %s" % list(SWEEPABLE))
    base = {k: v for k, v in r.base.items() if k in BASE}
    if base.get("users", 0) > 1000 or r.param == "users" and max(r.values) > 1000:
        raise HTTPException(422, "users limited to 1000 for live sweeps")
    vals = [int(v) if r.param in ("gateways", "users") else v for v in r.values]
    if r.param == "rate":
        base["kind"] = "poisson"
    with lock:
        return sweep(r.param, vals, base, r.seeds)


@app.get("/api/results")
def results():
    if not RESULTS.exists():
        raise HTTPException(404, "run `python -m sim.run_experiments` first")
    return JSONResponse(json.loads(RESULTS.read_text()))


@app.get("/api/meta")
def meta():
    return {"modes": MODES, "labels": MODE_LABEL, "base": BASE, "sweepable": SWEEPABLE, "classes": CLASSES,
            "demand_model": {"base": {"SF": 3.2, "EXP": 2.4, "PASS": 1.1}, "class_factor": {"SL": 1.0, "3A": 0.85, "2A": 0.55},
                             "distance": "clip(0.75 + km/1800, 0.75, 1.6)", "crowd_max": CROWD_MAX}}


static = ROOT / "static"
(RESULTS.parent).mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=static), name="static")
app.mount("/results", StaticFiles(directory=RESULTS.parent), name="results")


@app.get("/")
def index():
    return FileResponse(static / "index.html")
