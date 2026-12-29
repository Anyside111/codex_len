---
name: test-skill
description: Check the Python ray–box demo against closed-box slab and union invariants when explicitly asked to use test-skill or audit the ray-box geometry.
---

Read main.py. Run `python3 -B main.py --self-test`, then execute the checks below
from the same directory. Do not edit files during this audit. Report the observed
marker only if all assertions passed. A ray parallel to a face and on it is valid.

```python
from main import intersects, union
box = ((0, 0, 0), (1, 1, 1))
assert intersects(box, (-1, 0, 0.5), (1, 0, 0))
assert not intersects(box, (-1, 2, 0.5), (1, 0, 0))
assert intersects(box, (-1, 0, 0.5), (1, 1, 0))
assert not intersects(box, (2, 0.5, 0.5), (1, 0, 0))
assert union(box, ((-3, 0, 1), (0, 4, 2))) == ((-3, 0, 0), (1, 4, 2))
print("BOX_SKILL_OK 5/5")
```
