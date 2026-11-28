"""Run every experiment, write results/*.csv, results/*.png and results/results.json.

    python -m sim.run_experiments            # full run (about a minute)
    python -m sim.run_experiments --quick    # fewer seeds
    python -m sim.run_experiments --trace my_log.csv   # also replay real arrival times (column: t, seconds)
"""
import argparse, csv, json, pathlib, sys, time
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from app.catalog import Catalog
from app.engine import MODES, MODE_LABEL, make_trace, run_mode
from app.experiments import BASE, compare, one_run, sweep
from app.race import thread_race

OUT = pathlib.Path(__file__).resolve().parent.parent / "results"
COL = {"queue": "#1f5fbf", "direct_hold": "#e08a00", "naive": "#c62f2f"}
plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                     "grid.alpha": .25, "figure.dpi": 130})


def write_csv(name, rows):
    if not rows:
        return
    with open(OUT / name, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def flat(sw):
    out = []
    for r in sw["rows"]:
        for m, d in r["modes"].items():
            out.append({sw["param"]: r["value"], "mode": m, **{k: round(v, 4) for k, v in d.items()}})
    return out


def line_fig(sw, panels, fname, title):
    fig, axs = plt.subplots(1, len(panels), figsize=(3.1 * len(panels), 3.0))
    xs = [r["value"] for r in sw["rows"]]
    for ax, (key, label) in zip(axs, panels):
        for m in MODES:
            ys = [r["modes"][m][key] for r in sw["rows"]]
            ci = [r["modes"][m][key + "_ci"] for r in sw["rows"]]
            ax.errorbar(xs, ys, yerr=ci, marker="o", ms=3.5, lw=1.5, capsize=2, color=COL[m], label=MODE_LABEL[m])
        ax.set_title(label, fontsize=9)
        ax.set_xlabel(sw["label"])
    axs[0].legend(fontsize=7, frameon=False)
    fig.suptitle(title, fontsize=10, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(OUT / fname)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--trace")
    a = ap.parse_args()
    seeds = 3 if a.quick else 10
    OUT.mkdir(exist_ok=True)
    t0 = time.time()
    res = {"meta": {"base": BASE, "seeds": seeds, "modes": list(MODES), "labels": MODE_LABEL}}

    # E0: real threads on a real SQLite file -------------------------------------------------
    reps = 2 if a.quick else 5
    e0 = []
    for mode in ("naive", "atomic"):
        for r in range(reps):
            e0.append(thread_race(mode, 200, 50, seed=r))
    res["e0"] = e0
    write_csv("e0_thread_race.csv", e0)
    fig, ax = plt.subplots(figsize=(4.2, 3))
    for i, mode in enumerate(("naive", "atomic")):
        v = [r["duplicates"] for r in e0 if r["mode"] == mode]
        ax.bar(i, sum(v) / len(v), color=COL["naive"] if mode == "naive" else COL["queue"])
        ax.text(i, sum(v) / len(v) + 2, f"{sum(v) / len(v):.0f}", ha="center")
    ax.set_xticks([0, 1], ["check, pay, write\n(no lock)", "atomic hold\nthen confirm"])
    ax.set_ylabel("duplicate bookings")
    ax.set_title("E0: 200 real threads, 50 seats, one SQLite file", fontsize=9, loc="left")
    fig.tight_layout(); fig.savefig(OUT / "e0_thread_race.png"); plt.close(fig)
    print("E0", round(time.time() - t0, 1), "s")

    # E1: core comparison --------------------------------------------------------------------
    e1 = compare(BASE, seeds)
    res["e1"] = e1
    write_csv("e1_core_comparison.csv", [{"mode": m, **{k: round(v, 4) for k, v in d.items()}} for m, d in e1.items()])
    fig, axs = plt.subplots(1, 5, figsize=(14, 2.9))
    for ax, (k, lab) in zip(axs, [("valid_tickets", "Valid tickets (of 100 seats)"), ("duplicates", "Duplicate bookings"),
                                  ("gateway_rejections", "Gateway rejections"), ("avg_time_to_ticket", "Avg time to a valid ticket (s)"),
                                  ("inversion_ratio", "Order inversions (unfairness)")]):
        for i, m in enumerate(MODES):
            ax.bar(i, e1[m][k], yerr=e1[m][k + "_ci"], color=COL[m], capsize=3)
        ax.set_title(lab, fontsize=9)
        ax.set_xticks(range(3), ["queue", "lock only", "no lock"], fontsize=8)
    fig.suptitle("E1: same 300 users, 100 seats, 5 gateways", fontsize=10, x=0.01, ha="left")
    fig.tight_layout(); fig.savefig(OUT / "e1_core_comparison.png"); plt.close(fig)
    print("E1", round(time.time() - t0, 1), "s")

    # E2-E6 sweeps ---------------------------------------------------------------------------
    cfg = [
        ("gateways", [1, 2, 3, 5, 8, 12], "e2_gateways", "E2: more gateways"),
        ("mean_pay", [1, 2, 3, 4, 6], "e3_payment_time", "E3: slower payments"),
        ("fail_rate", [0.0, 0.1, 0.2, 0.4, 0.6], "e4_failure_rate", "E4: more payment failures"),
        ("users", [100, 200, 400, 800, 1600], "e5_burst_size", "E5: bigger burst (100 seats)"),
        ("rate", [1, 2, 3, 6, 12], "e6_arrival_rate", "E6: Poisson arrivals instead of a burst"),
    ]
    res["sweeps"] = {}
    panels = [("valid_tickets", "Valid tickets"), ("duplicates", "Duplicate bookings"),
              ("avg_wait", "Avg wait to gateway (s)"), ("p95_wait", "p95 wait (s)"),
              ("useful_utilization", "Useful gateway utilization")]
    for param, vals, name, title in cfg:
        sw = sweep(param, vals, seeds=seeds)
        res["sweeps"][param] = sw
        write_csv(name + ".csv", flat(sw))
        line_fig(sw, panels, name + ".png", title)
        print(name, round(time.time() - t0, 1), "s")

    # E7: demand from real train data ---------------------------------------------------------
    cat = Catalog()
    chosen = cat.varied(4, "SF") + cat.varied(4, "EXP") + cat.varied(3, "PASS")
    e7 = []
    for c in chosen:
        cl = next(x for x in c["classes"] if x["cls"] == "SL")
        p = {**BASE, "users": cl["users"], "seats": cl["seats"], "window": 5.0}
        cmp = compare(p, 3 if a.quick else 4)
        e7.append({"train": f'{c["number"]} {c["name"]}', "type": c["type"], "route": f'{c["from"]} to {c["to"]}',
                   "km": c["km"], "seats": cl["seats"], "users": cl["users"], "ratio": cl["ratio"], "modes": cmp})
        print("E7", c["number"], round(time.time() - t0, 1), "s")
    res["e7"] = e7
    write_csv("e7_train_demand.csv", [{"train": r["train"], "type": r["type"], "km": r["km"], "seats": r["seats"],
                                       "users": r["users"], "mode": m, **{k: round(d[k], 3) for k in
                                       ("valid_tickets", "duplicates", "avg_wait", "p95_wait", "gateway_rejections")}}
                                      for r in e7 for m, d in r["modes"].items()])
    fig, axs = plt.subplots(1, 2, figsize=(11, 3.4))
    xs = range(len(e7))
    for j, (k, lab) in enumerate([("duplicates", "Duplicate bookings"), ("avg_wait", "Avg wait to gateway (s)")]):
        for i, m in enumerate(MODES):
            axs[j].bar([x + (i - 1) * 0.27 for x in xs], [r["modes"][m][k] for r in e7], 0.27, color=COL[m], label=MODE_LABEL[m])
        axs[j].set_xticks(list(xs), [r["train"].split()[0] for r in e7], rotation=45, fontsize=7)
        axs[j].set_title(lab, fontsize=9)
    axs[0].legend(fontsize=7, frameon=False)
    fig.suptitle("E7: demand set from real trains in the dataset (Sleeper class)", fontsize=10, x=0.01, ha="left")
    fig.tight_layout(); fig.savefig(OUT / "e7_train_demand.png"); plt.close(fig)

    # time series (record samples) --------------------------------------------------------------
    ts = {}
    fig, axs = plt.subplots(1, 3, figsize=(11, 2.9))
    for m in MODES:
        s = one_run(BASE, m, 0).samples
        ts[m] = s
        axs[0].plot([x[0] for x in s], [x[1] for x in s], color=COL[m], label=MODE_LABEL[m])
        axs[1].plot([x[0] for x in s], [x[3] for x in s], color=COL[m])
        axs[2].plot([x[0] for x in s], [x[4] for x in s], color=COL[m])
    axs[0].set_title("Users waiting", fontsize=9); axs[1].set_title("Seats booked", fontsize=9)
    axs[2].set_title("Duplicate bookings so far", fontsize=9)
    for ax in axs:
        ax.set_xlabel("simulated seconds")
    axs[0].legend(fontsize=7, frameon=False)
    fig.tight_layout(); fig.savefig(OUT / "e8_time_series.png"); plt.close(fig)
    res["timeseries"] = ts

    # optional: replay a real arrival log -----------------------------------------------------------
    if a.trace:
        times = [float(r["t"]) for r in csv.DictReader(open(a.trace))]
        inv = {"T": {"seats": BASE["seats"], "cls": None}}
        rep = {}
        for m in MODES:
            tr = make_trace(0, "T", times=times, seed=0)
            s = run_mode(m, tr, inv, BASE["gateways"], seed=0).summary()
            rep[m] = {k: s[k] for k in ("valid_tickets", "duplicates", "avg_wait", "p95_wait", "gateway_rejections")}
        res["replay"] = rep

    (OUT / "results.json").write_text(json.dumps(res, separators=(",", ":")))
    print("done", round(time.time() - t0, 1), "s ->", OUT)


if __name__ == "__main__":
    sys.exit(main())
