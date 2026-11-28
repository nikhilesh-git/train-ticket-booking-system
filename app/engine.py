"""Discrete-event booking engine for Sub-theme 1 (virtual queue + fixed payment gateways).

One engine, three ways of running the SAME arrival trace:

  queue        users wait in ONE FIFO queue; a freed gateway pulls the head; the seat is held
               (atomically) only when the user reaches the gateway; confirmed only after payment.
  direct_hold  no queue: users hit the gateways directly and are rejected if all are busy; they
               retry for `patience` seconds; the seat is held atomically at arrival and kept while
               retrying (safe, but seats stay locked by people who never get to pay).
  naive        no queue, no seat lock: the user is shown a seat map, reads the seat as free,
               pays, and the booking is written afterwards (check-then-write race => double booking).

Time is simulated seconds. The clock is advanced by `run(until)`, so the same code runs instantly
(experiments) or in step with a wall clock (live demo). SQLite is the seat store.
"""
import heapq
import random
import sqlite3
from collections import deque
from dataclasses import dataclass
from typing import Optional

from .layout import berth_type, seat_label

MODES = ("queue", "direct_hold", "naive")
MODE_LABEL = {"queue": "Virtual queue", "direct_hold": "No queue, seat locked", "naive": "No queue, no lock"}
DONE = {"CONFIRMED", "FAILED", "SOLD_OUT"}

# event codes (for replay in the browser)
E_JOIN, E_HOLD, E_PICK, E_START, E_REJECT, E_CONFIRM, E_RELEASE, E_FAIL, E_SOLD = range(9)
FAIL_REASON = {"FAILED": 0, "TIMEOUT": 1, "BUSY": 2}

SCHEMA = """
CREATE TABLE seats(inv TEXT, seat_no INTEGER, btype TEXT, status TEXT DEFAULT 'AVAILABLE', user_id TEXT,
                   PRIMARY KEY(inv, seat_no));
CREATE INDEX idx_free ON seats(inv, status, seat_no);
CREATE INDEX idx_type ON seats(inv, status, btype, seat_no);
"""
BOOKINGS_GUARDED = "CREATE TABLE bookings(inv TEXT, seat_no INTEGER, user_id TEXT, UNIQUE(inv, seat_no));"
BOOKINGS_OPEN = "CREATE TABLE bookings(inv TEXT, seat_no INTEGER, user_id TEXT);"   # no constraint

# The three guarded statements. Kept as constants so the real-thread race test uses the same SQL.
SQL_PICK = "SELECT seat_no FROM seats WHERE inv=? AND status='AVAILABLE' ORDER BY seat_no LIMIT 1"
SQL_PICK_TYPE = ("SELECT seat_no FROM seats WHERE inv=? AND status='AVAILABLE' AND btype=? "
                 "ORDER BY seat_no LIMIT 1")
SQL_HOLD = "UPDATE seats SET status='HELD', user_id=? WHERE inv=? AND seat_no=? AND status='AVAILABLE'"
SQL_CONFIRM = "UPDATE seats SET status='BOOKED' WHERE inv=? AND seat_no=? AND status='HELD' AND user_id=?"
SQL_RELEASE = "UPDATE seats SET status='AVAILABLE', user_id=NULL WHERE inv=? AND seat_no=? AND status='HELD' AND user_id=?"
SQL_INSERT = "INSERT INTO bookings VALUES(?,?,?)"


