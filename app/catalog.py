"""Train catalog built from the Indian Railways dataset + a transparent demand model."""
import gzip, json, math, pathlib
from collections import defaultdict
from .layout import CLASSES, COACHES, capacity, seat_label

DATA = pathlib.Path(__file__).resolve().parent.parent / "data" / "trains_compact.json.gz"
TYPE_NAME = {"SF": "Superfast", "EXP": "Express", "PASS": "Passenger"}

# ---- demand model (ASSUMPTION: the dataset has timetables only, no booking counts) -------------
# users competing per seat when booking opens = base[type] * distance factor * class factor.
# Replace with real logs by passing a trace file (see sim/run_experiments.py --trace).
BASE = {"SF": 3.2, "EXP": 2.4, "PASS": 1.1}
CLASS_F = {"SL": 1.0, "3A": 0.85, "2A": 0.55}
CROWD_MAX = 1500


def demand(train_type: str, cls: str, km: int) -> dict:
    cap = capacity(train_type, cls)
    dist_f = min(1.6, max(0.75, 0.75 + km / 1800))
    ratio = BASE[train_type] * dist_f * CLASS_F[cls]
    return {"seats": cap, "ratio": round(ratio, 2), "users": min(CROWD_MAX, round(cap * ratio))}


class Catalog:
    def __init__(self, path=DATA):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            self.trains = json.load(f)
        self.by_no = {}
        self.stn = {}                      # code -> [name, #trains]
        self.at = defaultdict(list)        # code -> [(train idx, stop idx)]
        for i, t in enumerate(self.trains):
            self.by_no.setdefault(t["n"], i)
            for j, s in enumerate(t["s"]):
                self.at[s[0]].append((i, j))
                e = self.stn.setdefault(s[0], [s[1], 0])
                e[1] += 1
        self._names = sorted(((v[1], c, v[0]) for c, v in self.stn.items()), reverse=True)

    # ---- stations -----------------------------------------------------------------------
    def stations(self, q: str, limit=8):
        q = q.strip().upper()
        if not q:
            return []
        hits = [(n, c, nm) for n, c, nm in self._names if nm.upper().startswith(q) or c == q]
        hits += [(n, c, nm) for n, c, nm in self._names if q in nm.upper() and not nm.upper().startswith(q) and c != q]
        return [{"code": c, "name": nm, "trains": n} for n, c, nm in hits[:limit]]

    # ---- search -------------------------------------------------------------------------
    @staticmethod
    def _min(t):
        try:
            h, m = t.split(":")
            return int(h) * 60 + int(m)
        except Exception:
            return None

    def _segment(self, t, a, b):
        sa, sb = t["s"][a], t["s"][b]
        dep, arr = self._min(sa[3]), self._min(sb[2])
        dur = None
        if dep is not None and arr is not None:
            dur = (sb[5] - sa[5]) * 1440 + arr - dep
        return {"from": sa[1], "from_code": sa[0], "to": sb[1], "to_code": sb[0],
                "dep": sa[3], "arr": sb[2], "duration": dur, "km": max(0, sb[4] - sa[4]),
                "day_offset": sb[5] - sa[5]}

    def card(self, i, a, b, weekday=None):
        t = self.trains[i]
        seg = self._segment(t, a, b)
        classes = []
        for cls in CLASSES:
            if capacity(t["t"], cls):
                d = demand(t["t"], cls, seg["km"])
                classes.append({"cls": cls, "label": CLASSES[cls]["label"], **d})
        return {"number": t["n"], "name": t["nm"], "type": t["t"], "type_name": TYPE_NAME[t["t"]],
                "days": t["d"], "runs_on_date": None if weekday is None else t["d"][weekday] == "1",
                "stops": len(t["s"]), **seg, "classes": classes}

    def search(self, frm: str, to: str, weekday=None, limit=40):
        frm, to = frm.upper(), to.upper()
        tos = {i: j for i, j in self.at.get(to, [])}
        out = []
        for i, a in self.at.get(frm, []):
            b = tos.get(i)
            if b is not None and a < b:
                out.append(self.card(i, a, b, weekday))
        out.sort(key=lambda c: (not c["runs_on_date"] if weekday is not None else 0,
                                c["type"] != "SF", c["duration"] if c["duration"] is not None else 1e9))
        return out[:limit]

    def train(self, number: str):
        i = self.by_no.get(number)
        if i is None:
            return None
        t = self.trains[i]
        return {"number": t["n"], "name": t["nm"], "type": t["t"], "days": t["d"],
                "route": [{"code": s[0], "name": s[1], "arr": s[2], "dep": s[3], "km": s[4], "day": s[5]}
                          for s in t["s"]]}

    def card_for(self, number, frm=None, to=None, weekday=None):
        i = self.by_no.get(number)
        if i is None:
            return None
        t = self.trains[i]
        codes = [s[0] for s in t["s"]]
        a = codes.index(frm.upper()) if frm and frm.upper() in codes else 0
        b = codes.index(to.upper()) if to and to.upper() in codes else len(codes) - 1
        if a >= b:
            a, b = 0, len(codes) - 1
        return self.card(i, a, b, weekday)

    def varied(self, n=4, train_type=None):
        """n distinct trains of one type spread across the distance range (longest first).
        Reversed duplicates (same two end stations) are skipped. Used for demos and experiment E7."""
        seen, pool = set(), []
        for i, t in enumerate(self.trains):
            if train_type and t["t"] != train_type:
                continue
            key = frozenset((t["s"][0][0], t["s"][-1][0]))
            if key in seen or t["s"][-1][4] < 20:
                continue
            seen.add(key)
            pool.append((t["s"][-1][4], i))
        pool.sort()
        if not pool:
            return []
        idx = sorted({int(q * (len(pool) - 1)) for q in [0.97 - k * (0.8 / max(1, n - 1)) for k in range(n)]}, reverse=True)
        return [self.card(pool[j][1], 0, len(self.trains[pool[j][1]]["s"]) - 1) for j in idx]
