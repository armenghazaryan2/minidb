"""Measure MiniDB. Example: python benchmark.py --rows 1000000"""
import argparse
import json
import platform
import random
import resource
import statistics
import time
from datetime import date
from pathlib import Path

from minidb import MiniDB, analytics
from minidb.generator import generate_columns, hub_names


def rss_mb():
    """Memory in use now (Linux). Falls back to the peak elsewhere."""
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS"):
                return int(line.split()[1]) / 1024
    except OSError:
        pass
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def timed(function):
    start = time.perf_counter()
    result = function()
    return result, time.perf_counter() - start


def many(function, inputs):
    """Run once per input. Returns median and 99th percentile in ms."""
    times = sorted(timed(lambda x=x: function(x))[1] * 1000 for x in inputs)
    return {"runs": len(times), "median_ms": statistics.median(times),
            "p99_ms": times[min(len(times) - 1, int(len(times) * .99))]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=1_000_000)
    parser.add_argument("--changes", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", default="results/benchmark.json")
    args = parser.parse_args()
    if args.changes * 2 > args.rows:
        parser.error("--changes must be at most half of --rows")
    n, rng = args.rows, random.Random(1)
    out = {"rows": n, "python": platform.python_version(), "machine": platform.machine()}

    base = rss_mb()
    data, seconds = timed(lambda: generate_columns(n, args.seed))
    out["startup"] = {"generate_data_s": seconds}
    db = MiniDB()
    _, out["startup"]["load_and_index_s"] = timed(lambda: db.load(data, hub_names(300)))
    del data
    out["memory_mb"] = {"python_only": base, "with_database": rss_mb()}

    ids = [rng.randrange(1, n + 1) for _ in range(5000)]
    out["queries"] = {
        "get by parcel_id (hash)": many(db.get, ids),
        "customer_id = x (AVL)": many(
            lambda c: db.find(("customer_id", "=", c)), [rng.randrange(n // 20) for _ in range(1000)]),
        "count price range (AVL, O(log n))": many(
            lambda p: db.count(("price_amd", ">=", p), ("price_amd", "<", p + 500)),
            [rng.randrange(1000, 6000) for _ in range(1000)]),
        "one day + status filter": many(
            lambda d: db.find(("ship_date", "=", d), "status = lost"),
            [date(2025, 1 + i % 12, 1 + i % 28) for i in range(50)]),
        "top 10 by price (AVL, early stop)": many(
            lambda _: db.find(order_by="price_amd", descending=True, limit=10), range(500)),
        "median price (AVL)": many(lambda _: analytics.percentile(db, "price_amd", 50), range(1000)),
        "origin = x, full scan": many(
            lambda h: db.count(("origin", "=", f"HUB-{h:03d}")), range(10)),
    }

    # The same questions without an index, to show what the index gives.
    price = db.store.columns["price_amd"]
    customer = db.store.columns["customer_id"]
    out["without_index"] = {
        "customer_id = x (scan)": many(
            lambda c: [db.store.row(s) for s in range(n) if customer[s] == c], range(5)),
        "count price range (scan)": many(
            lambda p: sum(1 for v in price if p <= v < p + 500), range(1000, 6000, 1000)),
    }
    small = db.find(("ship_date", "=", date(2025, 6, 1)))
    out["example_day_rows"] = len(small)

    out["analytics_s"] = {
        "monthly revenue": timed(lambda: analytics.monthly_revenue(db))[1],
        "top customers": timed(lambda: analytics.top_customers(db))[1],
        "problem routes": timed(lambda: analytics.route_problems(db))[1],
    }
    prices, seconds = timed(lambda: analytics.route_prices(db))
    out["graph"] = {
        "hubs": len(db.graph.nodes()), "routes": db.graph.edge_count(),
        "route prices (scan) s": seconds,
        "fewest stops": many(lambda h: analytics.fewest_stops(db, "HUB-000", f"HUB-{h:03d}"), range(1, 200)),
        "cheapest route": many(
            lambda h: analytics.cheapest_route(db, "HUB-000", f"HUB-{h:03d}", prices), range(1, 200)),
        "pagerank": many(lambda _: db.graph.pagerank(), range(5)),
    }

    def new(i):
        return {"parcel_id": n + 1 + i, "origin": f"HUB-{rng.randrange(150):03d}",
                "destination": f"HUB-{rng.randrange(150, 300):03d}", "customer_id": rng.randrange(n // 20),
                "weight_kg": rng.uniform(.1, 30), "price_amd": rng.randrange(500, 9000),
                "ship_date": date(2026, 1 + i % 12, 1 + i % 28), "status": "created"}

    victims = rng.sample(range(1, n + 1), args.changes * 2)
    out["changes"] = {
        "insert": many(db.insert, [new(i) for i in range(args.changes)]),
        "update price": many(lambda p: db.update(p, price_amd=rng.randrange(500, 9000)),
                             victims[:args.changes]),
        "delete": many(db.delete, victims[args.changes:]),
    }
    problems, seconds = timed(db.check)
    out["consistency"] = {"check_s": seconds, "problems": len(problems), "rows_after": len(db)}
    out["memory_mb"]["peak"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024

    text = json.dumps(out, indent=2)
    Path(args.out).parent.mkdir(exist_ok=True)
    Path(args.out).write_text(text + "\n")
    print(text)
    if problems:
        raise SystemExit("consistency check failed: " + problems[0])


if __name__ == "__main__":
    main()