class SeatStore:
    """Seat states: AVAILABLE -> HELD -> BOOKED (HELD -> AVAILABLE on failure / timeout)."""

    def __init__(self, inventories: dict, guarded: bool = True):
        self.inv = inventories          # {key: {"seats": n, "cls": "SL"|None}}
        self.db = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
        self.db.executescript(SCHEMA + (BOOKINGS_GUARDED if guarded else BOOKINGS_OPEN))
        for key, v in inventories.items():
            rows = [(key, s, berth_type(v["cls"], s) if v.get("cls") else "") for s in range(1, v["seats"] + 1)]
            self.db.executemany("INSERT INTO seats(inv, seat_no, btype) VALUES(?,?,?)", rows)

    def _tx(self, fn):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            r = fn()
            self.db.execute("COMMIT")
            return r
        except Exception:
            self.db.execute("ROLLBACK")
            raise

    # ---- guarded operations (queue, direct_hold) ----
    def hold(self, inv, uid, pref=None):
        def f():
            row = self.db.execute(SQL_PICK_TYPE, (inv, pref)).fetchone() if pref else None
            honored = row is not None
            row = row or self.db.execute(SQL_PICK, (inv,)).fetchone()
            if not row:
                return None, False
            ok = self.db.execute(SQL_HOLD, (uid, inv, row[0])).rowcount == 1
            return (row[0], honored) if ok else (None, False)
        return self._tx(f)

    def confirm(self, inv, seat, uid):
        def f():
            if self.db.execute(SQL_CONFIRM, (inv, seat, uid)).rowcount != 1:
                return False
            self.db.execute(SQL_INSERT, (inv, seat, uid))
            return True
        return self._tx(f)

    def release(self, inv, seat, uid):
        return self._tx(lambda: self.db.execute(SQL_RELEASE, (inv, seat, uid)).rowcount == 1)

    # ---- unguarded operations (naive): read now, write later, no condition ----
    def available(self, inv, pref=None):
        if pref:
            rows = self.db.execute("SELECT seat_no FROM seats WHERE inv=? AND status='AVAILABLE' AND btype=?",
                                   (inv, pref)).fetchall()
            if rows:
                return [r[0] for r in rows], True
        return [r[0] for r in self.db.execute("SELECT seat_no FROM seats WHERE inv=? AND status='AVAILABLE'",
                                              (inv,))], False

    def write_booking(self, inv, seat, uid):
        """Unconditional write after payment. Returns how many bookings now exist for the seat."""
        self.db.execute("UPDATE seats SET status='BOOKED', user_id=? WHERE inv=? AND seat_no=?", (uid, inv, seat))
        self.db.execute(SQL_INSERT, (inv, seat, uid))
        return self.db.execute("SELECT COUNT(*) FROM bookings WHERE inv=? AND seat_no=?", (inv, seat)).fetchone()[0]

    # ---- reads ----
    def counts(self, inv=None):
        q, a = "SELECT status, COUNT(*) FROM seats", ()
        if inv is not None:
            q, a = q + " WHERE inv=?", (inv,)
        d = {"AVAILABLE": 0, "HELD": 0, "BOOKED": 0}
        d.update(dict(self.db.execute(q + " GROUP BY status", a).fetchall()))
        return d

    def seat_map(self, inv):
        return "".join(r[0][0] for r in self.db.execute(
            "SELECT status FROM seats WHERE inv=? ORDER BY seat_no", (inv,)))

    def audit(self, confirmed):
        """Independent consistency check: user records vs database. confirmed = [(inv, seat, uid)]."""
        total = sum(v["seats"] for v in self.inv.values())
        c = self.counts()
        db_rows = self.db.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
        distinct = len({(i, s) for i, s, _ in confirmed})
        extra = len(confirmed) - distinct
        multi = len(confirmed) - len({u for _, _, u in confirmed})
        owners = {}
        for i, s, u in confirmed:
            owners.setdefault((i, s), []).append(u)
        dseats = sum(1 for v in owners.values() if len(v) > 1)
        conservation = int(sum(c.values()) != total)
        conflicts = extra + multi + conservation
        return {"ok": conflicts == 0, "conflicts": conflicts, "extra_bookings": extra,
                "double_booked_seats": dseats, "users_with_multiple_seats": multi,
                "db_rows": db_rows, "booked": c["BOOKED"], "held": c["HELD"],
                "available": c["AVAILABLE"], "total": total, "db_matches_users": db_rows == len(confirmed)
                and c["BOOKED"] == distinct}


# ---------------------------------------------------------------------------------------------
@dataclass
class Arrival:
    name: str
    t: float
    inv: str
    pay_time: float
    pay_result: str            # SUCCESS | FAILED | TIMEOUT  (drawn once, shared by all modes)
    pref: Optional[str] = None


PREFS = [("LB", .26), ("MB", .08), ("UB", .18), ("SL", .22), ("SU", .14), (None, .12)]


