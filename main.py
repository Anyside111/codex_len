"""Closed axis-aligned boxes, ported from Ray_tracer_bull/box.cpp."""
import sys
import unittest


def intersects(box, origin, direction):
    """Slab method for a nonzero direction. Handle parallel axes explicitly."""
    lo, hi = box
    enter, leave = 0.0, float("inf")
    for lower, upper, x, delta in zip(lo, hi, origin, direction):
        if delta == 0:
            if x < lower or x > upper:
                return False
            continue
        a, b = (lower - x) / delta, (upper - x) / delta
        enter, leave = max(enter, min(a, b)), min(leave, max(a, b))
        if enter > leave:
            return False
    return True


def union(a, b):
    return (tuple(map(min, a[0], b[0])), tuple(map(max, a[1], b[1])))


def include_point(box, point):
    """Functional counterpart of Box::Include_Point."""
    return union(box, (point, point))


class BoxTests(unittest.TestCase):
    unit = ((0, 0, 0), (1, 1, 1))

    def test_hit_and_miss(self):
        self.assertTrue(intersects(self.unit, (2, .5, .5), (-1, 0, 0)))
        self.assertFalse(intersects(self.unit, (2, .5, .5), (1, 0, 0)))

    def test_parallel(self):
        self.assertTrue(intersects(self.unit, (-1, 0, 0), (1, 0, 0)))
        self.assertFalse(intersects(self.unit, (-1, -1, 0), (1, 0, 0)))

    def test_expand(self):
        self.assertEqual(include_point(self.unit, (-1, 2, 0)), ((-1, 0, 0), (1, 2, 1)))

    def test_inside(self):
        self.assertEqual(include_point(self.unit, (.2, .5, .7)), self.unit)

    def test_union(self):
        result = union(self.unit, ((-1, 2, 3), (0, 4, 5)))
        self.assertEqual(result, ((-1, 0, 0), (1, 4, 5)))


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        unittest.main(argv=[sys.argv[0], "-v"])
    else:
        from inspector.cli import main
        main()
