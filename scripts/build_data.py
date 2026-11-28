"""Compact the three Indian Railways JSON files into data/trains_compact.json.gz.
Usage: python scripts/build_data.py [raw_dir]   (raw_dir holds SF-TRAINS.json, EXP-TRAINS.json, PASS-TRAINS.json)"""
import gzip, json, re, sys, pathlib

raw = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "data/raw")
DAYS = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]
out = []
for kind in ("SF", "EXP", "PASS"):
    for t in json.load(open(raw / f"{kind}-TRAINS.json")):
        stops = []
        for s in t.get("trainRoute", []):
            nm, _, code = s["stationName"].rpartition(" - ")
            if not nm:
                nm, code = s["stationName"], s["stationName"][:3]
            km = int(re.sub(r"\D", "", s["distance"]) or 0)
            stops.append([code.strip(), nm.strip(), s["arrives"], s["departs"], km, int(s.get("day") or 1)])
        if len(stops) < 2:
            continue
        rd = t.get("runningDays", {})
        out.append({"n": t["trainNumber"], "nm": t["trainName"], "t": kind,
                    "d": "".join("1" if rd.get(d) else "0" for d in DAYS), "s": stops})
p = pathlib.Path("data/trains_compact.json.gz")
with gzip.open(p, "wt", encoding="utf-8", compresslevel=9) as f:
    json.dump(out, f, separators=(",", ":"))
print(len(out), "trains ->", p, round(p.stat().st_size / 1e6, 2), "MB")