def draw_payment(rng, mean_pay=2.0, fail_rate=0.10, timeout_rate=0.03, timeout_len=8.0):
    r = rng.random()
    if r < timeout_rate:
        return timeout_len, "TIMEOUT"
    return rng.uniform(0.5, 1.5) * mean_pay, ("FAILED" if r < timeout_rate + fail_rate else "SUCCESS")


def make_trace(n, inv="T", kind="burst", window=2.0, rate=None, seed=0, mean_pay=2.0, fail_rate=0.10,
               timeout_rate=0.03, timeout_len=8.0, prefs=False, prefix="u", times=None):
    """kind: burst | poisson | replay (pass `times` = arrival seconds from a real booking log)."""
    rng = random.Random(seed)
    if times is not None:
        ts = sorted(times)
        n = len(ts)
    elif kind == "poisson":
        t, ts = 0.0, []
        for _ in range(n):
            t += rng.expovariate(rate or 3.0)
            ts.append(t)
    else:                                  # burst: everyone arrives within `window` seconds
        ts = sorted(rng.uniform(0, window) for _ in range(n))
    names, w = [p for p, _ in PREFS], [x for _, x in PREFS]
    out = []
    for i, t in enumerate(ts):
        pt, res = draw_payment(rng, mean_pay, fail_rate, timeout_rate, timeout_len)
        out.append(Arrival(f"{prefix}{i + 1}", t, inv, pt, res, rng.choices(names, w)[0] if prefs else None))
    return out


class U:
    __slots__ = ("idx", "name", "inv", "pref", "t_join", "pay_time", "pay_result", "state", "seat", "gateway",
                 "t_start", "t_end", "t_pay0", "t_pay1", "reason", "attempts", "honored", "dup")

    def __init__(self, idx, a: Arrival, t):
        self.idx, self.name, self.inv, self.pref = idx, a.name, a.inv, a.pref
        self.t_join, self.pay_time, self.pay_result = t, a.pay_time, a.pay_result
        self.state, self.seat, self.gateway = "NEW", None, None
        self.t_start = self.t_end = self.t_pay0 = self.t_pay1 = None
        self.reason, self.attempts, self.honored, self.dup = "", 0, False, False


