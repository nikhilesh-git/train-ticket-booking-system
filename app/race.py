"""Real-thread race test on a real SQLite file: many users book at the same instant.

naive   : read a free seat -> (payment latency) -> unconditional write.   => double booking
atomic  : BEGIN IMMEDIATE; pick + conditional UPDATE (hold) -> pay -> conditional confirm.  => 0 duplicates
Uses the same SQL strings as the simulator (app.engine).
"""
import os, random, sqlite3, tempfile, threading, time
from .engine import (SQL_PICK, SQL_HOLD, SQL_CONFIRM, SQL_RELEASE, SQL_INSERT, SCHEMA,
                     BOOKINGS_GUARDED, BOOKINGS_OPEN)


def _setup(path, seats, guarded):
    db = sqlite3.connect(path, isolation_level=None)
    db.executescript(SCHEMA + (BOOKINGS_GUARDED if guarded else BOOKINGS_OPEN))
    db.executemany("INSERT INTO seats(inv, seat_no, btype) VALUES('T',?,'')", [(s,) for s in range(1, seats + 1)])
    db.close()


def thread_race(mode="naive", users=200, seats=50, work_ms=4.0, fail_rate=0.0, seed=0):
    d = tempfile.mkdtemp()
    path = os.path.join(d, "race.db")
    _setup(path, seats, guarded=(mode == "atomic"))
    barrier = threading.Barrier(users, timeout=120)    # a thread failing early breaks it instead of hanging
    results, lock = [], threading.Lock()

    def worker(i):
        rng = random.Random(seed * 100003 + i)
        uid = f"u{i}"
        db = sqlite3.connect(path, timeout=60, isolation_level=None)
        barrier.wait()                                   # everyone clicks "book" at the same instant
        out = ("SOLD_OUT", None)
        try:
            if mode == "naive":
                free = [r[0] for r in db.execute("SELECT seat_no FROM seats WHERE inv='T' AND status='AVAILABLE'")]
                if free:
                    seat = rng.choice(free)                                        # read ...
                    time.sleep(work_ms / 1000 * rng.uniform(.5, 1.5))              # ... payment ...
                    if rng.random() >= fail_rate:
                        db.execute("UPDATE seats SET status='BOOKED', user_id=? WHERE inv='T' AND seat_no=?", (uid, seat))
                        db.execute(SQL_INSERT, ("T", seat, uid))                   # ... unconditional write
                        out = ("CONFIRMED", seat)
                    else:
                        out = ("FAILED", seat)
            else:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(SQL_PICK, ("T",)).fetchone()
                seat = None
                if row and db.execute(SQL_HOLD, (uid, "T", row[0])).rowcount == 1:
                    seat = row[0]
                db.execute("COMMIT")
                if seat is not None:
                    time.sleep(work_ms / 1000 * rng.uniform(.5, 1.5))
                    if rng.random() >= fail_rate:
                        db.execute("BEGIN IMMEDIATE")
                        if db.execute(SQL_CONFIRM, ("T", seat, uid)).rowcount == 1:
                            db.execute(SQL_INSERT, ("T", seat, uid))
                            out = ("CONFIRMED", seat)
                        db.execute("COMMIT")
                    else:
                        db.execute("BEGIN IMMEDIATE")
                        db.execute(SQL_RELEASE, ("T", seat, uid))
                        db.execute("COMMIT")
                        out = ("FAILED", seat)
        finally:
            db.close()
        with lock:
            results.append(out)

    ts = [threading.Thread(target=worker, args=(i,)) for i in range(users)]
    t0 = time.time()
    [t.start() for t in ts]
    [t.join() for t in ts]
    el = time.time() - t0
    db = sqlite3.connect(path)
    rows = db.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
    distinct = db.execute("SELECT COUNT(DISTINCT seat_no) FROM bookings").fetchone()[0]
    dseats = db.execute("SELECT COUNT(*) FROM (SELECT seat_no FROM bookings GROUP BY seat_no HAVING COUNT(*)>1)").fetchone()[0]
    db.close()
    try:
        os.remove(path); os.rmdir(d)
    except OSError:
        pass
    conf = sum(1 for r in results if r[0] == "CONFIRMED")
    return {"mode": mode, "users": users, "seats": seats, "confirmed": conf, "distinct_seats": distinct,
            "duplicates": rows - distinct, "double_booked_seats": dseats, "seconds": round(el, 2)}
