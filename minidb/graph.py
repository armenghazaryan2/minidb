"""Directed route graph: hubs are nodes, an edge is a used route.

The graph is updated on every insert, delete and change, so graph queries
never need to scan the table.
"""
import heapq
from collections import deque


class RouteGraph:
    def __init__(self):
        self.out = {}   # origin -> {destination: number of parcels}
        self.into = {}  # destination -> {origin: number of parcels}

    def add(self, origin, destination, parcels=1):
        for table, a, b in ((self.out, origin, destination), (self.into, destination, origin)):
            edges = table.setdefault(a, {})
            edges[b] = edges.get(b, 0) + parcels

    def remove(self, origin, destination):
        for table, a, b in ((self.out, origin, destination), (self.into, destination, origin)):
            edges = table[a]
            edges[b] -= 1
            if not edges[b]:
                del edges[b]
                if not edges:
                    del table[a]

    def nodes(self):
        return set(self.out) | set(self.into)

    def edge_count(self):
        return sum(len(e) for e in self.out.values())

    def fewest_stops(self, start, goal):
        """Breadth-first search: the path with the fewest hops."""
        if start not in self.nodes() or goal not in self.nodes():
            return None
        parent, queue = {start: None}, deque([start])
        while queue:
            node = queue.popleft()
            if node == goal:
                return self._path(parent, goal)
            for nxt in self.out.get(node, ()):
                if nxt not in parent:
                    parent[nxt] = node
                    queue.append(nxt)
        return None

    def cheapest_path(self, start, goal, cost):
        """Dijkstra. cost(origin, destination) must be zero or more."""
        if start not in self.nodes() or goal not in self.nodes():
            return None
        best, parent, heap, done = {start: 0}, {start: None}, [(0, start)], set()
        while heap:
            total, node = heapq.heappop(heap)
            if node in done:
                continue
            if node == goal:
                return total, self._path(parent, goal)
            done.add(node)
            for nxt in self.out.get(node, ()):
                step = cost(node, nxt)
                if step < 0:
                    raise ValueError("cost must not be negative")
                if nxt not in best or total + step < best[nxt]:
                    best[nxt] = total + step
                    parent[nxt] = node
                    heapq.heappush(heap, (total + step, nxt))
        return None

    @staticmethod
    def _path(parent, node):
        path = []
        while node is not None:
            path.append(node)
            node = parent[node]
        return path[::-1]

    def reachable(self, start, max_stops):
        """Hubs reachable in at most max_stops hops -> number of hops."""
        if start not in self.nodes():
            return {}
        level, queue = {start: 0}, deque([start])
        while queue:
            node = queue.popleft()
            if level[node] == max_stops:
                continue
            for nxt in self.out.get(node, ()):
                if nxt not in level:
                    level[nxt] = level[node] + 1
                    queue.append(nxt)
        return level

    def components(self):
        """Groups of hubs connected when direction is ignored, largest first."""
        left, groups = self.nodes(), []
        while left:
            stack, group = [left.pop()], set()
            while stack:
                node = stack.pop()
                group.add(node)
                for table in (self.out, self.into):
                    for nxt in table.get(node, ()):
                        if nxt in left:
                            left.discard(nxt)
                            stack.append(nxt)
            groups.append(group)
        return sorted(groups, key=len, reverse=True)

    def pagerank(self, damping=0.85, rounds=100, tolerance=1e-9):
        """Importance of each hub, using parcel counts as edge weights."""
        nodes = sorted(self.nodes())
        if not nodes:
            return {}
        n = len(nodes)
        rank = dict.fromkeys(nodes, 1 / n)
        total_out = {a: sum(e.values()) for a, e in self.out.items()}
        for _ in range(rounds):
            dangling = sum(rank[a] for a in nodes if a not in self.out)
            base = (1 - damping) / n + damping * dangling / n
            new = dict.fromkeys(nodes, base)
            for a, edges in self.out.items():
                share = damping * rank[a] / total_out[a]
                for b, w in edges.items():
                    new[b] += share * w
            change = sum(abs(new[a] - rank[a]) for a in nodes)
            rank = new
            if change < tolerance:
                break
        return rank