class Sim:
    ARRIVE, PAY_DONE, RETRY, SAMPLE = range(4)

    def __init__(self, mode, trace, inventories, n_gateways=5, patience=60.0, retry=(0.2, 1.0), seed=0,
                 record=False, sample_dt=0.5):
        if mode not in MODES:
            raise ValueError("mode must be one of %s" % (MODES,))
        if n_gateways < 1:
            raise ValueError("n_gateways must be at least 1")
        self.mode, self.n, self.patience, self.retry = mode, n_gateways, patience, retry
        self.store = SeatStore(inventories, guarded=(mode != "naive"))
        self.rng = random.Random(seed)       # mode-specific randomness only (retry backoff, naive pick)
        self.clock, self._seq, self._live = 0.0, 0, 0
        self.heap, self.users, self.queue = [], [], deque()
        self.gw = [{"id": i, "user": None, "since": 0.0, "busy": 0.0, "useful": 0.0} for i in range(n_gateways)]
        self.n_contend, self.max_busy = 0, 0
        self.done_log = []
        self.events = [] if record else None
        self.samples, self.sample_dt = [], sample_dt
        self.pay_done_times = []
        for a in trace:
            self._push(a.t, self.ARRIVE, a)
        if sample_dt:
            self._push(0.0, self.SAMPLE, None, live=False)

    # ---- plumbing -------------------------------------------------------------------------
    def _push(self, t, kind, data, live=True):
        self._seq += 1
        heapq.heappush(self.heap, (t, self._seq, kind, data))
        if live:
            self._live += 1

    def _log(self, code, u, a=-1, b=-1):
        if self.events is not None:
            self.events.append([round(self.clock, 3), code, u.idx, a, b])

    def add_user(self, a: Arrival):
        self._push(max(a.t, self.clock), self.ARRIVE, a)

    def run(self, until=None):
        while self.heap:
            t = self.heap[0][0]
            if until is not None and t > until:
                break
            t, _, kind, data = heapq.heappop(self.heap)
            self.clock = t
            if kind == self.SAMPLE:
                self._sample()
                if self._live > 0:
                    self._push(t + self.sample_dt, self.SAMPLE, None, live=False)
                continue
            self._live -= 1
            if kind == self.ARRIVE:
                self._arrive(data)
            elif kind == self.PAY_DONE:
                self._pay_done(*data)
            else:
                self._retry(data)
        if until is not None:
            self.clock = max(self.clock, until)
        return self

    def _sample(self):
        wait = len(self.queue) if self.mode == "queue" else self.n_contend
        c = self.store.counts()
        self.samples.append([round(self.clock, 2), wait, sum(1 for g in self.gw if g["user"]), c["BOOKED"],
                             sum(1 for u in self.users if u.dup)])

    # ---- handlers -------------------------------------------------------------------------
    def _sold_out(self, inv):
        c = self.store.counts(inv)
        return (c["AVAILABLE"] + (c["HELD"] if self.mode != "naive" else 0)) == 0

    def _finish(self, u, state, reason=""):
        u.state, u.reason, u.t_end = state, reason, self.clock
        self.done_log.append((u.idx, state[0]))     # C / F / S, for the live animation

    def _arrive(self, a: Arrival):
        u = U(len(self.users), a, self.clock)
        self.users.append(u)
        self._log(E_JOIN, u)
        if self._sold_out(u.inv):
            self._finish(u, "SOLD_OUT", "sold out")
            self._log(E_SOLD, u)
            return
        if self.mode == "queue":
            u.state = "QUEUED"
            self.queue.append(u)
            self._dispatch()
            return
        if self.mode == "direct_hold":
            u.seat, u.honored = self.store.hold(u.inv, u.name, u.pref)
            if u.seat is None:
                self._finish(u, "SOLD_OUT", "sold out")
                self._log(E_SOLD, u)
                return
            self._log(E_HOLD, u, u.seat)
        u.state = "CONTENDING"
        self.n_contend += 1
        self._try_gateway(u)

    def _free_gateway(self):
        return next((g for g in self.gw if g["user"] is None), None)

    def _dispatch(self):
        """Queue mode: every freed gateway immediately pulls the head of the queue.

        If no seat is free but some are still HELD by users at a gateway, the head keeps its place:
        a failed or timed-out payment may release one, and that gateway's _pay_done dispatches again.
        Sold out is declared only when no seat is AVAILABLE or HELD.
        """
        while self.queue:
            g = self._free_gateway()
            if g is None:
                return
            u = self.queue[0]
            seat, honored = self.store.hold(u.inv, u.name, u.pref)        # hold ONLY on gateway entry
            if seat is None:
                if self.store.counts(u.inv)["HELD"] > 0:
                    return                                               # wait for a release (FIFO kept)
                self.queue.popleft()
                self._finish(u, "SOLD_OUT", "sold out while waiting")
                self._log(E_SOLD, u)
                continue
            self.queue.popleft()
            u.seat, u.honored, u.t_start = seat, honored, self.clock      # reached a gateway WITH a seat
            self._log(E_HOLD, u, u.seat)
            self._start_payment(g, u)

    def _try_gateway(self, u):
        g = self._free_gateway()
        if g is not None:
            if self.mode == "naive":
                seats, u.honored = self.store.available(u.inv, u.pref)    # read now ...
                if not seats:
                    self.n_contend -= 1
                    self._finish(u, "SOLD_OUT", "sold out")
                    self._log(E_SOLD, u)
                    return
                u.seat = self.rng.choice(seats)
                self._log(E_PICK, u, u.seat)
            self.n_contend -= 1
            u.t_start = self.clock
            self._start_payment(g, u)
            return
        u.attempts += 1
        self._log(E_REJECT, u)
        self._push(self.clock + self.rng.uniform(*self.retry), self.RETRY, u)

    def _retry(self, u):
        if self.clock >= u.t_join + self.patience:
            self.n_contend -= 1
            if self.mode == "direct_hold":
                self.store.release(u.inv, u.seat, u.name)
                self._log(E_RELEASE, u, u.seat)
            self._finish(u, "FAILED", "gave up: gateways busy")
            self._log(E_FAIL, u, FAIL_REASON["BUSY"])
            return
        self._try_gateway(u)

    def _start_payment(self, g, u):
        g["user"], g["since"] = u, self.clock
        self.max_busy = max(self.max_busy, sum(1 for x in self.gw if x["user"]))
        u.state, u.gateway, u.t_pay0 = "PAYING", g["id"], self.clock
        self._log(E_START, u, g["id"])
        self._push(self.clock + u.pay_time, self.PAY_DONE, (g, u))

    def _pay_done(self, g, u):
        dt = self.clock - g["since"]
        g["busy"] += dt
        g["user"] = None
        u.t_pay1 = self.clock
        self.pay_done_times.append(dt)
        ok = u.pay_result == "SUCCESS"
        if self.mode == "naive":
            if ok:
                n = self.store.write_booking(u.inv, u.seat, u.name)
                u.dup = n > 1
                self._finish(u, "CONFIRMED", "paid")
                if not u.dup:
                    g["useful"] += dt
                self._log(E_CONFIRM, u, u.seat, int(u.dup))
            else:
                self._finish(u, "FAILED", "payment " + u.pay_result.lower())
                self._log(E_FAIL, u, FAIL_REASON[u.pay_result])
        else:
            if ok and self.store.confirm(u.inv, u.seat, u.name):
                self._finish(u, "CONFIRMED", "paid")
                g["useful"] += dt
                self._log(E_CONFIRM, u, u.seat, 0)
            else:
                self.store.release(u.inv, u.seat, u.name)
                self._log(E_RELEASE, u, u.seat)
                self._finish(u, "FAILED", "payment " + u.pay_result.lower())
                self._log(E_FAIL, u, FAIL_REASON.get(u.pay_result, 0))
        if self.mode == "queue":
            self._dispatch()

    # ---- results --------------------------------------------------------------------------
    def pending(self):
        return sum(1 for u in self.users if u.state not in DONE) + self._live_arrivals()

    def _live_arrivals(self):
        return sum(1 for e in self.heap if e[2] == self.ARRIVE)

    def confirmed_list(self):
        return [(u.inv, u.seat, u.name) for u in self.users if u.state == "CONFIRMED"]

    def avg_service(self, default=2.0):
        d = self.pay_done_times
        return sum(d) / len(d) if d else default

    def summary(self):
        us = self.users
        n = len(us)
        conf = [u for u in us if u.state == "CONFIRMED"]
        reach = [u for u in us if u.t_start is not None]
        waits = sorted(u.t_start - u.t_join for u in reach)
        ends = [u.t_end for u in us if u.t_end is not None]
        t0 = min((u.t_join for u in us), default=0.0)
        span = max((max(ends) - t0) if ends else 0.0, 1e-9)
        aud = self.store.audit(self.confirmed_list())
        valid = aud["booked"]
        p95 = waits[min(len(waits) - 1, int(0.95 * len(waits)))] if waits else 0.0
        jain = (sum(waits) ** 2) / (len(waits) * sum(w * w for w in waits)) if waits and sum(w * w for w in waits) else 1.0
        order = sorted(reach, key=lambda u: (u.t_join, u.idx))
        inv_ratio = _inversions([u.t_start for u in order]) / max(1, len(order) * (len(order) - 1) / 2)
        honored = [u for u in conf if u.pref]
        return {
            "mode": self.mode, "users": n, "gateways": self.n,
            "paid": len(conf), "valid_tickets": valid, "duplicates": aud["extra_bookings"],
            "double_booked_seats": aud["double_booked_seats"], "refunds_due": aud["extra_bookings"],
            "failed": sum(u.state == "FAILED" for u in us), "sold_out": sum(u.state == "SOLD_OUT" for u in us),
            "reached_gateway": len(reach), "reached_pct": len(reach) / n if n else 0.0,
            "success_rate": valid / n if n else 0.0,
            "avg_wait": sum(waits) / len(waits) if waits else 0.0, "p95_wait": p95,
            "max_wait": waits[-1] if waits else 0.0,
            "avg_outcome_time": sum(u.t_end - u.t_join for u in us if u.t_end is not None) / n if n else 0.0,
            "avg_time_to_ticket": (sum(u.t_end - u.t_join for u in conf if not u.dup) / max(1, sum(1 for u in conf if not u.dup))),
            "throughput": valid / span,
            "utilization": sum(g["busy"] for g in self.gw) / (self.n * span),
            "useful_utilization": sum(g["useful"] for g in self.gw) / (self.n * span),
            "gateway_rejections": sum(u.attempts for u in us),
            "inversion_ratio": inv_ratio, "jain_wait": jain,
            "seat_conflicts": aud["conflicts"], "audit_ok": aud["ok"], "db_matches_users": aud["db_matches_users"],
            "seats_total": aud["total"], "makespan": span,
            "pref_honored_pct": (sum(u.honored for u in honored) / len(honored)) if honored else None,
        }

    # ---- live view --------------------------------------------------------------------------
    def live_state(self, inv, me=None, queue_cap=2000):
        c = self.store.counts(inv)
        st = {"clock": round(self.clock, 2), "queue": [u.idx for u in list(self.queue)[:queue_cap]],
              "queue_len": len(self.queue), "seat_map": self.store.seat_map(inv), "counts": c,
              "joined": len(self.users), "confirmed": sum(u.state == "CONFIRMED" for u in self.users),
              "failed": sum(u.state == "FAILED" for u in self.users),
              "sold_out": sum(u.state == "SOLD_OUT" for u in self.users),
              "gateways": [{"id": g["id"], "user": g["user"].name if g["user"] else None,
                            "idx": g["user"].idx if g["user"] else None,
                            "seat": g["user"].seat if g["user"] else None,
                            "progress": round((self.clock - g["since"]) / g["user"].pay_time, 3) if g["user"] else 0,
                            "busy_pct": round(g["busy"] / max(self.clock, 1e-9), 3)} for g in self.gw],
              "pending_arrivals": self._live_arrivals(), "max_busy": self.max_busy, "recent": self.done_log[-150:],
              "busy": sum(1 for g in self.gw if g["user"]),
              "audit": self.store.audit(self.confirmed_list())}
        if me:
            u = next((x for x in self.users if x.name == me), None)
            if u is None:
                st["me"] = {"state": "NOT_YET"}
            else:
                m = {"state": u.state, "idx": u.idx, "seat": u.seat, "gateway": u.gateway,
                     "t_join": round(u.t_join, 2), "t_start": None if u.t_start is None else round(u.t_start, 2),
                     "t_end": None if u.t_end is None else round(u.t_end, 2), "reason": u.reason,
                     "pref": u.pref, "honored": u.honored}
                if u.state == "QUEUED":
                    pos = next((i for i, w in enumerate(self.queue, 1) if w is u), 0)
                    m["position"] = pos
                    m["eta"] = round(pos / self.n * self.avg_service(), 1)
                    m["ahead_total"] = pos - 1
                if u.state == "PAYING":
                    g = self.gw[u.gateway]
                    m["progress"] = round((self.clock - g["since"]) / u.pay_time, 3)
                m["rank"] = u.idx + 1
                st["me"] = m
        return st


def _inversions(a):
    """Number of pairs i<j with a[i] > a[j] (merge-sort count)."""
    def sort(x):
        if len(x) < 2:
            return x, 0
        m = len(x) // 2
        l, cl = sort(x[:m])
        r, cr = sort(x[m:])
        out, i, j, c = [], 0, 0, cl + cr
        while i < len(l) and j < len(r):
            if l[i] <= r[j]:
                out.append(l[i]); i += 1
            else:
                out.append(r[j]); j += 1
                c += len(l) - i
        return out + l[i:] + r[j:], c
    return sort(list(a))[1]


def run_mode(mode, trace, inventories, n_gateways=5, seed=0, record=False, **kw):
    return Sim(mode, trace, inventories, n_gateways=n_gateways, seed=seed, record=record, **kw).run()


def describe_seat(inv_cls, seat):
    return seat_label(inv_cls, seat) if inv_cls and seat else None
