# TrainQ: virtual queue-based train booking (Booking theme, sub-theme 1)

One FIFO queue of all users, a fixed pool of N payment gateways, the next user moves to a gateway the moment one frees up,
and a seat is confirmed only after payment succeeds. The project evaluates how well this keeps bookings consistent under load.

## Run
```
pip install -r requirements.txt
uvicorn app.main:app --reload        # open http://localhost:8000
pytest -q tests                      # 13 tests
python -m sim.run_experiments        # about 80 s; rewrites results/ (add --quick for a fast pass)
python -m sim.run_experiments --trace log.csv   # also replay real arrival times (column t, seconds)
```
Rebuild the compact train data from the raw JSON files: `python scripts/build_data.py path/to/raw_dir`.

## What to show (in this order)
1. **Present tab**: the claim and the demo script.
2. **Live queue**: start a demo sale. Waiting users hold no seat; a seat is held only at a gateway. Read the live checks.
3. **Why a queue**: same crowd and payments through three systems. Then the real-thread SQLite test.
4. **Experiments**: gateway sizing, and sweeps over payment time, failure rate, burst size, arrival rate.
The booked ticket is only the receipt; the evidence is the comparison and the sweeps.

## Three systems on the same trace
| Mode | Rule |
|---|---|
| queue | FIFO queue; atomic seat hold on reaching a gateway; confirm after payment |
| direct_hold | no queue; users retry for the gateways; seat locked on arrival |
| naive | no queue, no lock; read a free seat, pay, then write (check-then-write race) |

Invariants: one seat one owner; confirmed only after payment; never more than N payments at once.
Enforced by conditional UPDATEs inside BEGIN IMMEDIATE, an owner-checked confirm, UNIQUE(inv, seat), and an independent audit.

## Results (10 paired seeds, 300 users, 100 seats, 5 gateways)
| System | Seats sold | Duplicates | Gateway rejections | Reached a gateway |
|---|---|---|---|---|
| Virtual queue | 100 | 0 | 0 | 38% |
| No queue, seat locked | 88.4 | 0 | 3,376 | 34% |
| No queue, no lock | 100 | 15.1 | 21,006 | 44% |

Real threads (200 threads, 50 seats, SQLite file): no lock 150-152 duplicates, atomic hold 0 (thread timing varies between runs).
Queue wait is roughly 105-120/N seconds; without a lock, duplicates grow with the number of gateways.
"Reached a gateway" counts only users who got a seat and started paying. In the queue, the rest are told "sold out"
only once no seat is free or held, so a seat released by a failed payment still goes to the next user in line.
All tables and figures are in `results/`.

## Layout
`app/engine.py` discrete-event engine, `app/race.py` real-thread test, `app/experiments.py` sweeps, `app/catalog.py` train search and demand model,
`app/main.py` API, `app/static/` frontend, `sim/run_experiments.py`, `tests/`, `data/trains_compact.json.gz`.

## Assumptions and limits
- Demand per seat is modelled (type, distance, class); the dataset has timetables only. Coach counts are synthetic.
- Payments are simulated (0.5-1.5x mean latency, 10% failure, 3% timeout), drawn once per user so all systems see the same outcomes.
- No-queue users retry every 0.2-1.0 s for 60 s; naive picks a random free seat at the gateway. These are modelling choices.
- No queue abandonment; single process and database.
