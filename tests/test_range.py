"""min_source, max_source, over_range_source: the range accepted from the source, applied
before everything else (the filter, the silences, a meter's resets, the patterns)."""
import logging

import pytest
from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import mock_restore_cache_with_extra_data

from custom_components.lowpass_dt.config import build_cfg

from .conftest import setup_lowpass
from .test_defaults import entity
from .test_entity import ATTRS, OUT, SRC, clock, feed, jitter, recorded, registered, tick  # noqa: F401 (fixtures)
from .test_patterns import lowpass_ids, restart

UNKNOWN = {"over_range_source": "unknown"}
TEMP = {"min_source": -30, "max_source": 60}


def cfg(**options):
    return build_cfg(options, source=SRC)


# ------------------------------------------------------------------ options


@pytest.mark.parametrize("options, values", [
    ({}, {-1e9: -1e9, 1e9: 1e9}),
    (TEMP, {-127: -30, -30: -30, 0: 0, 60: 60, 85: 60}),
    ({"min_source": 0}, {-2: 0, 1e9: 1e9}),                          # one bound alone, 0 included
    ({"max_source": 0}, {-1e9: -1e9, 2: 0}),
    ({**TEMP, **UNKNOWN}, {-127: None, -30: -30, 60: 60, 85: None}),
    ({**TEMP, "over_range_source": " Limit "}, {85: 60}),
    ({**TEMP, "over_range_source": None}, {85: 60}),
    ({"min_source": "-30", "max_source": None}, {-127: -30, 85: 85}),
])
def test_range(options, values, caplog):
    c = cfg(**options)
    assert {v: c.in_range(v) for v in values} == values
    assert c.in_range(None) is None
    assert not caplog.text


@pytest.mark.parametrize("raw", ["high", True, float("nan"), float("inf")])
@pytest.mark.parametrize("key", ["min_source", "max_source"])
def test_invalid_bound_is_ignored_with_a_warning(key, raw, caplog):
    assert getattr(cfg(**{key: raw}), key) is None
    assert f"Invalid {key}=" in caplog.text


@pytest.mark.parametrize("low, high", [(60, -30), (5, 5)])
def test_min_not_below_max_both_ignored_with_a_warning(low, high, caplog):
    c = cfg(min_source=low, max_source=high)
    assert (c.min_source, c.max_source) == (None, None)
    assert caplog.text.count("Invalid min_source=") == 1


def test_invalid_over_range_source_is_limit_with_a_warning(caplog):
    assert cfg(**TEMP, over_range_source="ignore").in_range(85) == 60
    assert "Invalid over_range_source=" in caplog.text


@pytest.mark.parametrize("own, other", [({"min_source": 60}, {"max_source": -30}), ({"max_source": -30}, {"min_source": 60})])
@pytest.mark.parametrize("kind", ["sensors", "patterns"])
async def test_bounds_at_odds_between_an_entry_and_the_global_options(hass: HomeAssistant, caplog, own, other, kind):
    hass.states.async_set("sensor.a", "1", ATTRS)
    key = "source" if kind == "sensors" else "match"
    with caplog.at_level(logging.WARNING):
        await setup_lowpass(hass, **{kind: [{key: "sensor.a", **own}]}, **other)
    c = entity(hass, "sensor.lp_a").cfg
    assert (c.min_source, c.max_source) == (None, None)
    assert caplog.text.count("Invalid min_source=60 >= max_source=-30") == 1


