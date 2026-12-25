import random
from datetime import date

import pytest

from minidb import MiniDB
from minidb.query_engine import OPS

N = 3000


@pytest.fixture
def db():
    return MiniDB.generate(N, seed=7, n_hubs=40)


def record(pid, **changes):
    base = {"parcel_id": pid, "origin": "HUB-001", "destination": "HUB-002",
            "customer_id": 5, "weight_kg": 1.5, "price_amd": 1200,
            "ship_date": date(2025, 5, 1), "status": "created"}
    return {**base, **changes}


def test_same_seed_gives_same_data():
    a, b, c = (MiniDB.generate(500, seed=s) for s in (3, 3, 4))
    assert a.store.columns == b.store.columns
    assert a.store.columns != c.store.columns


def test_insert_update_delete(db):
    db.insert(record(999_999, origin="HUB-NEW"))
    assert db.get(999_999)["origin"] == "HUB-NEW"
    db.update(999_999, price_amd=77_777, status="lost", origin="HUB-003")
    assert db.find("price_amd = 77777")[0]["status"] == "lost"
    assert db.check() == []
    assert db.delete(999_999)["price_amd"] == 77_777
    assert db.get(999_999) is None and len(db) == N
    assert db.check() == []


@pytest.mark.parametrize("bad", [
    {"price_amd": -1}, {"price_amd": 1.5}, {"price_amd": True}, {"weight_kg": float("nan")},
    {"weight_kg": 0}, {"status": "eaten"}, {"ship_date": "2025-13-01"}, {"origin": ""},
    {"destination": "HUB-001"}, {"parcel_id": 1}, {"customer_id": 2**31},
])
def test_bad_insert_changes_nothing(db, bad):
    hubs = list(db.store.names["hub"])
    with pytest.raises(ValueError):
        db.insert({**record(999_999, origin="HUB-001"), **bad})
    assert len(db) == N and db.store.names["hub"] == hubs and db.check() == []


def test_bad_update_changes_nothing(db):
    before = db.get(10)
    for bad in ({"price_amd": 5, "status": "eaten"}, {"destination": before["origin"]},
                {"parcel_id": 4}):
        with pytest.raises(ValueError):
            db.update(10, **bad)
    with pytest.raises(KeyError):
        db.update(10, colour="red")
    with pytest.raises(KeyError):
        db.update(10**9, price_amd=5)
    assert db.get(10) == before and db.check() == []


def test_many_random_changes_stay_consistent(db):
    rng = random.Random(0)
    model = {pid: db.get(pid) for pid in range(1, N + 1)}
    new_id = N + 1
    for step in range(4000):
        action = rng.random()
        if action < .35 or not model:
            row = record(new_id, price_amd=rng.randrange(9000), customer_id=rng.randrange(50),
                         weight_kg=rng.uniform(.1, 20), origin=f"HUB-{rng.randrange(3, 60):03d}",
                         ship_date=date(2024, rng.randrange(1, 13), 3))
            db.insert(row)
            model[new_id] = row
            new_id += 1
        else:
            pid = rng.choice(list(model)) if step % 10 == 0 else next(iter(model))
            if action < .7:
                assert db.delete(pid) == model.pop(pid)
            else:
                change = {"price_amd": rng.randrange(9000), "status": "returned"}
                db.update(pid, **change)
                model[pid].update(change)
        if step % 500 == 0:
            assert db.check() == []
    assert db.check() == []
    assert {r["parcel_id"]: r for r in db.find()} == model


def test_find_matches_brute_force(db):
    rng = random.Random(5)
    rows = db.find()
    plans = set()
    for _ in range(400):
        conditions = []
        for name in rng.sample(["price_amd", "weight_kg", "ship_date", "status", "origin",
                                "customer_id", "parcel_id"], rng.randrange(0, 4)):
            op = rng.choice(["=", "!="] if name in ("status", "origin") else list(OPS))
            conditions.append((name, op, rng.choice(rows)[name]))
        order = rng.choice([None, "price_amd", "status", "weight_kg", "parcel_id"])
        down, limit = rng.random() < .5, rng.choice([None, 0, 7])
        want = [r for r in rows if all(OPS[o](r[n], v) for n, o, v in conditions)]
        plans.add(db.explain(*conditions, order_by=order, limit=limit)["plan"])
        got = db.find(*conditions, order_by=order, descending=down, limit=limit)
        assert db.count(*conditions) == len(want)
        if order:  # rows are in slot order, so sorting them is a full check
            want.sort(key=lambda r: (r[order], r["parcel_id"]), reverse=down)
            assert got == want[:limit]
        else:
            assert len(got) == (len(want) if limit is None else min(limit, len(want)))
            assert all(r in want for r in got[:20])
    assert plans == {"primary key", "index range", "ordered index", "full scan"}


def test_text_conditions(db):
    a = db.find("price_amd >= 3000", "ship_date < 2025-01-01", "status = 'delivered'")
    b = db.find(("price_amd", ">=", 3000), ("ship_date", "<", date(2025, 1, 1)),
                ("status", "=", "delivered"))
    assert a and a == b
    assert db.find("origin = NOWHERE") == []
    for bad in ("price_amd", "price_amd ~ 4", "origin > HUB-001"):
        with pytest.raises(ValueError):
            db.find(bad)
    with pytest.raises(KeyError):
        db.find("colour = red")


def test_planner_uses_the_smaller_range(db):
    row = db.get(1)
    plan = db.explain(("customer_id", "=", row["customer_id"]), ("price_amd", ">", 0))
    assert plan["plan"] == "index range" and plan["attribute"] == "customer_id"


def test_check_finds_damage(db):
    db.store.columns["price_amd"][0] += 100_000
    db.graph.add(0, 1)
    problems = " ".join(db.check())
    assert "price_amd" in problems and "graph" in problems


def test_empty_database():
    db = MiniDB()
    assert db.find() == [] and db.count("price_amd > 5") == 0 and db.check() == []
    db.insert(record(1))
    db.delete(1)
    assert len(db) == 0 and db.check() == []
