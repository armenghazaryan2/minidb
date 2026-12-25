import math
import random
from array import array

import pytest

from minidb.indexing import AVLIndex


def make(keys):
    index = AVLIndex(array("i", keys))
    index.build(range(len(keys)))
    return index


@pytest.mark.parametrize("n", [0, 1, 2, 3, 10, 257])
def test_build_is_sorted_and_balanced(n):
    rng = random.Random(n)
    keys = [rng.randrange(20) for _ in range(n)]
    index = make(keys)
    assert index.check() == []
    assert list(index.scan()) == sorted(range(n), key=lambda s: (keys[s], s))


@pytest.mark.parametrize("keys", [range(500), range(500, 0, -1), [7] * 500])
def test_worst_case_inserts_stay_balanced(keys):
    keys = list(keys)
    index = AVLIndex(array("i", keys))
    for slot in range(len(keys)):
        index.insert(slot)
    assert index.check() == []
    # An AVL tree is never higher than about 1.44 * log2(n + 2).
    assert index.height[index.root] <= 1.45 * math.log2(len(keys) + 2)


def test_random_changes_match_a_simple_model():
    rng = random.Random(1)
    keys = [rng.randrange(40) for _ in range(300)]
    index, inside = AVLIndex(array("i", keys)), set()
    for step in range(5000):
        slot = rng.randrange(300)
        if slot in inside:
            index.delete(slot)
            inside.discard(slot)
        else:
            index.insert(slot)
            inside.add(slot)
        if step % 100 == 0:
            assert index.check() == []
            assert list(index.scan()) == sorted(inside, key=lambda s: (keys[s], s))
    for slot in list(inside):
        index.delete(slot)
    assert len(index) == 0 and index.check() == []


def test_ranges_counts_and_select():
    rng = random.Random(2)
    keys = [rng.randrange(50) for _ in range(400)]
    index = make(keys)
    order = sorted(range(400), key=lambda s: (keys[s], s))
    assert [index.select(i) for i in range(400)] == order
    for _ in range(300):
        low = rng.choice([None, rng.randrange(-5, 55)])
        high = rng.choice([None, rng.randrange(-5, 55)])
        il, ih = rng.random() < .5, rng.random() < .5
        want = [s for s in order
                if (low is None or keys[s] > low or (il and keys[s] == low))
                and (high is None or keys[s] < high or (ih and keys[s] == high))]
        assert list(index.scan(low, high, il, ih)) == want
        assert list(index.scan(low, high, il, ih, reverse=True)) == want[::-1]
        assert index.count(low, high, il, ih) == len(want)


def test_wrong_use_raises_an_error():
    index = make([1, 2, 3])
    with pytest.raises(ValueError):
        index.insert(1)
    index.delete(1)
    with pytest.raises(KeyError):
        index.delete(1)
    with pytest.raises(IndexError):
        index.select(2)


def test_check_finds_damage():
    index = make([5, 6, 7, 8])
    index.key[index.root] = 100
    assert index.check()
