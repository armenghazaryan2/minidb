"""The database: changes, searching, planning and consistency checks."""
import heapq
import operator
import re
from itertools import islice

from .generator import generate_columns, hub_names
from .graph import RouteGraph
from .indexing import AVLIndex
from .schema import COLUMNS, DEFAULT_INDEXES
from .storage import ColumnStore

OPS = {"=": operator.eq, "!=": operator.ne, "<": operator.lt,
       "<=": operator.le, ">": operator.gt, ">=": operator.ge}
_CONDITION = re.compile(r"^\s*(\w+)\s*(<=|>=|!=|=|<|>)\s*(.+?)\s*$")


class MiniDB:
    def __init__(self, indexes=DEFAULT_INDEXES):
        for name in indexes:
            if name not in COLUMNS or COLUMNS[name][0] == "cat":
                raise ValueError(f"cannot index {name}")
        self.store = ColumnStore()
        self.indexes = {n: AVLIndex(self.store.columns[n]) for n in indexes}
        self.graph = RouteGraph()

    @classmethod
    def generate(cls, n, seed=42, n_hubs=300, indexes=DEFAULT_INDEXES, **options):
        db = cls(indexes)
        db.load(generate_columns(n, seed, n_hubs, **options), hub_names(n_hubs))
        return db

    def load(self, data, hubs):
        self.store.load(data, hubs)
        for name, index in self.indexes.items():
            index.key = self.store.columns[name]
            index.build(range(len(self.store.alive)))
        self.graph = self._graph_from_rows()

    def __len__(self):
        return len(self.store)

    def _graph_from_rows(self):
        counts = {}
        o, d = self.store.columns["origin"], self.store.columns["destination"]
        for slot in self.store.slots():
            pair = (o[slot], d[slot])
            counts[pair] = counts.get(pair, 0) + 1
        graph = RouteGraph()
        for (a, b), n in counts.items():
            graph.add(a, b, n)
        return graph

    # ---------- changes ----------
    def insert(self, record):
        """Add one parcel. Nothing changes if the record is not valid."""
        if set(record) != set(COLUMNS):
            missing, extra = set(COLUMNS) - set(record), set(record) - set(COLUMNS)
            raise ValueError(f"missing: {sorted(missing)}, unknown: {sorted(extra)}")
        for name, value in record.items():  # check all before changing anything
            self.store.encode(name, value)
        if record["origin"] == record["destination"]:
            raise ValueError("origin and destination must be different")
        if record["parcel_id"] in self.store.slot_of:
            raise ValueError(f"parcel_id {record['parcel_id']} already exists")
        encoded = {n: self.store.encode(n, v, create=True) for n, v in record.items()}
        slot = self.store.add(encoded)
        for index in self.indexes.values():
            index.insert(slot)
        self.graph.add(encoded["origin"], encoded["destination"])

    def _slot(self, parcel_id):
        try:
            return self.store.slot_of[parcel_id]
        except KeyError:
            raise KeyError(f"no parcel with id {parcel_id}") from None

    def delete(self, parcel_id):
        """Delete one parcel and return the deleted record."""
        slot = self._slot(parcel_id)
        record = self.store.row(slot)
        cols = self.store.columns
        for index in self.indexes.values():
            index.delete(slot)
        self.graph.remove(cols["origin"][slot], cols["destination"][slot])
        self.store.remove(slot)
        return record

    def update(self, parcel_id, /, **changes):
        """Change some attributes. Only the affected indexes are touched."""
        slot = self._slot(parcel_id)
        if "parcel_id" in changes:
            raise ValueError("parcel_id cannot be changed")
        for name, value in changes.items():
            self.store.encode(name, value)
        after = {**self.store.row(slot), **changes}
        if after["origin"] == after["destination"]:
            raise ValueError("origin and destination must be different")
        cols = self.store.columns
        encoded = {n: self.store.encode(n, v, create=True) for n, v in changes.items()}
        old_route = cols["origin"][slot], cols["destination"][slot]
        for name, raw in encoded.items():
            if cols[name][slot] == raw:
                continue
            index = self.indexes.get(name)
            if index:
                index.delete(slot)
            cols[name][slot] = raw
            if index:
                index.insert(slot)
        new_route = cols["origin"][slot], cols["destination"][slot]
        if new_route != old_route:
            self.graph.remove(*old_route)
            self.graph.add(*new_route)

    # ---------- searching ----------
    def get(self, parcel_id):
        slot = self.store.slot_of.get(parcel_id)
        return None if slot is None else self.store.row(slot)

    def _parse(self, conditions):
        """Accept 'price_amd >= 5000' strings or (name, op, value) tuples."""
        parsed = []
        for item in conditions:
            if isinstance(item, str):
                match = _CONDITION.match(item)
                if not match:
                    raise ValueError(f"cannot read condition: {item!r}")
                name, op, text = match.groups()
                if name not in COLUMNS:
                    raise KeyError(f"unknown attribute: {name}")
                text = text.strip("'\"")
                kind = COLUMNS[name][0]
                value = int(text) if kind == "int" else float(text) if kind == "float" else text
            else:
                name, op, value = item
                if name not in COLUMNS:
                    raise KeyError(f"unknown attribute: {name}")
            if op not in OPS:
                raise ValueError(f"unknown operator: {op}")
            if COLUMNS[name][0] == "cat" and op not in ("=", "!="):
                raise ValueError(f"{name} supports only = and !=")
            if COLUMNS[name][0] == "date":
                raw = self.store.encode(name, value)
            elif COLUMNS[name][0] == "cat":
                raw = self.store.encode(name, value)
                raw = -1 if raw is None else raw  # unknown hub: matches nothing
            else:
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise ValueError(f"{name} needs a number")
                raw = value
            parsed.append((name, op, raw))
        return parsed

    def _bounds(self, parsed):
        """Join conditions on one indexed attribute into one key range."""
        ranges = {}
        for name, op, raw in parsed:
            if name not in self.indexes or op == "!=":
                continue
            low, high, il, ih = ranges.get(name, (None, None, True, True))
            if op in (">", ">=", "="):
                if low is None or raw > low or (raw == low and op == ">"):
                    low, il = raw, op != ">"
            if op in ("<", "<=", "="):
                if high is None or raw < high or (raw == high and op == "<"):
                    high, ih = raw, op != "<"
            ranges[name] = (low, high, il, ih)
        return ranges

    def _plan(self, parsed, order_by, limit):
        """Choose how to read the rows. Returns (kind, attribute, range, count)."""
        total = len(self)
        for name, op, raw in parsed:
            if name == "parcel_id" and op == "=":
                return "primary key", name, raw, int(raw in self.store.slot_of)
        ranges = self._bounds(parsed)
        best = None
        for name, bounds in ranges.items():
            rows = self.indexes[name].count(*bounds)
            if best is None or rows < best[3]:
                best = ("index range", name, bounds, rows)
        # With ORDER BY + LIMIT it is often cheaper to walk the sorted index
        # and stop early than to collect every match and sort it.
        if order_by in self.indexes and limit is not None:
            bounds = ranges.get(order_by, (None, None, True, True))
            others = [p for p in parsed if p[0] != order_by]
            available = self.indexes[order_by].count(*bounds)
            if not others or (best is None and available):
                return "ordered index", order_by, bounds, available
        # Tree steps are slower than reading arrays in order, so a very wide
        # range is read as a full scan.
        if best and best[3] <= total * 0.3:
            return best
        return "full scan", None, None, total

    def explain(self, *conditions, order_by=None, limit=None):
        kind, name, _, rows = self._plan(self._parse(conditions), order_by, limit)
        return {"plan": kind, "attribute": name, "rows_considered": rows}

    def _slots(self, parsed, order_by=None, descending=False, limit=None):
        kind, name, bounds, _ = self._plan(parsed, order_by, limit)
        cols = self.store.columns
        if kind == "primary key":
            slot = self.store.slot_of.get(bounds)
            source = [] if slot is None else [slot]
        elif kind == "full scan":
            source = self.store.slots()
        else:
            reverse = kind == "ordered index" and descending
            source = self.indexes[name].scan(*bounds, reverse=reverse)
        for cname, op, raw in parsed:
            if kind == "primary key" and cname == "parcel_id" and op == "=":
                continue
            source = _filter(source, cols[cname], OPS[op], raw)
        return source, kind == "ordered index"

    def find(self, *conditions, order_by=None, descending=False, limit=None, columns=None):
        """Return matching records. All conditions must be true."""
        if order_by is not None and order_by not in COLUMNS:
            raise KeyError(f"unknown attribute: {order_by}")
        if limit is not None and limit < 0:
            raise ValueError("limit must be zero or more")
        for name in columns or ():
            if name not in COLUMNS:
                raise KeyError(f"unknown attribute: {name}")
        slots, ordered = self._slots(self._parse(conditions), order_by, descending, limit)
        if order_by is not None and not ordered:
            col, names = self.store.columns[order_by], None
            if COLUMNS[order_by][0] == "cat":  # sort by text, not by code
                names = self.store.names[self.store.domain(order_by)]
            # Ties follow slot order (reversed when descending), the same as
            # the ordered index, so every plan returns the same rows.
            def key(slot):
                return (names[col[slot]] if names else col[slot]), slot
            if limit is not None:
                pick = heapq.nlargest if descending else heapq.nsmallest
                slots = pick(limit, slots, key=key)
            else:
                slots = sorted(slots, key=key, reverse=descending)
        if limit is not None:
            slots = islice(slots, limit)
        if columns is None:
            return [self.store.row(s) for s in slots]
        picked = [(n, self.store.columns[n]) for n in columns]
        return [{n: self.store.decode(n, c[s]) for n, c in picked} for s in slots]

    def count(self, *conditions):
        """Count matches. One indexed range is counted in O(log n)."""
        parsed = self._parse(conditions)
        if not parsed:
            return len(self)
        ranges = self._bounds(parsed)
        if len(ranges) == 1:
            (name, bounds), = ranges.items()
            if all(p[0] == name and p[1] != "!=" for p in parsed):
                return self.indexes[name].count(*bounds)
        return sum(1 for _ in self._slots(parsed)[0])

    # ---------- consistency ----------
    def check(self):
        """Compare every structure with the rows. Empty list = consistent."""
        problems = []
        live = sum(self.store.alive)
        if live != len(self.store.slot_of):
            problems.append("the primary key index has the wrong size")
        ids = self.store.columns["parcel_id"]
        for pid, slot in self.store.slot_of.items():
            if not self.store.alive[slot] or ids[slot] != pid:
                problems.append(f"primary key {pid} points to a wrong row")
        if live + len(self.store.free) != len(self.store.alive):
            problems.append("the free list has the wrong size")
        for name, index in self.indexes.items():
            problems += [f"{name}: {p}" for p in index.check()]
            if len(index) != live:
                problems.append(f"{name}: index has {len(index)} rows, table has {live}")
            if any(not self.store.alive[s] for s in index.scan()):
                problems.append(f"{name}: index contains a deleted row")
        expected = self._graph_from_rows()
        if expected.out != self.graph.out or expected.into != self.graph.into:
            problems.append("the route graph does not match the rows")
        return problems


def _filter(source, column, test, raw):
    return (s for s in source if test(column[s], raw))
