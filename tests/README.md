# Tests

Run against a real Home Assistant core (pytest-homeassistant-custom-component):

```
python3.14 -m venv venv
venv/bin/pip install -r requirements_test.txt
venv/bin/pytest
```

`requirements_test.txt` pins Home Assistant 2026.10, which needs Python 3.14. With Python
3.13: `pytest-homeassistant-custom-component` 0.13.205 (Home Assistant 2025.1), 0.13.254
(2025.6), 0.13.289 (2025.10) or 0.13.316 (2026.2), with `pycares<5` for the 2025 versions.
The CI runs the suite on all five; the three "Recreate entity IDs" tests are skipped on the
2025 versions, which do not have it, and the comparison with Home Assistant's circular mean
(`test_core.py`) on 2025.1.

| File | What it covers |
|---|---|
| `test_config.py` | YAML options: defaults, validation, `circular` values |
| `test_defaults.py` | the options given under `lowpass_dt:`, for every entry |
| `test_core.py` | Filter math: ZOH, circular mean, deadband |
| `test_parsing.py` | Source state parsing, output decimals |
| `test_entity.py` | The entity in Home Assistant: publishing, silence, marker, circular, total_increasing, restore |
| `test_range.py` | `min_source`, `max_source`, `over_range_source`: limited as by a template before the filter, unknown as a source unknown; patterns, meters, restarts |
| `test_patterns.py` | `patterns`: startup scan, dynamic creation, cleanup, recursion guard, reload |
| `test_entity_id.py` | entity_id never derived from the friendly name, on every asynchronous path |
| `test_device.py` | the link to the source's device and the name within it, on every asynchronous path; no creation loop |
| `test_no_loop.py` | the widest patterns (`*`), on every domain and on attributes: no creation loop, even with an entity_id made from the friendly name |
| `test_attributes.py` | an attribute or a sub-attribute as the source: value, unit, device and state class, angles (one test skipped on Home Assistant versions without the `wind_direction` device class) |
| `test_behavior.py` | the filter as a whole, in the normal regime (tau at least 10 source periods: first order, few writes, a natural curve redrawn by straight lines or splines) and when the source slows down beyond tau (a sound output); `-s` prints the measures |

Tests marked `xfail(strict=True)` state a goal the code does not reach yet, with the reason: when
it is reached, they fail as XPASS, and the marker is removed. Tests whose docstring starts with **BUG** or says **Known weakness / inconsistency** assert
the current, wrong behaviour, so that the suite passes today and documents it. Once a fix
lands, such a test fails: invert it into a test of the fixed behaviour.
