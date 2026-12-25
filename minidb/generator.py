"""Reproducible synthetic parcel data. The same seed gives the same rows.

Everything is made up: hubs, customers and prices do not describe a real
company. Hubs are placed on a map and mostly ship to nearby hubs, so the
route graph has real structure instead of being fully random.
"""
import math
import random

from .schema import STATUSES


def hub_names(n_hubs):
    return [f"HUB-{i:03d}" for i in range(n_hubs)]


def build_routes(n_hubs, routes_per_hub, rng):
    """Return a list of (origin, destination, distance) for allowed routes."""
    points = [(rng.random(), rng.random()) for _ in range(n_hubs)]
    routes = []
    for i, (x, y) in enumerate(points):
        near = sorted(
            (math.hypot(x - u, y - v), j)
            for j, (u, v) in enumerate(points) if j != i
        )
        chosen = near[:max(1, routes_per_hub - 1)]
        chosen.append(rng.choice(near))  # one random, often long, route
        for dist, j in sorted(set(chosen)):
            routes.append((i, j, dist))
    return routes


def generate_columns(n, seed=42, n_hubs=300, routes_per_hub=8, n_customers=None):
    """Generate n parcels as plain lists, one list per attribute."""
    if n < 0 or n_hubs < 2:
        raise ValueError("need n >= 0 and at least two hubs")
    rng = random.Random(seed)
    n_customers = n_customers or max(1, n // 20)
    routes = build_routes(n_hubs, routes_per_hub, rng)
    # Some routes are much busier than others.
    popularity = [rng.paretovariate(1.3) for _ in routes]
    picked = rng.choices(range(len(routes)), weights=popularity, k=n)
    statuses = rng.choices(range(len(STATUSES)), weights=(5, 12, 76, 6, 1), k=n)

    origin, destination, customer, weight, price, day = [], [], [], [], [], []
    for r in picked:
        o, d, dist = routes[r]
        kg = round(min(60.0, 0.1 + rng.lognormvariate(0.6, 0.9)), 2)
        origin.append(o)
        destination.append(d)
        weight.append(kg)
        price.append(int(500 + 350 * kg + 4000 * dist + rng.random() * 400) // 10 * 10)
        # Squaring a uniform number gives heavy customers and light customers.
        customer.append(int(n_customers * rng.random() ** 2))
        day.append(int(rng.random() * 1000))
    return {
        "parcel_id": list(range(1, n + 1)),
        "origin": origin,
        "destination": destination,
        "customer_id": customer,
        "weight_kg": weight,
        "price_amd": price,
        "ship_date": day,
        "status": statuses,
    }
