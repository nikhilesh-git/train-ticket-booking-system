"""Parameter sweeps over the three modes with PAIRED traces (same users, same payment outcomes)."""
import math
from .engine import MODES, make_trace, run_mode

BASE = dict(users=300, seats=100, gateways=5, mean_pay=2.0, fail_rate=0.10, timeout_rate=0.03,
            window=2.0, kind="burst", rate=3.0, patience=60.0)
KEYS = ["valid_tickets", "paid", "duplicates", "double_booked_seats", "gateway_rejections", "avg_wait", "p95_wait",
        "max_wait", "throughput", "utilization", "useful_utilization", "reached_pct", "success_rate", "failed",
        "sold_out", "inversion_ratio", "jain_wait", "avg_outcome_time", "avg_time_to_ticket", "makespan", "seat_conflicts", "refunds_due"]
SWEEPABLE = {"gateways": "Payment gateways", "mean_pay": "Mean payment time (s)", "fail_rate": "Payment failure rate",
             "users": "Burst size (users, seats fixed)", "rate": "Arrival rate (users/s, Poisson)",
             "patience": "User patience (s)"}


def one_run(p: dict, mode: str, seed: int, record=False, prefs=False):
    inv = {"T": {"seats": int(p["seats"]), "cls": None}}
    tr = make_trace(int(p["users"]), "T", p["kind"], p["window"], p["rate"], seed, p["mean_pay"], p["fail_rate"],
                    p["timeout_rate"], prefs=prefs)
    return run_mode(mode, tr, inv, int(p["gateways"]), seed=seed, record=record, patience=p["patience"])


def mean_ci(xs):
    n = len(xs)
    m = sum(xs) / n
    if n < 2:
        return m, 0.0
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))
    return m, 1.96 * sd / math.sqrt(n)


def compare(p: dict, seeds=8, modes=MODES):
    """Run every mode on the same `seeds` traces; return {mode: {metric: mean, metric_ci: ci}}."""
    acc = {m: {k: [] for k in KEYS} for m in modes}
    for sd in range(seeds):
        for m in modes:
            s = one_run(p, m, sd).summary()
            for k in KEYS:
                acc[m][k].append(float(s[k]))
    out = {}
    for m in modes:
        out[m] = {}
        for k in KEYS:
            mu, ci = mean_ci(acc[m][k])
            out[m][k], out[m][k + "_ci"] = mu, ci
    return out


def sweep(param: str, values, base=None, seeds=6, modes=MODES):
    p0 = {**BASE, **(base or {})}
    rows = []
    for v in values:
        p = {**p0, param: v}
        if param == "rate":
            p["kind"] = "poisson"
        rows.append({"value": v, "modes": compare(p, seeds, modes)})
    return {"param": param, "label": SWEEPABLE.get(param, param), "base": p0, "seeds": seeds, "rows": rows}
