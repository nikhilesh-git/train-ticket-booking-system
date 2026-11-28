import pytest
from app.engine import MODES, Sim, make_trace, run_mode, _inversions
from app.race import thread_race

INV = {"T": {"seats": 40, "cls": None}}


def trace(n=150, seed=1, **kw):
    return make_trace(n, "T", seed=seed, **kw)


def test_queue_never_double_books():
    for sd in range(6):
        s = run_mode("queue", trace(seed=sd), INV, 4, seed=sd).summary()
        assert s["seat_conflicts"] == 0 and s["duplicates"] == 0 and s["audit_ok"]


def test_direct_hold_never_double_books():
    for sd in range(6):
        s = run_mode("direct_hold", trace(seed=sd), INV, 4, seed=sd).summary()
        assert s["seat_conflicts"] == 0 and s["duplicates"] == 0


def test_naive_double_books():
    dup = sum(run_mode("naive", trace(seed=sd), INV, 5, seed=sd).summary()["duplicates"] for sd in range(6))
    assert dup > 0


def test_never_more_busy_gateways_than_N():
    for n in (1, 3, 5):
        s = run_mode("queue", trace(), INV, n, seed=2, sample_dt=0.1)
        assert max(x[2] for x in s.samples) <= n


def test_seat_confirmed_only_after_payment():
    for m in ("queue", "direct_hold"):
        sim = run_mode(m, trace(fail_rate=0.3), INV, 3, seed=3)
        for u in sim.users:
            assert (u.state == "CONFIRMED") == (u.pay_result == "SUCCESS" and u.seat is not None and u.t_pay1 is not None)
        assert sim.store.counts()["HELD"] == 0          # nothing left locked


def test_fifo_order_one_gateway():
    sim = run_mode("queue", trace(60), {"T": {"seats": 500, "cls": None}}, 1, seed=1)
    starts = [u.t_start for u in sorted(sim.users, key=lambda u: u.idx) if u.t_start is not None]
    assert starts == sorted(starts)
    assert sim.summary()["inversion_ratio"] == 0


def test_hold_only_at_gateway():
    """A user who is still waiting in the queue holds no seat."""
    sim = Sim("queue", trace(100), INV, n_gateways=2, seed=1, sample_dt=None).run(until=3.0)
    waiting = [u for u in sim.users if u.state == "QUEUED"]
    assert waiting and all(u.seat is None for u in waiting)
    assert sim.store.counts()["HELD"] <= 2


def test_queue_no_premature_sold_out():
    """Nobody is told 'sold out' while a seat could still come back from a failed payment."""
    for sd in range(10):
        sim = run_mode("queue", trace(seed=sd, fail_rate=0.3), INV, 5, seed=sd)
        c = sim.store.counts()
        if any(u.state == "SOLD_OUT" for u in sim.users):
            assert c["AVAILABLE"] == 0 and c["HELD"] == 0 and c["BOOKED"] == INV["T"]["seats"]


def test_reached_gateway_means_paid():
    """A user counts as reaching a gateway only if they started a payment there."""
    for m in MODES:
        sim = run_mode(m, trace(seed=4), INV, 4, seed=4)
        assert all(u.t_pay0 is not None for u in sim.users if u.t_start is not None)


def test_one_seat_one_owner_db_constraint():
    from app.engine import SeatStore
    st = SeatStore({"T": {"seats": 3, "cls": None}}, guarded=True)
    seat, _ = st.hold("T", "a")
    assert st.confirm("T", seat, "a")
    assert not st.confirm("T", seat, "b")                      # owner-checked confirm
    import sqlite3
    with pytest.raises(sqlite3.IntegrityError):
        st.db.execute("INSERT INTO bookings VALUES('T',?,?)", (seat, "b"))   # unique constraint backs it up


def test_same_trace_in_every_mode():
    t = trace()
    users = {m: run_mode(m, t, INV, 5, seed=1).summary()["users"] for m in MODES}
    assert len(set(users.values())) == 1


def test_inversions_helper():
    assert _inversions([1, 2, 3]) == 0 and _inversions([3, 2, 1]) == 3


def test_real_threads_naive_vs_atomic():
    n = thread_race("naive", 60, 15, seed=1)
    a = thread_race("atomic", 60, 15, seed=1)
    assert n["duplicates"] > 0
    assert a["duplicates"] == 0 and a["confirmed"] == 15
