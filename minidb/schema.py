"""The parcel record: eight attributes of mixed types."""
from datetime import date, timedelta

EPOCH = date(2024, 1, 1)
STATUSES = ("created", "in_transit", "delivered", "returned", "lost")
MAX_DAY = 3650

# name -> (kind, array typecode). "cat" columns store a small integer code.
COLUMNS = {
    "parcel_id": ("int", "q"),
    "origin": ("cat", "i"),
    "destination": ("cat", "i"),
    "customer_id": ("int", "i"),
    "weight_kg": ("float", "d"),
    "price_amd": ("int", "i"),
    "ship_date": ("date", "i"),
    "status": ("cat", "i"),
}
DEFAULT_INDEXES = ("price_amd", "ship_date", "weight_kg", "customer_id")


def day_to_date(day):
    return EPOCH + timedelta(days=day)


def date_to_day(value):
    if isinstance(value, str):
        value = date.fromisoformat(value)
    if not isinstance(value, date):
        raise ValueError(f"not a date: {value!r}")
    return (value - EPOCH).days


def clean(name, value):
    """Check one value and return it in its natural Python type."""
    if name not in COLUMNS:
        raise KeyError(f"unknown attribute: {name}")
    kind = COLUMNS[name][0]
    if kind == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name} must be an integer, got {value!r}")
        limit = 2**63 if name == "parcel_id" else 2**31
        if not 0 <= value < limit:
            raise ValueError(f"{name} is out of range: {value}")
        return value
    if kind == "float":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} must be a number, got {value!r}")
        value = float(value)
        if not 0 < value < 10_000:  # also rejects NaN and infinity
            raise ValueError(f"{name} is out of range: {value}")
        return value
    if kind == "date":
        day = date_to_day(value)
        if not 0 <= day <= MAX_DAY:
            raise ValueError(f"{name} is out of range: {value}")
        return day_to_date(day)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{name} must be non-empty text, got {value!r}")
    if name == "status" and value not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    return value
