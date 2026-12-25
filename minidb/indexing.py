"""AVL tree index stored in flat arrays.

Node number = row slot, so the tree does not copy keys: it reads them from the
column. Nodes are ordered by (key, slot), which makes equal keys easy. Every
node also knows the size of its subtree, so counting a range and finding a
percentile take O(log n) without visiting the rows.
"""
from array import array

NIL = -1


class AVLIndex:
    def __init__(self, column):
        self.key = column
        self.left = array("i")
        self.right = array("i")
        self.height = array("b")
        self.size = array("i")
        self.root = NIL

    def __len__(self):
        return self.size[self.root] if self.root != NIL else 0

    # ---------- building ----------
    def _grow(self, n):
        extra = n - len(self.left)
        if extra > 0:
            self.left.extend([NIL] * extra)
            self.right.extend([NIL] * extra)
            self.height.extend([0] * extra)
            self.size.extend([0] * extra)

    def build(self, slots):
        """Build a perfectly balanced tree: sort once, then link in O(n)."""
        slots = list(slots)
        self._grow(len(self.key))
        # Slots arrive in increasing order and sort() is stable, so ties
        # are already ordered by slot.
        slots.sort()
        slots.sort(key=self.key.__getitem__)
        left, right, height, size = self.left, self.right, self.height, self.size

        def link(lo, hi):
            if lo >= hi:
                return NIL
            mid = (lo + hi) // 2
            node = slots[mid]
            left[node] = a = link(lo, mid)
            right[node] = b = link(mid + 1, hi)
            ha = height[a] if a != NIL else 0
            hb = height[b] if b != NIL else 0
            height[node] = 1 + (ha if ha > hb else hb)
            size[node] = hi - lo
            return node

        self.root = link(0, len(slots))

    # ---------- balancing ----------
    def _update(self, n):
        a, b = self.left[n], self.right[n]
        ha = self.height[a] if a != NIL else 0
        hb = self.height[b] if b != NIL else 0
        self.height[n] = 1 + max(ha, hb)
        self.size[n] = 1 + (self.size[a] if a != NIL else 0) + (self.size[b] if b != NIL else 0)
        return ha - hb

    def _rotate_right(self, n):
        a = self.left[n]
        self.left[n] = self.right[a]
        self.right[a] = n
        self._update(n)
        self._update(a)
        return a

    def _rotate_left(self, n):
        b = self.right[n]
        self.right[n] = self.left[b]
        self.left[b] = n
        self._update(n)
        self._update(b)
        return b

    def _balance_of(self, n):
        a, b = self.left[n], self.right[n]
        return (self.height[a] if a != NIL else 0) - (self.height[b] if b != NIL else 0)

    def _rebalance(self, n):
        balance = self._update(n)
        if balance > 1:
            if self._balance_of(self.left[n]) < 0:
                self.left[n] = self._rotate_left(self.left[n])
            return self._rotate_right(n)
        if balance < -1:
            if self._balance_of(self.right[n]) > 0:
                self.right[n] = self._rotate_right(self.right[n])
            return self._rotate_left(n)
        return n

    def _repair(self, path, child):
        """Walk back to the root, reattaching and rebalancing each node."""
        for node, went_left in reversed(path):
            if went_left:
                self.left[node] = child
            else:
                self.right[node] = child
            child = self._rebalance(node)
        self.root = child

    # ---------- insert and delete ----------
    def insert(self, slot):
        self._grow(slot + 1)
        k = self.key[slot]
        path, node = [], self.root
        while node != NIL:
            nk = self.key[node]
            if node == slot:
                raise ValueError(f"slot {slot} is already in the index")
            go_left = k < nk or (k == nk and slot < node)
            path.append((node, go_left))
            node = self.left[node] if go_left else self.right[node]
        self.left[slot] = self.right[slot] = NIL
        self.height[slot] = self.size[slot] = 1
        self._repair(path, slot)

    def delete(self, slot):
        """Remove a slot. Call this before its key changes in the column."""
        k = self.key[slot]
        path, node = [], self.root
        while node != NIL and node != slot:
            nk = self.key[node]
            go_left = k < nk or (k == nk and slot < node)
            path.append((node, go_left))
            node = self.left[node] if go_left else self.right[node]
        if node == NIL:
            raise KeyError(f"slot {slot} is not in the index")
        a, b = self.left[slot], self.right[slot]
        if a == NIL or b == NIL:
            child = b if a == NIL else a
        else:
            # Put the next larger node (successor) in this position.
            sub, nxt = [], b
            while self.left[nxt] != NIL:
                sub.append((nxt, True))
                nxt = self.left[nxt]
            path.append((nxt, False))
            tail = self.right[nxt]
            self.left[nxt] = a
            self.right[nxt] = b
            path.extend(sub)
            child = tail
        self._repair(path, child)
        self.left[slot] = self.right[slot] = NIL
        self.height[slot] = self.size[slot] = 0

    # ---------- queries ----------
    def rank(self, key, inclusive=False):
        """How many keys are < key (or <= key when inclusive)."""
        total, node = 0, self.root
        while node != NIL:
            nk = self.key[node]
            if nk < key or (inclusive and nk == key):
                a = self.left[node]
                total += 1 + (self.size[a] if a != NIL else 0)
                node = self.right[node]
            else:
                node = self.left[node]
        return total

    def count(self, low=None, high=None, incl_low=True, incl_high=True):
        end = len(self) if high is None else self.rank(high, inclusive=incl_high)
        start = 0 if low is None else self.rank(low, inclusive=not incl_low)
        return max(0, end - start)

    def select(self, position):
        """Slot at a position in sorted order (0 = smallest key)."""
        if not 0 <= position < len(self):
            raise IndexError("position out of range")
        node = self.root
        while True:
            a = self.left[node]
            before = self.size[a] if a != NIL else 0
            if position < before:
                node = a
            elif position == before:
                return node
            else:
                position -= before + 1
                node = self.right[node]

    def scan(self, low=None, high=None, incl_low=True, incl_high=True, reverse=False):
        """Yield slots in key order. Lazy, so LIMIT queries stop early.

        Equal keys come out in increasing slot order when going up and in
        decreasing slot order when going down.
        """
        key = self.key
        first, second = (self.right, self.left) if reverse else (self.left, self.right)

        def below(k):
            return low is not None and (k < low or (not incl_low and k == low))

        def above(k):
            return high is not None and (k > high or (not incl_high and k == high))

        too_early, too_late = (above, below) if reverse else (below, above)
        stack, node = [], self.root
        while stack or node != NIL:
            while node != NIL:
                if too_early(key[node]):
                    node = second[node]
                else:
                    stack.append(node)
                    node = first[node]
            if not stack:
                return
            node = stack.pop()
            if too_late(key[node]):
                return
            yield node
            node = second[node]

    def check(self):
        """Return a list of problems (empty when the tree is correct)."""
        problems, stack, node = [], [], self.root
        previous, seen = None, 0
        while stack or node != NIL:
            while node != NIL:
                stack.append(node)
                node = self.left[node]
            node = stack.pop()
            seen += 1
            here = (self.key[node], node)
            if previous is not None and previous >= here:
                problems.append(f"order is wrong at slot {node}")
            previous = here
            a, b = self.left[node], self.right[node]
            ha = self.height[a] if a != NIL else 0
            hb = self.height[b] if b != NIL else 0
            if abs(ha - hb) > 1:
                problems.append(f"slot {node} is not balanced")
            if self.height[node] != 1 + max(ha, hb):
                problems.append(f"height is wrong at slot {node}")
            size = 1 + (self.size[a] if a != NIL else 0) + (self.size[b] if b != NIL else 0)
            if self.size[node] != size:
                problems.append(f"size is wrong at slot {node}")
            node = b
        if seen != len(self):
            problems.append("tree size does not match the visited nodes")
        return problems
