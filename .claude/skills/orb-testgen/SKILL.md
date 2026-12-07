---
name: orb-testgen
description: Use when adding or changing code in FCC's Orb (src/free_claude_code/application/orb, api/orb_routes.py, api/orb_static) or in JARVIS, when the owner's live test found a bug, when a test fails and you must decide if the test or the code is wrong, or when asked for more, generated or stress tests.
---

# Tests for the Orb and JARVIS

## Overview
Three patterns cover this system; each has a working example to copy. Every new test must be
**proven to fail on the old code** before it counts as a regression test.

| Pattern | Use for | Example |
|---|---|---|
| Seeded generated properties | parsers, guards, splitters, names, filters | `tests/application/orb/test_generated_properties.py`, JARVIS `tests/test_v3102_generated.py` |
| Discovered security matrix | every route / endpoint x every unwelcome caller | `tests/api/test_orb_routes_generated.py`, the Library matrix in JARVIS's generated tests |
| Stress | threads, several processes, huge inputs, crafted inputs | `tests/application/orb/test_stress.py`, JARVIS `tests/test_v3102_stress.py` |

## Seeded generated properties
No hypothesis is installed (do not add it): generate inputs with `random.Random(seed)`, one test
per seed, so a failure names the case to replay.
```python
def _cases(name: str, count: int) -> list[Any]:
    base = sum(ord(c) for c in name) * 7919
    return [pytest.param(base + i, id=f"{name}-{i}") for i in range(count)]

@pytest.mark.parametrize("seed", _cases("offload", 700))
def test_every_obsidian_save_fits_and_keeps_every_character(seed: int) -> None:
    r = random.Random(seed)
    text, limit = _document(r), r.choice([500, 14_000])
    parts = split_for_offload(text, limit)
    assert all(0 < len(p) <= limit for p in parts)                       # JARVIS accepts each
    assert "".join("".join(parts).split()) == "".join(text.split())     # nothing lost
```
State what must hold for EVERY input (fits, nothing lost, never invented, never crashes, subset in
order), not one expected output. Include garbage inputs: the property is then "never raises".

## When a generated test fails
Replay the exact seed (import the test module, rebuild the input) and print it. Then decide:
- **The code is wrong** (a 500 for a long file name, a race): fix the code, keep the test.
- **The test assumed too much** (the loop detector ignores sentences under 25 characters by design;
  the search guard allows only 3 local stores): fix the generator, and add one line asserting the
  designed behaviour so the reason is written down.
Never weaken an assertion just to get green.

## Security matrix
Discover the endpoints from the app (FastAPI wraps included routers: walk `route.original_router.routes`)
so a route added later is covered automatically. Add a guard test that the discovery found something;
an empty parametrize silently skips. For each route: another computer -> never 2xx; a cross-origin
page -> never 2xx for changes; JARVIS without the owner token -> never 2xx on `require_owner` routes;
and every route's source calls `require_loopback_admin(` or `require_owner(`.

## Stress
Real threads (8-16) and real processes (`subprocess.Popen` x 8 with a shared start time) for anything
that saves or creates shared state; crafted inputs against every regex (`"<tool_call>" * 50_000`) with a
time limit; 5 MB inputs. Under load, collect every status code and assert none is 500.

## Prove it fails on the old code
```bash
OLD="$(mktemp -d)" && git archive HEAD | tar -x -C "$OLD" && cp tests/test_new.py "$OLD/tests/" && (cd "$OLD" && python -m pytest -q tests/test_new.py)
```
It must fail there and pass on your change. (FCC: same with `git stash` around the source change.)

## Running
- FCC (Python 3.14, uv): `./scripts/ci.sh --skip playwright` (ruff format + check, ty, pytest -n auto).
  Rules: no `from __future__ import annotations` in FCC; ruff PERF rules (use comprehensions); ty types.
  Helpers: `FakeLmStudio`, `make_brain`, `StrictMemory` (JARVIS's real 15K note rule) in
  `tests/application/orb/test_orb.py`; `app_with_fake_brain`, `local_client` in `tests/api/test_orb_routes.py`.
- JARVIS (Python 3.12, a venv as in the `orb-doctor` skill): `python -m pytest -q -p no:cacheprovider tests`
  (`xvfb-run -a` for the Tk tests; `QT_QPA_PLATFORM=offscreen` for `tests/test_v380_companion.py`).
- End to end: the `orb-sim` skill; whole system: the `orb-doctor` skill.