async def test_options_for_every_entry(hass: HomeAssistant, caplog):
    for s in "ab":
        hass.states.async_set(f"sensor.{s}", "1", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": "sensor.a", "max_source": 50}], patterns=[{"match": "sensor.b"}], **TEMP, **UNKNOWN)
    got = {s: entity(hass, f"sensor.lp_{s}").cfg for s in "ab"}
    assert {s: (c.min_source, c.max_source, c.over_range_unknown) for s, c in got.items()} == {"a": (-30, 50, True), "b": (-30, 60, True)}
    assert "unknown key" not in caplog.text


# ------------------------------------------------------------------ in the filter

FAST = {"source": SRC, "tau": 60, "deadband": 0, "max_rate_dt": 0, "round": 3}


@pytest.mark.parametrize("bad", [85, -127])
async def test_limit_filters_the_bound(hass: HomeAssistant, clock, bad):
    """Exactly the output of a source limited beforehand (by a template)."""
    bound = min(max(bad, -30), 60)
    hass.states.async_set(SRC, "20", ATTRS)
    hass.states.async_set("sensor.ref", "20", ATTRS)
    await setup_lowpass(hass, sensors=[{**FAST, **TEMP}, {**FAST, "source": "sensor.ref"}])
    for k in range(1, 40):
        await clock.at(10 * k)
        x = 20 + jitter(k)
        hass.states.async_set(SRC, str(bad + jitter(k) if k > 20 else x), ATTRS)
        # (force_update: the bound repeated is still a value of the source)
        hass.states.async_set("sensor.ref", str(bound if k > 20 else x), ATTRS, force_update=True)
        await hass.async_block_till_done()
        assert hass.states.get(OUT).state == hass.states.get("sensor.lp_ref").state
    assert float(hass.states.get(OUT).state) == pytest.approx(bound, abs=4)


async def test_unknown_is_a_source_unknown(hass: HomeAssistant, clock):
    """Exactly the output of the same source, unknown instead of the values over the range:
    through single wrong values, then a long run of them (a silence), and the resume."""
    bad = lambda k: k in (12, 25) or 40 <= k < 80          # noqa: E731
    hass.states.async_set(SRC, "20", ATTRS)
    hass.states.async_set("sensor.ref", "20", ATTRS)
    await setup_lowpass(hass, sensors=[{**FAST, **TEMP, **UNKNOWN}, {**FAST, "source": "sensor.ref"}])
    got, ref = recorded(hass, OUT), recorded(hass, "sensor.lp_ref")
    for k in range(1, 100):
        await clock.at(tick(10 * k) + (0.2 if k % 2 else 0))
        x = 20 + k % 5
        hass.states.async_set(SRC, str(85 + jitter(k) if bad(k) else x), ATTRS)
        hass.states.async_set("sensor.ref", "unknown" if bad(k) else str(x), ATTRS)
        await hass.async_block_till_done()
    assert got == ref and len(got) > 50
    assert 20 <= min(map(float, got)) and max(map(float, got)) <= 24


@pytest.mark.parametrize("silence, shown", [("last", 20), ("unknown", "unknown")])
async def test_unknown_that_lasts_is_a_silence(hass: HomeAssistant, clock, registered, silence, shown):
    hass.states.async_set(SRC, "20", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60, "silence": silence, **TEMP, **UNKNOWN}])
    await feed(hass, clock, [(tick(10 * k), 20 + jitter(k)) for k in range(1, 20)])
    outs = await feed(hass, clock, [(200, 85)])
    assert float(outs[0]) == pytest.approx(20, abs=0.1)                       # one wrong value: no hole
    for t in range(210, 1500, 10):
        await feed(hass, clock, [(t, 85 + jitter(t / 10))])
    state = hass.states.get(OUT).state
    assert state == shown if shown == "unknown" else float(state) == pytest.approx(shown, abs=0.1)


@pytest.mark.parametrize("options, total", [({}, 0), ({"min_source": 1, **UNKNOWN}, 1000)])
async def test_meter_s_false_zero_is_no_reset(hass: HomeAssistant, clock, options, total):
    attrs = {"unit_of_measurement": "kWh", "state_class": "total_increasing"}
    hass.states.async_set(SRC, "1000", attrs)
    await setup_lowpass(hass, sensors=[{**FAST, **options}])
    outs = await feed(hass, clock, [(10, 1000.1), (20, 0)], attrs)
    assert float(outs[-1]) == pytest.approx(total, abs=1)


async def test_attribute_in_its_own_unit(hass: HomeAssistant):
    """The range is in the filtered value's unit: a brightness in %, not 0-255."""
    hass.states.async_set("light.a", "on", {"brightness": 255})
    await setup_lowpass(hass, sensors=[{"source": "light.a", "attribute": "brightness", "max_source": 80}])
    assert float(hass.states.get("sensor.lp_a_brightness").state) == 80


