"""Coach layouts and class configuration (shared by engine, catalog and API)."""

# berths per coach, berths per bay, and the berth type sequence inside one bay
CLASSES = {
    "SL": {"label": "Sleeper", "berths": 72, "per_bay": 8, "pattern": ["LB", "MB", "UB", "LB", "MB", "UB", "SL", "SU"]},
    "3A": {"label": "AC 3 Tier", "berths": 64, "per_bay": 8, "pattern": ["LB", "MB", "UB", "LB", "MB", "UB", "SL", "SU"]},
    "2A": {"label": "AC 2 Tier", "berths": 48, "per_bay": 6, "pattern": ["LB", "UB", "LB", "UB", "SL", "SU"]},
}

# coaches per class by train type (synthetic: the dataset has no coach composition)
COACHES = {
    "SF": {"SL": 3, "3A": 2, "2A": 1},
    "EXP": {"SL": 3, "3A": 1, "2A": 1},
    "PASS": {"SL": 2},
}


def berth_type(cls: str, seat_no: int) -> str:
    c = CLASSES[cls]
    return c["pattern"][((seat_no - 1) % c["berths"]) % c["per_bay"]]


def seat_label(cls: str, seat_no: int) -> dict:
    c = CLASSES[cls]
    coach = (seat_no - 1) // c["berths"] + 1
    b = (seat_no - 1) % c["berths"] + 1
    return {"coach": f"{cls[0] if cls == 'SL' else 'B' if cls == '3A' else 'A'}{coach}", "berth": b,
            "type": berth_type(cls, seat_no)}


def capacity(train_type: str, cls: str) -> int:
    return COACHES.get(train_type, {}).get(cls, 0) * CLASSES[cls]["berths"]
