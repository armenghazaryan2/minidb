"""Column storage: one compact typed array per attribute.

A list of one million Python dicts needs hundreds of megabytes. Here a row is
only a position (a "slot") in eight arrays. Deleted slots are reused.
"""
from array import array

from .schema import COLUMNS, STATUSES, clean, date_to_day, day_to_date


class ColumnStore:
    def __init__(self):
        self.columns = {n: array(t) for n, (_, t) in COLUMNS.items()}
        self.alive = bytearray()
        self.free = []
        self.slot_of = {}  # parcel_id -> slot, the primary key index
        self.names = {"hub": [], "status": list(STATUSES)}
        self.codes = {"hub": {}, "status": {s: i for i, s in enumerate(STATUSES)}}

    def __len__(self):
        return len(self.slot_of)

    @staticmethod
    def domain(name):
        return "status" if name == "status" else "hub"

    def load(self, data, hubs):
        """Bulk load generated columns into an empty store."""
        if self.alive:
            raise ValueError("bulk load needs an empty store")
        if set(data) != set(COLUMNS):
            raise ValueError("columns do not match the schema")
        if len({len(v) for v in data.values()}) != 1:
            raise ValueError("columns have different lengths")
        ids = data["parcel_id"]
        slot_of = dict(zip(ids, range(len(ids))))
        if len(slot_of) != len(ids):
            raise ValueError("duplicate parcel_id in bulk load")
        self.columns = {n: array(COLUMNS[n][1], data[n]) for n in COLUMNS}
        self.alive = bytearray(b"\x01") * len(ids)
        self.slot_of = slot_of
        self.names["hub"] = list(hubs)
        self.codes["hub"] = {h: i for i, h in enumerate(hubs)}

    def encode(self, name, value, create=False):
        """Natural value -> stored value. None means an unknown category."""
        value = clean(name, value)
        kind = COLUMNS[name][0]
        if kind == "date":
            return date_to_day(value)
        if kind != "cat":
            return value
        domain = self.domain(name)
        code = self.codes[domain].get(value)
        if code is None and create:
            code = len(self.names[domain])
            self.names[domain].append(value)
            self.codes[domain][value] = code
        return code

    def decode(self, name, raw):
        kind = COLUMNS[name][0]
        if kind == "date":
            return day_to_date(raw)
        if kind == "cat":
            return self.names[self.domain(name)][raw]
        return raw

    def row(self, slot):
        return {n: self.decode(n, c[slot]) for n, c in self.columns.items()}

    def add(self, encoded):
        if self.free:
            slot = self.free.pop()
            for name, col in self.columns.items():
                col[slot] = encoded[name]
            self.alive[slot] = 1
        else:
            slot = len(self.alive)
            for name, col in self.columns.items():
                col.append(encoded[name])
            self.alive.append(1)
        self.slot_of[encoded["parcel_id"]] = slot
        return slot

    def remove(self, slot):
        del self.slot_of[self.columns["parcel_id"][slot]]
        self.alive[slot] = 0
        self.free.append(slot)

    def slots(self):
        alive = self.alive
        return (s for s in range(len(alive)) if alive[s])
