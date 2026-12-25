"""Business questions answered from the database."""
from collections import defaultdict

from .schema import COLUMNS, STATUSES, day_to_date


def percentile(db, attribute, p):
    """Exact percentile (nearest rank) from an index, in O(log n)."""
    if attribute not in db.indexes:
        raise ValueError(f"{attribute} has no index")
    if not 0 <= p <= 100:
        raise ValueError("p must be between 0 and 100")
    index = db.indexes[attribute]
    if not len(index):
        return None
    slot = index.select(min(len(index) - 1, int(p / 100 * len(index))))
    return db.store.decode(attribute, index.key[slot])


def monthly_revenue(db):
    """Parcels and revenue per month, without returned and lost parcels."""
    cols = db.store.columns
    price, day, status = cols["price_amd"], cols["ship_date"], cols["status"]
    skip = {STATUSES.index("returned"), STATUSES.index("lost")}
    per_day = defaultdict(lambda: [0, 0])
    for s in db.store.slots():
        if status[s] not in skip:
            cell = per_day[day[s]]
            cell[0] += 1
            cell[1] += price[s]
    months = defaultdict(lambda: [0, 0])
    for d, (n, money) in per_day.items():
        cell = months[day_to_date(d).strftime("%Y-%m")]
        cell[0] += n
        cell[1] += money
    return [{"month": m, "parcels": n, "revenue_amd": r} for m, (n, r) in sorted(months.items())]


def route_problems(db, top=10, min_parcels=100):
    """Routes with the highest share of returned or lost parcels."""
    cols = db.store.columns
    o, d, status = cols["origin"], cols["destination"], cols["status"]
    bad = {STATUSES.index("returned"), STATUSES.index("lost")}
    totals = defaultdict(lambda: [0, 0])
    for s in db.store.slots():
        cell = totals[o[s], d[s]]
        cell[0] += 1
        cell[1] += status[s] in bad
    hubs = db.store.names["hub"]
    rows = [{"origin": hubs[a], "destination": hubs[b], "parcels": n, "problem_rate": k / n}
            for (a, b), (n, k) in totals.items() if n >= min_parcels]
    rows.sort(key=lambda r: (-r["problem_rate"], r["origin"], r["destination"]))
    return rows[:top]


def top_customers(db, top=10):
    cols = db.store.columns
    customer, price = cols["customer_id"], cols["price_amd"]
    spent, parcels = defaultdict(int), defaultdict(int)
    for s in db.store.slots():
        spent[customer[s]] += price[s]
        parcels[customer[s]] += 1
    best = sorted(spent, key=lambda c: (-spent[c], c))[:top]
    return [{"customer_id": c, "parcels": parcels[c], "spent_amd": spent[c]} for c in best]


def group_average(db, group_by, value):
    """Average of a numeric attribute for each category."""
    if COLUMNS.get(group_by, ("",))[0] != "cat":
        raise ValueError("group_by must be a category attribute")
    if COLUMNS.get(value, ("",))[0] not in ("int", "float"):
        raise ValueError("value must be a numeric attribute")
    g, v = db.store.columns[group_by], db.store.columns[value]
    cells = defaultdict(lambda: [0, 0.0])
    for s in db.store.slots():
        cell = cells[g[s]]
        cell[0] += 1
        cell[1] += v[s]
    return {db.store.decode(group_by, c): total / n for c, (n, total) in sorted(cells.items())}


# ---------- graph questions ----------
def _hub(db, name):
    code = db.store.codes["hub"].get(name)
    if code is None:
        raise KeyError(f"unknown hub: {name}")
    return code


def fewest_stops(db, origin, destination):
    path = db.graph.fewest_stops(_hub(db, origin), _hub(db, destination))
    return path and [db.store.names["hub"][n] for n in path]


def route_prices(db):
    """Average price of every direct route (one full scan)."""
    cols = db.store.columns
    o, d, price = cols["origin"], cols["destination"], cols["price_amd"]
    cells = {}
    for s in db.store.slots():
        cell = cells.setdefault((o[s], d[s]), [0, 0])
        cell[0] += 1
        cell[1] += price[s]
    return {route: total / n for route, (n, total) in cells.items()}


def cheapest_route(db, origin, destination, prices=None):
    """Chain of routes with the lowest total average price."""
    prices = prices or route_prices(db)
    found = db.graph.cheapest_path(_hub(db, origin), _hub(db, destination),
                                   lambda a, b: prices[a, b])
    if found is None:
        return None
    total, path = found
    return {"price_amd": round(total), "path": [db.store.names["hub"][n] for n in path]}


def important_hubs(db, top=10):
    ranks = db.graph.pagerank()
    best = sorted(ranks, key=lambda n: (-ranks[n], n))[:top]
    return [{"hub": db.store.names["hub"][n], "pagerank": ranks[n]} for n in best]
