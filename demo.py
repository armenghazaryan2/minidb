"""A short tour of MiniDB. Example: python demo.py --rows 100000"""
import argparse

from minidb import MiniDB, analytics


def show(title, rows):
    print(f"\n== {title}")
    for row in rows if isinstance(rows, list) else [rows]:
        if isinstance(row, dict):
            row = "  ".join(f"{k}={v:.4f}" if isinstance(v, float) else f"{k}={v}" for k, v in row.items())
        print("  ", row)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=100_000)
    db = MiniDB.generate(parser.parse_args().rows)
    print(f"{len(db):,} parcels loaded")
    show("Exact search", db.find("parcel_id = 42"))
    show("Range + filter + sort", db.find(
        "ship_date >= 2025-06-01", "ship_date < 2025-07-01", "status = lost",
        order_by="price_amd", descending=True, limit=3))
    show("How the planner reads it", db.explain(
        "ship_date >= 2025-06-01", "ship_date < 2025-07-01", "status = lost"))
    show("Median and 99th percentile price",
         [analytics.percentile(db, "price_amd", p) for p in (50, 99)])
    show("Revenue per month (last 3)", analytics.monthly_revenue(db)[-3:])
    show("Best customers", analytics.top_customers(db, 3))
    show("Average price by status", analytics.group_average(db, "status", "price_amd"))
    show("Most important hubs (PageRank)", analytics.important_hubs(db, 3))
    show("Path with the fewest stops", " > ".join(analytics.fewest_stops(db, "HUB-000", "HUB-123") or ["none"]))
    show("Cheapest chain of routes", analytics.cheapest_route(db, "HUB-000", "HUB-123") or "none")
    db.update(42, status="returned", price_amd=9990)
    show("After an update", db.get(42))
    show("Consistency problems", db.check() or "none")


if __name__ == "__main__":
    main()
