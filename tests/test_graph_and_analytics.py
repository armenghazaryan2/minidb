from collections import Counter, defaultdict
from datetime import date

import pytest

from minidb import MiniDB, analytics
from minidb.graph import RouteGraph


@pytest.fixture(scope="module")
def db():
    return MiniDB.generate(5000, seed=11, n_hubs=30)


@pytest.fixture
def small():
    g = RouteGraph()
    for a, b in [(1, 2), (2, 3), (3, 4), (1, 4), (5, 6)]:
        g.add(a, b)
    return g


def test_paths(small):
    assert small.fewest_stops(1, 4) == [1, 4]
    assert small.fewest_stops(4, 1) is None and small.fewest_stops(1, 99) is None
    assert small.fewest_stops(1, 1) == [1]
    costs = {(1, 2): 1, (2, 3): 1, (3, 4): 1, (1, 4): 10, (5, 6): 1}
    assert small.cheapest_path(1, 4, lambda a, b: costs[a, b]) == (3, [1, 2, 3, 4])
    with pytest.raises(ValueError):
        small.cheapest_path(1, 4, lambda a, b: -1)


def test_reachable_components_and_removal(small):
    assert small.reachable(1, 1) == {1: 0, 2: 1, 4: 1}
    assert small.components() == [{1, 2, 3, 4}, {5, 6}]
    small.remove(5, 6)
    assert small.nodes() == {1, 2, 3, 4} and small.edge_count() == 4


def test_pagerank(small):
    rank = small.pagerank()
    assert sum(rank.values()) == pytest.approx(1)
    assert rank[4] == max(rank.values())
    ring = RouteGraph()
    for a in range(5):
        ring.add(a, (a + 1) % 5)
    assert all(v == pytest.approx(.2) for v in ring.pagerank().values())


def test_analytics_match_brute_force(db):
    rows = db.find()
    good = [r for r in rows if r["status"] not in ("returned", "lost")]
    months = Counter()
    for r in good:
        months[r["ship_date"].strftime("%Y-%m")] += r["price_amd"]
    assert {m["month"]: m["revenue_amd"] for m in analytics.monthly_revenue(db)} == months

    spent = Counter()
    for r in rows:
        spent[r["customer_id"]] += r["price_amd"]
    top = analytics.top_customers(db, 5)
    assert [t["spent_amd"] for t in top] == sorted(spent.values(), reverse=True)[:5]

    groups = defaultdict(list)
    for r in rows:
        groups[r["status"]].append(r["price_amd"])
    averages = analytics.group_average(db, "status", "price_amd")
    assert averages == {s: pytest.approx(sum(v) / len(v)) for s, v in groups.items()}

    prices = sorted(r["price_amd"] for r in rows)
    assert analytics.percentile(db, "price_amd", 50) == prices[2500]
    assert analytics.percentile(db, "price_amd", 100) == prices[-1]
    assert isinstance(analytics.percentile(db, "ship_date", 50), date)

    worst = analytics.route_problems(db, top=3, min_parcels=20)
    assert worst[0]["problem_rate"] >= worst[-1]["problem_rate"]


def test_routes_exist_in_the_data(db):
    best = analytics.cheapest_route(db, "HUB-000", "HUB-020")
    if best:
        for a, b in zip(best["path"], best["path"][1:]):
            assert db.find(("origin", "=", a), ("destination", "=", b), limit=1)
        assert len(analytics.fewest_stops(db, "HUB-000", "HUB-020")) <= len(best["path"])
    with pytest.raises(KeyError):
        analytics.fewest_stops(db, "HUB-000", "MOON")