# ------------------------------------------------------------------ creation, restart


@pytest.mark.parametrize("at_start", [True, False])
@pytest.mark.parametrize("over", ["limit", "unknown"])
async def test_pattern_source_first_seen_over_the_range(hass: HomeAssistant, at_start, over):
    """unknown: as a source unknown, filtered from its first value in the range; its entity
    is still provided at a restart while over it."""
    if at_start:
        hass.states.async_set(SRC, "85", ATTRS)
    await setup_lowpass(hass, patterns=[{"match": "sensor.*", **TEMP, "over_range_source": over}])
    hass.states.async_set(SRC, "86", ATTRS)
    await hass.async_block_till_done()
    assert lowpass_ids(hass) == ([OUT] if over == "limit" else [])
    hass.states.async_set(SRC, "20", ATTRS)
    await hass.async_block_till_done()
    assert lowpass_ids(hass) == [OUT]
    hass.states.async_set(SRC, "85", ATTRS)
    await hass.async_block_till_done()
    for run in ("run 2", "run 3", "run 4"):
        await restart(hass, run)
        assert lowpass_ids(hass) == [OUT]
        assert float(hass.states.get(OUT).state) <= 60


@pytest.mark.parametrize("over, source, expected", [
    ("limit", "85", 60), ("limit", "unavailable", 60),
    ("unknown", "85", 20), ("unknown", "unavailable", 20), ("unknown", "20", 20),
])
async def test_range_set_after_a_wrong_value_was_filtered(hass: HomeAssistant, clock, registered, over, source, expected):
    """The option added because of a wrong value, then a restart: the wrong value saved, held
    until then, is no longer what the output goes to, nor what the downtime is weighted on."""
    t = dt_util.utcnow().timestamp()
    mock_restore_cache_with_extra_data(hass, [(State(OUT, "20.0", ATTRS), {
        "low_pass": {"y": 20.0, "t_prev": t - 5000, "x_prev": 85.0, "time_last_pub": t - 5000, "circular": None, "silence_shown": False},
        "ema_source": {"src_mean": 20.0, "src_var": 0.01, "t_sigma_start": t - 10000},
        "ema_dt_source": {"dt_mean": 10.0, "dt_m2": 101.0, "t_last_source": t - 5000},
        "ema_dt_output": {"dt_output_mean": 10.0, "dt_output_m2": 100.0, "decimals": 1},
    })])
    hass.states.async_set(SRC, source, ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60, **TEMP, "over_range_source": over}])
    writes = recorded(hass, OUT)
    await clock.run_until(5, 1000, step=5)
    assert float(hass.states.get(OUT).state) == pytest.approx(expected, abs=0.5)
    assert all(float(w) <= 60 for w in writes)


async def test_range_set_during_a_silence_shown_as_zero(hass: HomeAssistant, clock, registered):
    """The silence began on a value over the range set since: the same value at the restart is
    still that silence, 0 stays."""
    t = dt_util.utcnow().timestamp()
    mock_restore_cache_with_extra_data(hass, [(State(OUT, "0.0", ATTRS), {
        "low_pass": {"y": 0.0, "t_prev": t - 5, "x_prev": 0.0, "time_last_pub": t - 5, "circular": None, "silence_shown": True, "silence_source": 85.0},
        "ema_source": {"src_mean": 20.0, "src_var": 0.01, "t_sigma_start": t - 10000},
        "ema_dt_source": {"dt_mean": 10.0, "dt_m2": 101.0, "t_last_source": t - 5000},
        "ema_dt_output": {"dt_output_mean": 10.0, "dt_output_m2": 100.0, "decimals": 1},
    })])
    hass.states.async_set(SRC, "85", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60, "silence": "zero", **TEMP}])
    writes = recorded(hass, OUT)
    await clock.run_until(5, 600, step=5)
    assert writes == [] and hass.states.get(OUT).state == "0.0"
