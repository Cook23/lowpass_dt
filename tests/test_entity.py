"""The filtered entity inside a real Home Assistant core, with a controlled clock."""
import math
import threading
from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
    mock_restore_cache_with_extra_data,
)

from custom_components.lowpass_dt.injector import TauInjector

from .conftest import setup_lowpass

SRC = "sensor.src"
OUT = "sensor.lp_src"
ATTRS = {"unit_of_measurement": "W", "state_class": "measurement", "friendly_name": "Src"}


class Clock:
    """Moves the frozen clock and fires the timers that became due."""

    def __init__(self, hass, freezer):
        self.hass, self.freezer = hass, freezer
        self.t0 = dt_util.utcnow()

    async def at(self, seconds):
        now = self.t0 + timedelta(seconds=seconds)
        self.freezer.move_to(now)
        async_fire_time_changed(self.hass, now)
        await self.hass.async_block_till_done()

    async def run_until(self, start, end, step=1.0):
        t = start
        while t <= end:
            await self.at(t)
            t += step


@pytest.fixture
def clock(hass, freezer):
    return Clock(hass, freezer)


@pytest.fixture
def registered(hass):
    """The filtered entity as it is after the first restart: already in the entity
    registry under its final entity_id."""
    er.async_get(hass).async_get_or_create("sensor", "lowpass_dt", "lowpass_dt::lp_src", suggested_object_id="lp_src")


def tick(t):
    """A real sensor never reports exactly on time: a perfectly regular clock (σ = 0) would
    make each value a few hundredths of a second late a silence."""
    return t + (0.2 if t % 2 else -0.2)


def jitter(t):
    """A real sensor never repeats exactly: Home Assistant drops a state equal to the
    previous one (no state_changed event), which lowpass_dt would take for a silence."""
    return 0.001 if int(t) % 2 else -0.001


async def feed(hass, clock, samples, attrs=ATTRS):
    """samples: list of (t, value). Returns the output state after each sample."""
    out = []
    for t, x in samples:
        await clock.at(t)
        hass.states.async_set(SRC, str(x), attrs)
        await hass.async_block_till_done()
        out.append(hass.states.get(OUT).state)
    return out


def recorded(hass, entity_id):
    """Collect every state written for entity_id (what the Recorder would store)."""
    states = []

    @callback      # (else run in worker threads: the events in any order)
    def _listener(event):
        if event.data["entity_id"] == entity_id and event.data["new_state"] is not None:
            states.append(event.data["new_state"].state)

    hass.bus.async_listen("state_changed", _listener)
    return states


# ------------------------------------------------------------------ creation


async def test_entity_created_with_source_attributes(hass: HomeAssistant, clock):
    hass.states.async_set(SRC, "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 10}])
    st = hass.states.get(OUT)
    assert st is not None
    assert st.state == "10.0"
    assert st.attributes["unit_of_measurement"] == "W"
    assert st.attributes["state_class"] == "measurement"
    assert st.attributes["friendly_name"] == "Src (Filtered)"
    assert st.attributes["source"] == SRC


def source_on_device(hass, original_name, name=None):
    """sensor.src, an entity of the device Météo-France, named by its integration apart from
    the device (has_entity_name), or not; renamed by the user (name), or not."""
    from homeassistant.helpers import device_registry as dr
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain="demo")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("demo", "d")}, name="Météo-France")
    reg = er.async_get(hass)
    reg.async_get_or_create(
        "sensor", "demo", "p", suggested_object_id="src", device_id=device.id,
        has_entity_name=True, original_name=original_name,
    )
    if name:
        reg.async_update_entity(SRC, name=name)


@pytest.mark.parametrize(
    "original_name, name, friendly, expected",
    [
        ("Pression atmosphérique", None, "Météo-France Pression atmosphérique", "Météo-France Pression atmosphérique (Filtered)"),
        ("Pression atmosphérique", "Pression", "Météo-France Pression", "Météo-France Pression (Filtered)"),   # renamed by the user
        (None, None, "Météo-France", "Météo-France (Filtered)"),                                               # the device's main entity
    ],
)
async def test_filtered_entity_on_its_source_s_device(hass: HomeAssistant, clock, original_name, name, friendly, expected):
    """The filtered entity is linked to its source's device, as Home Assistant's own helpers
    link theirs, and named within it: Home Assistant puts the device's name in front."""
    source_on_device(hass, original_name, name)
    hass.states.async_set(SRC, "1013", {**ATTRS, "friendly_name": friendly})
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60}])
    reg = er.async_get(hass)
    out = reg.async_get(OUT)
    assert out.device_id == reg.async_get(SRC).device_id
    assert out.has_entity_name is True
    assert hass.states.get(OUT).attributes["friendly_name"] == expected


async def test_name_option_within_the_source_s_device(hass: HomeAssistant, clock):
    """name: is the entity's own name within the device, as Home Assistant names any entity
    of a device: the device's name in front."""
    source_on_device(hass, "Pression atmosphérique")
    hass.states.async_set(SRC, "1013", {**ATTRS, "friendly_name": "Météo-France Pression atmosphérique"})
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60, "name": "Pression lissée"}])
    assert hass.states.get("sensor.pression_lissee").attributes["friendly_name"] == "Météo-France Pression lissée"


async def test_source_without_a_device_is_named_as_before(hass: HomeAssistant, clock):
    hass.states.async_set(SRC, "10", ATTRS | {"friendly_name": "Src"})
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60}])
    assert er.async_get(hass).async_get(OUT).device_id is None
    assert hass.states.get(OUT).attributes["friendly_name"] == "Src (Filtered)"


async def test_name_follows_a_renamed_source(hass: HomeAssistant, clock):
    source_on_device(hass, "Pression atmosphérique")
    hass.states.async_set(SRC, "1013", {**ATTRS, "friendly_name": "Météo-France Pression atmosphérique"})
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60}])
    er.async_get(hass).async_update_entity(SRC, name="Pression au sol")
    await feed(hass, clock, [(10, 1013.2)], {**ATTRS, "friendly_name": "Météo-France Pression au sol"})
    assert hass.states.get(OUT).attributes["friendly_name"] == "Météo-France Pression au sol (Filtered)"


def test_own_name_from_home_assistant_s_entity_name():
    """Home Assistant 2026.11: the registry entry's entity_name, its own name without the
    device's (the user's name, else the integration's less the device's prefix)."""
    from types import SimpleNamespace

    from custom_components.lowpass_dt.config import entry_own_name

    assert entry_own_name(SimpleNamespace(entity_name="Pression atmosphérique"), "Météo-France Pression atmosphérique") == "Pression atmosphérique"
    assert entry_own_name(SimpleNamespace(entity_name=""), "Météo-France") == "Météo-France"
    assert entry_own_name(None, "Salon") == "Salon"


async def test_name_option_sets_entity_id(hass: HomeAssistant, clock):
    hass.states.async_set(SRC, "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "name": "Power smooth"}])
    assert hass.states.get("sensor.power_smooth") is not None


async def test_unknown_key_is_reported(hass: HomeAssistant, caplog):
    hass.states.async_set(SRC, "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tua": 10}])
    assert "unknown key 'tua'" in caplog.text


async def test_debug_attributes(hass: HomeAssistant, clock):
    hass.states.async_set(SRC, "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 10, "debug": True, "max_rate_dt": 1, "deadband": 0.01}])
    await feed(hass, clock, [(10, 12), (20, 14)])
    attrs = hass.states.get(OUT).attributes
    assert attrs["source"] == SRC
    assert attrs["tau_filter"] == 10
    assert set(attrs["deadband"]) >= {"deadband", "deadband_filtered_mean", "deadband_filtered_sigma"}
    assert set(attrs["dt_output"]) == {"dt_output", "dt_output_mean", "dt_output_sigma"}
    assert attrs["source_dt"]["silent"] is False          # the injector's silence state


async def test_friendly_name_follows_a_renamed_source(hass: HomeAssistant, clock):
    """Renaming the source (its friendly name) renames the filtered entity at once, not only
    after a restart; the source's values alone never cause a write."""
    hass.states.async_set(SRC, "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60, "deadband": 5}])
    writes = recorded(hass, OUT)
    await feed(hass, clock, [(t, 10 + jitter(t)) for t in range(10, 60, 10)])
    assert writes == []                                    # values under the deadband
    await feed(hass, clock, [(70, 10.001)], {**ATTRS, "friendly_name": "Kitchen"})
    assert hass.states.get(OUT).attributes["friendly_name"] == "Kitchen (Filtered)"
    await feed(hass, clock, [(80, 10.002)], {**ATTRS, "friendly_name": "Kitchen oven"})
    assert hass.states.get(OUT).attributes["friendly_name"] == "Kitchen oven (Filtered)"
    n = len(writes)
    await feed(hass, clock, [(t, 10 + jitter(t)) for t in range(90, 140, 10)], {**ATTRS, "friendly_name": "Kitchen oven"})
    assert len(writes) == n                                # same name: no write


# ------------------------------------------------------------------ filtering and publishing


async def test_filter_follows_a_step(hass: HomeAssistant, clock):
    hass.states.async_set(SRC, "0", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 30, "deadband": 0.01, "max_rate_dt": 1}])
    await feed(hass, clock, [(t, 0 if t == 0 else 100 + jitter(t // 5)) for t in range(0, 300, 5)])
    y = float(hass.states.get(OUT).state)
    assert 95 < y <= 100


async def test_fixed_deadband_suppresses_small_changes(hass: HomeAssistant, clock):
    hass.states.async_set(SRC, "20", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60, "deadband": 1.0, "max_rate_dt": 0.5}])
    # (warm-up: a new entity learns the source's rhythm from its first intervals, and may
    # take one of the first late values for a silence)
    await feed(hass, clock, [(tick(t), 20 + (0.2 if t % 2 else -0.2)) for t in range(1, 20)])
    writes = recorded(hass, OUT)
    await feed(hass, clock, [(tick(t), 20 + (0.2 if t % 2 else -0.2)) for t in range(20, 80)])
    assert writes == []       # noise of ±0.2 under a 1.0 deadband: nothing written


async def test_integral_term_writes_a_lasting_error_under_the_deadband(hass: HomeAssistant, clock):
    """No static error: a step smaller than the deadband, then the source holding still, is
    written in the end by the integral term (err × time since the last write / tau) — once,
    not again and again."""
    hass.states.async_set(SRC, "20", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 20, "deadband": 1.0, "max_rate_dt": 0.5}])
    await feed(hass, clock, [(tick(t), 20 + jitter(t)) for t in range(1, 30)])
    writes = recorded(hass, OUT)
    await feed(hass, clock, [(tick(t), 20.5 + jitter(t)) for t in range(30, 330)])   # +0.5: under the deadband
    assert 1 <= len(writes) <= 3
    assert float(hass.states.get(OUT).state) == pytest.approx(20.5, abs=0.05)


async def test_max_rate_dt_limits_writes(hass: HomeAssistant, clock):
    hass.states.async_set(SRC, "0", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60, "deadband": 0.01, "max_rate_dt": 10}])
    await feed(hass, clock, [(tick(t), t) for t in range(1, 20)])   # (warm-up, as above)
    writes = recorded(hass, OUT)
    await feed(hass, clock, [(tick(t), t) for t in range(20, 80)])  # a ramp, one value per second
    assert 4 <= len(writes) <= 7                              # about one write per 10 s


# ------------------------------------------------------------------ silence


async def test_silence_converges_to_last_value(hass: HomeAssistant, clock, registered):
    hass.states.async_set(SRC, "0", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60, "deadband": 0.01, "max_rate_dt": 1}])
    await feed(hass, clock, [(t, (0 if t < 100 else 50) + jitter(t // 10)) for t in range(0, 110, 10)])
    mid = float(hass.states.get(OUT).state)
    assert mid < 40                                   # still converging when the source stops
    await clock.run_until(111, 1200, step=5)          # the source is silent for ~18 min
    assert float(hass.states.get(OUT).state) == pytest.approx(50.0, abs=0.002)  # driven to the last value


@pytest.mark.parametrize("max_rate_dt", [10, 30])
async def test_max_rate_dt_limits_writes_during_a_silence(hass: HomeAssistant, clock, registered, max_rate_dt):
    """The injection computes the output at the source's rhythm, but writes it no more
    often than max_rate_dt: it used to write each injected value (here every 5 s) until it
    converged. Only a real sample passes max_rate_dt right after a silence."""
    hass.states.async_set(SRC, "0", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 120, "deadband": 0, "max_rate_dt": max_rate_dt}])
    await feed(hass, clock, [(tick(t), jitter(t // 5)) for t in range(5, 200, 5)])
    await feed(hass, clock, [(200.3, 1000), (205, 1000.5)])
    writes = recorded(hass, OUT)
    await clock.run_until(206, 326, step=0.5)
    assert len(writes) <= 120 / max_rate_dt + 2
    await clock.run_until(327, 3000, step=5)
    assert float(hass.states.get(OUT).state) == pytest.approx(1000.5, abs=0.01)   # still reaches it


async def test_injection_runs_in_the_event_loop(hass: HomeAssistant, clock, registered, monkeypatch):
    """The injector's timer callbacks are @callback: they run in the event loop, never in
    a worker thread where they would change the filter state while the loop uses it."""
    threads = set()
    orig = TauInjector._inject_once

    def spy(self):
        threads.add(threading.current_thread() is threading.main_thread())
        return orig(self)

    monkeypatch.setattr(TauInjector, "_inject_once", spy)
    hass.states.async_set(SRC, "0", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60, "deadband": 0.01}])
    await feed(hass, clock, [(t, 10 + jitter(t // 10)) for t in range(10, 110, 10)])
    await clock.run_until(111, 400, step=5)
    assert threads == {True}


@pytest.mark.parametrize("mode, expected", [("zero", "0.0"), ("unknown", "unknown")])
async def test_silence_modes(hass: HomeAssistant, clock, registered, mode, expected):
    hass.states.async_set(SRC, "0", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 30, "deadband": 0.01, "max_rate_dt": 1, "silence": mode}])
    await feed(hass, clock, [(t, 20 + jitter(t // 10)) for t in range(10, 110, 10)])
    writes = recorded(hass, OUT)
    await clock.run_until(111, 1500, step=5)
    assert hass.states.get(OUT).state == expected
    # the plateau at the last value, then the silence value, once
    assert float(writes[-2]) == pytest.approx(20.0, abs=0.002)
    assert writes[-1] == expected and writes.count(expected) == 1
    # (saved, so that a restart keeps showing it)
    ent = hass.data["entity_components"]["sensor"].get_entity(OUT)
    assert ent.extra_restore_state_data.as_dict()["low_pass"]["silence_shown"] is True


@pytest.mark.parametrize("mode", ["zero", "unknown"])
async def test_silence_value_not_written_when_the_source_resumes_first(hass: HomeAssistant, clock, registered, mode):
    """The plateau published, the silence value (0, unknown) comes at the next injection:
    a source resuming in between closes the plateau with the usual marker, and never
    writes the silence value it had not shown yet (it used to, at the resume)."""
    hass.states.async_set(SRC, "0", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 30, "deadband": 0.01, "max_rate_dt": 1, "silence": mode}])
    await feed(hass, clock, [(t, 20 + jitter(t // 10)) for t in range(10, 110, 10)])
    ent = hass.data["entity_components"]["sensor"].get_entity(OUT)
    t = 111
    while not ent.publisher.clamped_to_source:
        await clock.at(t)
        t += 1
        assert t < 2000
    writes = recorded(hass, OUT)
    await feed(hass, clock, [(t, 80)])
    assert writes and all(w not in ("0.0", "unknown") for w in writes)
    assert float(writes[0]) == pytest.approx(20.0, abs=0.01)                 # the marker


async def test_silence_zero_resumes_from_zero(hass: HomeAssistant, clock, registered):
    """silence: zero — the device was off: once 0 is shown the filter holds 0, and the
    output rises from 0 when the source resumes (it went back to the value the source fell
    silent on first)."""
    hass.states.async_set(SRC, "0", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 30, "deadband": 0.01, "max_rate_dt": 1, "silence": "zero"}])
    await feed(hass, clock, [(t, 20 + jitter(t // 10)) for t in range(10, 110, 10)])
    await clock.run_until(111, 1500, step=5)
    assert hass.states.get(OUT).state == "0.0"
    writes = recorded(hass, OUT)
    outs = await feed(hass, clock, [(1505, 80)])
    assert float(writes[0]) < 0.01                       # the marker, at 0
    assert float(outs[0]) < 1                            # not back to 20
    await clock.run_until(1506, 1514, step=1)
    await feed(hass, clock, [(1515, 80.001), (1525, 80.002)])
    vals = [float(w) for w in writes]
    assert vals == sorted(vals) and all(v < 15 or v > 25 for v in vals[:2])


async def test_silence_unknown_resumes_from_the_last_value(hass: HomeAssistant, clock, registered):
    """silence: unknown — no value in effect is known during the silence: the output starts
    again from the value the source fell silent on."""
    hass.states.async_set(SRC, "0", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 30, "deadband": 0.01, "max_rate_dt": 1, "silence": "unknown"}])
    await feed(hass, clock, [(t, 20 + jitter(t // 10)) for t in range(10, 110, 10)])
    await clock.run_until(111, 1500, step=5)
    assert hass.states.get(OUT).state == "unknown"
    outs = await feed(hass, clock, [(1505, 80)])
    assert float(outs[0]) == pytest.approx(20.0, abs=0.01)


async def test_end_of_silence_marker(hass: HomeAssistant, clock, registered):
    hass.states.async_set(SRC, "0", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 30, "deadband": 0.01, "max_rate_dt": 1}])
    await feed(hass, clock, [(t, 20 + jitter(t // 10)) for t in range(10, 110, 10)])
    await clock.run_until(111, 900, step=5)
    assert float(hass.states.get(OUT).state) == pytest.approx(20.0, abs=0.002)
    writes = recorded(hass, OUT)
    await feed(hass, clock, [(905, 80)])
    # the plateau is closed by a marker at the last value + 10^-(decimals+1), so that the
    # Recorder stores it; with ZOH the output only moves at the next sample
    assert len(writes) == 1
    assert float(writes[0]) == pytest.approx(20.0, abs=0.01)
    assert float(writes[0]) != float(hass.states.get(SRC).state)
    await feed(hass, clock, [(915, 80.001)])
    assert len(writes) == 2 and float(writes[1]) > 25


async def test_new_entity_has_silence_detection(hass: HomeAssistant, clock):
    """A new entity is registered directly under its final entity_id (no rename, which
    used to remove and re-add it and stop its injector until the next restart)."""
    hass.states.async_set(SRC, "0", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 30, "deadband": 0.01, "max_rate_dt": 1}])
    assert er.async_get(hass).async_get(OUT) is not None
    assert er.async_get(hass).async_get("sensor.src_filtered") is None
    await feed(hass, clock, [(t, 20 + jitter(t // 10)) for t in range(10, 110, 10)])
    await clock.run_until(111, 900, step=5)
    assert float(hass.states.get(OUT).state) == pytest.approx(20.0, abs=0.002)


async def test_renaming_entity_id_in_ui_is_kept(hass: HomeAssistant, clock, registered):
    """A user renaming the filtered entity in the UI keeps the new id, and its silence
    detection keeps working (the injector starts again when the entity is re-added)."""
    hass.states.async_set(SRC, "0", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 30, "deadband": 0.01, "max_rate_dt": 1}])
    er.async_get(hass).async_update_entity(OUT, new_entity_id="sensor.my_power")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.my_power") is not None
    assert hass.states.get(OUT) is None
    ent = hass.data["entity_components"]["sensor"].get_entity("sensor.my_power")
    assert ent.injector.running
    for t in range(10, 110, 10):
        await clock.at(t)
        hass.states.async_set(SRC, str(20 + jitter(t // 10)), ATTRS)
        await hass.async_block_till_done()
    await clock.run_until(111, 900, step=5)
    assert float(hass.states.get("sensor.my_power").state) == pytest.approx(20.0, abs=0.002)


# ------------------------------------------------------------------ adaptive deadband


def sigma_time_constant(ent, now):
    """The time constant of the EMA of σ, as filter.py computes it."""
    tau_s_min = 10.0 * ent.cfg.tau
    if ent.core.t_sigma_start is None:
        return tau_s_min
    return min(ent.cfg.deadband_tau_sigma, max(tau_s_min, now - ent.core.t_sigma_start))


async def test_sigma_time_constant_grows_on_a_new_entity(hass: HomeAssistant, clock, registered):
    """The EMA of σ starts at 10 tau and grows with time up to deadband_tau_sigma. It stayed
    at 10 tau on every entity created since March 2026: t_sigma_start was only set
    when the filter had no value yet, and the sensor gives it one before any sample."""
    hass.states.async_set(SRC, "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 20, "deadband_tau_sigma": 1000}])
    ent = hass.data["entity_components"]["sensor"].get_entity(OUT)
    await feed(hass, clock, [(t, 10 + jitter(t)) for t in range(2, 1200, 2)])
    assert ent.core.t_sigma_start is not None
    now = dt_util.utcnow().timestamp()
    assert sigma_time_constant(ent, now) == 1000


async def test_sigma_start_restored_empty_is_set_again(hass: HomeAssistant, clock):
    """An entity saved with t_sigma_start empty (created since March 2026) gets it at its
    first sample after the upgrade."""
    t = dt_util.utcnow().timestamp()
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(OUT, "10.0", {"unit_of_measurement": "W", "state_class": "measurement"}),
                {
                    "low_pass": {"y": 10.0, "t_prev": t - 5, "x_prev": 10.0, "time_last_pub": t - 5, "circular": None},
                    "ema_source": {"src_mean": 10.0, "src_var": 0.0, "t_sigma_start": None},
                    "ema_dt_source": {"dt_mean": 2.0, "dt_m2": 4.0, "t_last_source": t - 5},
                    "ema_dt_output": {"dt_output_mean": 10.0, "dt_output_m2": 100.0, "decimals": 2},
                },
            )
        ],
    )
    hass.states.async_set(SRC, "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 20}])
    ent = hass.data["entity_components"]["sensor"].get_entity(OUT)
    await feed(hass, clock, [(2, 10.001)])
    assert ent.core.t_sigma_start is not None


async def test_total_increasing_reset_while_stopped(hass: HomeAssistant, clock):
    """A daily meter reset while Home Assistant was stopped: the output follows the new
    count (it stayed at the old total, up to 1.4.1, until the meter passed it again)."""
    t = dt_util.utcnow().timestamp()
    attrs = {"unit_of_measurement": "kWh", "state_class": "total_increasing"}
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(OUT, "1000.0", attrs),
                {
                    "low_pass": {"y": 1000.0, "t_prev": t - 600, "x_prev": 1000.0, "time_last_pub": t - 600, "circular": None},
                    "ema_source": {"src_mean": 1000.0, "src_var": 0.0, "t_sigma_start": t - 7200},
                    "ema_dt_source": {"dt_mean": 10.0, "dt_m2": 100.0, "t_last_source": t - 600},
                    "ema_dt_output": {"dt_output_mean": 60.0, "dt_output_m2": 3600.0, "decimals": 1},
                },
            )
        ],
    )
    hass.states.async_set(SRC, "2", attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60}])
    await feed(hass, clock, [(10 * k, 2 + 0.1 * k) for k in range(1, 30)], attrs=attrs)
    assert float(hass.states.get(OUT).state) < 10


def restore_filter(hass, state, y, x_prev, attrs=ATTRS, **low_pass):
    """The entity as saved by a previous run: its state and its filter state."""
    t = dt_util.utcnow().timestamp()
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(OUT, state, attrs),
                {
                    "low_pass": {"y": y, "t_prev": t - 600, "x_prev": x_prev, "time_last_pub": t - 600, "circular": None, **low_pass},
                    "ema_source": {"src_mean": y, "src_var": 0.0, "t_sigma_start": t - 7200},
                    "ema_dt_source": {"dt_mean": 10.0, "dt_m2": 100.0, "t_last_source": t - 600},
                    "ema_dt_output": {"dt_output_mean": 60.0, "dt_output_m2": 3600.0, "decimals": 1},
                },
            )
        ],
    )


@pytest.mark.parametrize(("mode", "state"), [("zero", "0.0"), ("unknown", "unknown")])
async def test_silence_value_kept_across_a_restart(hass: HomeAssistant, clock, registered, mode, state):
    """silence: zero / unknown shown before a restart, the source still silent on the same
    value: nothing is written again (the plateau's value was written back, then 0 / unknown
    again, at each restart). Saved before this field existed: told from the saved state."""
    restore_filter(hass, state, 1500.0, 1500.0)
    hass.states.async_set(SRC, "1500", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60, "silence": mode}])
    writes = recorded(hass, OUT)
    await clock.run_until(1, 300, step=1)
    assert writes == []
    assert hass.states.get(OUT).state == state
    ent = hass.data["entity_components"]["sensor"].get_entity(OUT)
    assert ent.core.y == (0.0 if mode == "zero" else 1500.0)      # zero: the filter holds 0


@pytest.mark.parametrize("source_state", ["1500", "unavailable"])
async def test_silence_zero_across_a_restart_still_resumes_from_zero(hass: HomeAssistant, clock, registered, source_state):
    """silence: zero shown before a restart, the filter holding 0: after the restart the
    silence goes on (the source on the value it fell silent on, or unavailable), and the
    output still rises from 0 when the source resumes."""
    restore_filter(hass, "0.0", 0.0, 0.0, silence_shown=True, silence_source=1500.0)
    hass.states.async_set(SRC, source_state, ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60, "silence": "zero"}])
    writes = recorded(hass, OUT)
    await clock.run_until(1, 300, step=1)
    assert writes == [] and hass.states.get(OUT).state == "0.0"
    outs = await feed(hass, clock, [(305, 2000)])
    assert float(outs[0]) < 1


async def test_source_unavailable_at_startup_converges_to_its_last_value(hass: HomeAssistant, clock, registered):
    """A source unavailable when Home Assistant starts is treated as silent at its last known
    value, as when it goes unavailable while running (the output stayed where it was)."""
    restore_filter(hass, "500.0", 500.0, 1500.0)
    hass.states.async_set(SRC, "unavailable", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60}])
    await clock.run_until(1, 1000, step=5)
    assert float(hass.states.get(OUT).state) == pytest.approx(1500.0, abs=0.5)


# ------------------------------------------------------------------ circular


async def test_angle_detected_from_degree_unit(hass: HomeAssistant, clock):
    attrs = {"unit_of_measurement": "°", "state_class": "measurement"}
    hass.states.async_set(SRC, "350", attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 100, "deadband": 0.01, "max_rate_dt": 1}])
    await feed(hass, clock, [(10 * k, 10 if k % 2 else 350) for k in range(1, 200)], attrs)
    y = float(hass.states.get(OUT).state)
    assert min(y, 360 - y) < 20
    assert 0 <= y < 360


async def test_angle_vector_saved_and_restored(hass: HomeAssistant, clock):
    """The mean's vector of an angle is saved, so that a restart goes on with it (not with
    a unit vector taken from the rounded state)."""
    t = dt_util.utcnow().timestamp()
    attrs = {"unit_of_measurement": "°", "state_class": "measurement"}
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(OUT, "19.1", attrs),
                {
                    "low_pass": {"y": 19.1, "t_prev": t - 5, "x_prev": 120.0, "time_last_pub": t - 5, "circular": 360.0, "y_vec": [0.625, 0.2165]},
                    "ema_source": {"src_mean": 19.1, "src_var": 0.0, "t_sigma_start": t - 10000, "mean_vec": [0.9, 0.3]},
                    "ema_dt_source": {"dt_mean": 10.0, "dt_m2": 100.0, "t_last_source": t - 5},
                    "ema_dt_output": {"dt_output_mean": 10.0, "dt_output_m2": 100.0, "decimals": 1},
                },
            )
        ],
    )
    hass.states.async_set(SRC, "120", attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60}])
    ent = hass.data["entity_components"]["sensor"].get_entity(OUT)
    saved = ent.extra_restore_state_data.as_dict()
    assert saved["low_pass"]["y_vec"] is not None and saved["ema_source"]["mean_vec"] is not None
    assert abs(ent.core.y_vec[0] - 0.625) < 0.1          # gone on from the saved vector


@pytest.mark.parametrize(
    "source, friendly, circular",
    [
        ("sensor.sun_solar_elevation", "Sun Solar elevation", False),
        ("sensor.mat_altitude", "Altitude", False),
        ("sensor.position_lat", "Latitude", False),
        ("sensor.sun_solar_azimuth", "Sun Solar azimuth", True),
        ("sensor.girouette", "Girouette", True),          # a name that says nothing: an angle, as before
    ],
)
async def test_degrees_not_around_a_circle_by_name(hass: HomeAssistant, clock, source, friendly, circular):
    """An entity's state in °: an angle around a circle, unless its name says it is not —
    a sun's elevation below the horizon (-67.68°) was filtered as 292.32°."""
    attrs = {"unit_of_measurement": "°", "state_class": "measurement", "friendly_name": friendly}
    hass.states.async_set(source, "-67.68", attrs)
    await setup_lowpass(hass, sensors=[{"source": source, "tau": 60}])
    out = "sensor.lp_" + source.split(".", 1)[1]
    ent = hass.data["entity_components"]["sensor"].get_entity(out)
    assert (ent.core.period == 360.0) is circular
    if not circular:
        assert float(hass.states.get(out).state) == pytest.approx(-67.68)


async def test_temperature_unit_is_not_an_angle(hass: HomeAssistant, clock):
    attrs = {"unit_of_measurement": "°C", "state_class": "measurement"}
    hass.states.async_set(SRC, "350", attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 100, "deadband": 0.01, "max_rate_dt": 1}])
    await feed(hass, clock, [(10 * k, 10 if k % 2 else 350) for k in range(1, 200)], attrs)
    assert 140 < float(hass.states.get(OUT).state) < 220


# ------------------------------------------------------------------ total_increasing


async def test_total_increasing_never_decreases(hass: HomeAssistant, clock):
    attrs = {"unit_of_measurement": "kWh", "state_class": "total_increasing"}
    hass.states.async_set(SRC, "100", attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 10, "deadband": 0.01, "max_rate_dt": 1}])
    outs = await feed(hass, clock, [(10, 110), (20, 120), (30, 119), (40, 121), (50, 125)], attrs)
    vals = [float(v) for v in outs]
    assert vals == sorted(vals)


async def test_total_increasing_reset_is_accepted(hass: HomeAssistant, clock):
    attrs = {"unit_of_measurement": "kWh", "state_class": "total_increasing"}
    hass.states.async_set(SRC, "1000", attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 10, "deadband": 0.01, "max_rate_dt": 1}])
    await feed(hass, clock, [(10, 1010), (20, 1020), (30, 3), (40, 5)], attrs)
    assert float(hass.states.get(OUT).state) < 10


async def test_total_increasing_drop_of_more_than_10_percent_is_a_reset(hass: HomeAssistant, clock):
    """Home Assistant's rule: a drop below 90 % of the value before is a reset of the meter
    (it took a drop below half)."""
    attrs = {"unit_of_measurement": "kWh", "state_class": "total_increasing"}
    hass.states.async_set(SRC, "1000", attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 10, "deadband": 0.01, "max_rate_dt": 1}])
    await feed(hass, clock, [(10, 1010), (20, 1020), (30, 700), (40, 705), (50, 710)], attrs)
    assert float(hass.states.get(OUT).state) < 720


@pytest.mark.parametrize("before, after", [("0.2", "0.17"), ("1.3", "1.27"), ("0.3", "0.27"), ("0.25", "0.2")])
async def test_total_increasing_change_of_precision_is_not_a_reset(hass: HomeAssistant, clock, before, after):
    """Near zero, a value written with fewer decimals, then more (0.2 for 0.16, then 0.17):
    not a reset — a reset is a drop of more than 10 % plus 10 steps of the output's
    rounding (here 2 decimals: 0.1). The output is held, as for any dip, until the meter
    passes it again."""
    attrs = {"unit_of_measurement": "kWh", "state_class": "total_increasing"}
    hass.states.async_set(SRC, before, attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 10, "deadband": 0.05, "max_rate_dt": 1}])
    await feed(hass, clock, [(10, after), (20, after)], attrs)
    assert float(hass.states.get(OUT).state) == pytest.approx(float(before))


@pytest.mark.parametrize("before, after", [("0.3", "0"), ("2902.06", "0.5"), ("13352.0", "2902.06"), ("5", "3")])
async def test_total_increasing_real_reset(hass: HomeAssistant, clock, before, after):
    attrs = {"unit_of_measurement": "kWh", "state_class": "total_increasing"}
    hass.states.async_set(SRC, before, attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 10, "deadband": 0.05, "max_rate_dt": 1}])
    await feed(hass, clock, [(10, after), (20, after)], attrs)
    assert float(hass.states.get(OUT).state) == pytest.approx(float(after), abs=0.01)


async def test_total_increasing_reset_margin_at_most_one_unit(hass: HomeAssistant, clock):
    """round: -1 (tens): 10 steps would be 100; the margin is at most 1 of the source's
    unit, so a daily meter going back to 0 from 6 is still a reset."""
    attrs = {"unit_of_measurement": "kWh", "state_class": "total_increasing"}
    hass.states.async_set(SRC, "6", attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 10, "deadband": 0.05, "max_rate_dt": 1, "round": -1}])
    ent = hass.data["entity_components"]["sensor"].get_entity(OUT)
    await feed(hass, clock, [(10, "0")], attrs)
    assert ent.core.y == pytest.approx(0.0, abs=0.01)


@pytest.mark.parametrize(
    "before, after, reset",
    [
        ("-5", "-5.2", False),       # a small drop: held
        ("-5", "-8", True),          # more than 10 % of 5 plus the margin
        ("-5", "-4", False),         # a rise
        ("0.5", "-3", True),         # past zero
    ],
)
async def test_total_increasing_reset_with_negative_values(hass: HomeAssistant, clock, before, after, reset):
    """A drop measured against the size of the value before: 90 % of a negative value is
    above it, which would take a small drop for a reset."""
    attrs = {"unit_of_measurement": "kWh", "state_class": "total_increasing"}
    hass.states.async_set(SRC, before, attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 10, "deadband": 0.05, "max_rate_dt": 1}])
    ent = hass.data["entity_components"]["sensor"].get_entity(OUT)
    await feed(hass, clock, [(10, after)], attrs)
    if reset:
        assert ent.core.y == pytest.approx(float(after))
    else:
        assert float(hass.states.get(OUT).state) >= float(before)


async def test_total_increasing_drop_in_steps_is_a_reset(hass: HomeAssistant, clock):
    """A source going down in steps of 5 %, none of them a reset against the value before
    it, is one against the value published: the output follows it down (it stayed above
    for good)."""
    attrs = {"unit_of_measurement": "kWh", "state_class": "total_increasing"}
    hass.states.async_set(SRC, "13352", attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 10, "deadband": 0.01, "max_rate_dt": 1}])
    steps = [round(13352 * 0.95 ** k, 1) for k in range(31)] + [2902, 2903, 2904, 2905]
    await feed(hass, clock, [(10 * (k + 1), v) for k, v in enumerate(steps)], attrs)
    assert float(hass.states.get(OUT).state) < 3000


async def test_total_increasing_held_above_its_source_is_freed_at_a_restart(hass: HomeAssistant, clock, registered):
    """Saved held above its source (13352 published, the source at 2902): the next start
    sees a reset against the published value."""
    attrs = {"unit_of_measurement": "kWh", "state_class": "total_increasing"}
    restore_filter(hass, "13352.0", 2902.0, 2902.0, attrs=attrs)
    hass.states.async_set(SRC, "2902.06", attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60}])
    await feed(hass, clock, [(10 * k, 2902.06 + 0.01 * k) for k in range(1, 30)], attrs)
    assert float(hass.states.get(OUT).state) < 3000


# ------------------------------------------------------------------ restart


async def test_restore_keeps_full_precision_filter_state(hass: HomeAssistant, clock):
    t = dt_util.utcnow().timestamp()
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(OUT, "12.3", {"unit_of_measurement": "W", "state_class": "measurement"}),
                {
                    "low_pass": {"y": 12.3456789, "t_prev": t - 5, "x_prev": 12.0, "time_last_pub": t - 5, "err_i": 0.0, "circular": None},
                    "ema_source": {"src_mean": 12.3, "src_var": 0.01, "t_sigma_start": t - 10000},
                    "ema_dt_source": {"dt_mean": 10.0, "dt_m2": 101.0, "t_last_source": t - 5},
                    "ema_dt_output": {"dt_output_mean": 10.0, "dt_output_m2": 100.0, "decimals": 2},
                },
            )
        ],
    )
    hass.states.async_set(SRC, "12", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60}])
    ent = hass.data["entity_components"]["sensor"].get_entity(OUT)
    assert ent.core.src_mean is not None
    assert ent.injector.dt_mean == 10.0
    assert hass.states.get(OUT).state == "12.3"
    # downtime (5 s) weighted on the value before shutdown (12.0), not the startup value
    assert ent.core.y == pytest.approx(12.3456789 + (1 - math.exp(-5 / 60)) * (12.0 - 12.3456789), abs=1e-6)


async def test_new_entity_interval_statistics_start_from_the_first_interval(hass: HomeAssistant, clock):
    """A new entity starts its silence statistics from the source's first interval — they
    used to start from tau (an hour here), which held the silence limit at tau for about
    ninety samples."""
    hass.states.async_set(SRC, "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 3600}])
    for k in range(1, 5):
        await clock.at(5 * k)
        hass.states.async_set(SRC, str(10 + k + jitter(k)), ATTRS)
        await hass.async_block_till_done()
    inj = hass.data["entity_components"]["sensor"].get_entity(OUT).injector
    assert inj.dt_mean == pytest.approx(5.0, abs=0.1)
    assert inj.limit < 10


# ------------------------------------------------------------------ options end to end


async def test_min_rate_dt_reevaluates_the_value_without_the_deadband(hass: HomeAssistant, clock):
    """min_rate_dt: at least every min_rate_dt, the value is published again whatever the
    deadband — a value that moved under it is written; one equal once rounded is not
    recorded again by Home Assistant."""
    hass.states.async_set(SRC, "20", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60, "deadband": 5, "round": 2, "min_rate_dt": 60, "max_rate_dt": 10}])
    await feed(hass, clock, [(tick(t), 20 + jitter(t)) for t in range(1, 30)])
    writes = recorded(hass, OUT)
    await feed(hass, clock, [(tick(t), 20 + (t - 30) / 600) for t in range(30, 630)])   # +1 in 10 min, under the deadband
    assert 7 <= len(writes) <= 12                              # about one per minute


async def test_min_rate_dt_writes_nothing_when_the_rounded_value_holds(hass: HomeAssistant, clock):
    hass.states.async_set(SRC, "20", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60, "deadband": 5, "round": 0, "min_rate_dt": 60, "max_rate_dt": 10}])
    await feed(hass, clock, [(tick(t), 20 + jitter(t)) for t in range(1, 30)])
    writes = recorded(hass, OUT)
    await feed(hass, clock, [(tick(t), 19.9 if t % 2 else 20.1) for t in range(30, 630)])
    assert writes == []                                        # 20 every time: nothing new


async def test_round_option(hass: HomeAssistant, clock, registered):
    """round: the decimals written, and the end-of-silence marker one decimal further."""
    hass.states.async_set(SRC, "12.345", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 30, "deadband": 0.01, "max_rate_dt": 1, "round": 1}])
    assert hass.states.get(OUT).state == "12.3"
    await feed(hass, clock, [(t, 20 + jitter(t // 10)) for t in range(10, 110, 10)])
    await clock.run_until(111, 900, step=5)
    assert hass.states.get(OUT).state == "20.0"
    writes = recorded(hass, OUT)
    await feed(hass, clock, [(905, 80)])
    assert float(writes[0]) == pytest.approx(20.01)           # toward 80, 10^-(1+1)


async def test_prefix_suffix_and_unique_id_options(hass: HomeAssistant, clock):
    hass.states.async_set(SRC, "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "prefix": "f_", "suffix": "(smooth)", "unique_id": "my_filter"}])
    st = hass.states.get("sensor.f_src")
    assert st is not None and st.attributes["friendly_name"] == "Src (smooth)"
    assert er.async_get(hass).async_get("sensor.f_src").unique_id == "lowpass_dt::my_filter"


async def test_empty_prefix(hass: HomeAssistant, clock):
    hass.states.async_set("weather.home", "sunny", {"friendly_name": "Home", "temperature": 12.5, "temperature_unit": "°C"})
    await setup_lowpass(hass, sensors=[{"source": "weather.home.temperature", "prefix": ""}])
    assert hass.states.get("sensor.home_temperature") is not None


async def test_icon_and_state_class_from_the_source(hass: HomeAssistant, clock):
    """The source's icon is copied; a source with a device class but no state class gets
    the one its device class implies."""
    attrs = {"unit_of_measurement": "W", "device_class": "power", "icon": "mdi:flash"}
    hass.states.async_set(SRC, "10", attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 10, "deadband": 0.01, "max_rate_dt": 1}])
    await feed(hass, clock, [(10, 12), (20, 14)], attrs)
    st = hass.states.get(OUT)
    assert st.attributes["icon"] == "mdi:flash"
    assert st.attributes["state_class"] == "measurement"


@pytest.mark.parametrize("state_class", ["total", "total_increasing"])
async def test_silence_zero_on_a_counter_shows_unknown(hass: HomeAssistant, clock, registered, state_class):
    """On a counter, silence: zero shows unknown, never 0 (Home Assistant's statistics would
    take a 0 for a reset); no end-of-silence marker."""
    attrs = {"unit_of_measurement": "kWh", "state_class": state_class}
    hass.states.async_set(SRC, "10", attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 30, "deadband": 0.01, "max_rate_dt": 1, "silence": "zero"}])
    await feed(hass, clock, [(t, 10 + t / 10) for t in range(10, 110, 10)], attrs)
    await clock.run_until(111, 1500, step=5)
    assert hass.states.get(OUT).state == "unknown"
    writes = recorded(hass, OUT)
    await feed(hass, clock, [(1505, 30)], attrs)
    assert len(writes) == 1                  # the output from its last value, no marker before it


# ------------------------------------------------------------------ circular period change


async def test_restored_state_of_another_period_restarts_from_the_source(hass: HomeAssistant, clock):
    """A filter state saved as a plain number, the source now an angle: the output and the
    deadband statistics start again from the source (175° and a σ of 150° otherwise)."""
    t = dt_util.utcnow().timestamp()
    attrs = {"unit_of_measurement": "°", "state_class": "measurement"}
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(OUT, "175.0", attrs),
                {
                    "low_pass": {"y": 175.0, "t_prev": t - 5, "x_prev": 350.0, "time_last_pub": t - 5, "circular": None},
                    "ema_source": {"src_mean": 175.0, "src_var": 22500.0, "t_sigma_start": t - 10000},
                    "ema_dt_source": {"dt_mean": 10.0, "dt_m2": 100.0, "t_last_source": t - 5},
                    "ema_dt_output": {"dt_output_mean": 10.0, "dt_output_m2": 100.0, "decimals": 1},
                },
            )
        ],
    )
    hass.states.async_set(SRC, "350", attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60}])
    ent = hass.data["entity_components"]["sensor"].get_entity(OUT)
    assert ent.core.period == 360.0
    assert ent.core.y == pytest.approx(350.0)
    assert ent.core.src_sigma == pytest.approx(0.0)


async def test_angle_detected_while_running(hass: HomeAssistant, clock):
    """A unit only known later (°): the source becomes an angle, its statistics restart."""
    hass.states.async_set(SRC, "350", {"state_class": "measurement"})
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 100, "deadband": 0.01, "max_rate_dt": 1}])
    ent = hass.data["entity_components"]["sensor"].get_entity(OUT)
    assert ent.core.period is None
    await feed(hass, clock, [(10, 10), (20, 350)], {"unit_of_measurement": "°", "state_class": "measurement"})
    assert ent.core.period == 360.0
    await feed(hass, clock, [(10 * k, 10 if k % 2 else 350) for k in range(3, 200)], {"unit_of_measurement": "°", "state_class": "measurement"})
    y = float(hass.states.get(OUT).state)
    assert min(y, 360 - y) < 20


# ------------------------------------------------------------------ rates and precision


async def test_max_rate_dt_zero_writes_every_value(hass: HomeAssistant, clock, registered):
    hass.states.async_set(SRC, "0", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 5, "deadband": 0, "max_rate_dt": 0, "round": 4}])
    await feed(hass, clock, [(1, 0)])
    out = recorded(hass, OUT)
    await feed(hass, clock, [(t, 100 + t) for t in range(2, 10)])
    assert len(set(out)) >= 7


async def test_deadband_zero_without_round_keeps_two_decimals(hass: HomeAssistant, clock, registered):
    hass.states.async_set(SRC, "0.123456", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 30, "deadband": 0, "max_rate_dt": 0}])
    await feed(hass, clock, [(5, 1.123456)])
    out = recorded(hass, OUT)
    await feed(hass, clock, [(10, 2.123456), (15, 3.123456), (20, 4.123456)])
    assert out and all(len(s.partition(".")[2]) <= 2 for s in out)


async def test_end_of_a_convergence_passes_max_rate_dt(hass: HomeAssistant, clock, registered):
    """The last value reached in a silence is written at once, whatever max_rate_dt."""
    hass.states.async_set(SRC, "0", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 10, "deadband": 1, "max_rate_dt": 1000, "min_rate_dt": 5000}])
    await feed(hass, clock, [(t, 0.01 * (t % 2)) for t in range(1, 10)] + [(10, 100)])
    await clock.run_until(11, 100)
    assert float(hass.states.get(OUT).state) == 100


# ------------------------------------------------------------------ marker, circular, unit


@pytest.mark.parametrize("state_class, marked", [("measurement", True), ("total", False)])
async def test_no_marker_on_a_counter(hass: HomeAssistant, clock, registered, state_class, marked):
    attrs = {**ATTRS, "state_class": state_class}
    hass.states.async_set(SRC, "10", attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 5, "deadband": 0.5, "round": 1}])
    await feed(hass, clock, [(tick(t), 10 + jitter(t)) for t in range(1, 10)], attrs)
    await clock.run_until(10, 60)
    out = recorded(hass, OUT)
    await feed(hass, clock, [(61, 50)], attrs)
    assert ("10.01" in out) is marked


async def test_no_marker_once_unknown_is_shown(hass: HomeAssistant, clock, registered):
    hass.states.async_set(SRC, "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 5, "deadband": 0.5, "round": 1, "silence": "unknown"}])
    await feed(hass, clock, [(tick(t), 10 + jitter(t)) for t in range(1, 10)])
    await clock.run_until(10, 60)
    assert hass.states.get(OUT).state == "unknown"
    out = recorded(hass, OUT)
    await feed(hass, clock, [(61, 50)])
    assert "10.01" not in out


async def test_circular_turned_off_on_a_total_increasing_source(hass: HomeAssistant, clock, caplog):
    hass.states.async_set(SRC, "400", {**ATTRS, "state_class": "total_increasing"})
    await setup_lowpass(hass, sensors=[{"source": SRC, "circular": 360}])
    assert hass.data["entity_components"]["sensor"].get_entity(OUT).core.period is None
    assert "Disabling circular mode" in caplog.text
    assert hass.states.get(OUT).state == "400.0"


async def test_circular_value_rounded_to_the_period_is_zero(hass: HomeAssistant, clock):
    hass.states.async_set(SRC, "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "circular": 360, "round": 2}])
    pub = hass.data["entity_components"]["sensor"].get_entity(OUT).publisher
    assert pub._round(359.9996, 0.01)[0] == 0
    assert pub._round(359.99, 0.01)[0] == 359.99


async def test_unit_written_in_the_state(hass: HomeAssistant, clock):
    """A source whose first value, with its unit, comes after the start."""
    hass.states.async_set(SRC, "unknown", {"friendly_name": "Src"})
    await setup_lowpass(hass, sensors=[{"source": SRC}])
    await feed(hass, clock, [(1, "12.5 °")], {"friendly_name": "Src"})
    st = hass.states.get(OUT)
    assert (st.state, st.attributes["unit_of_measurement"]) == ("12.5", "°")
    assert hass.data["entity_components"]["sensor"].get_entity(OUT).core.period == 360


async def test_unloaded_during_a_silence_leaves_no_timer(hass: HomeAssistant, clock, registered):
    hass.states.async_set(SRC, "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 600}])
    await feed(hass, clock, [(tick(t), 10 + jitter(t)) for t in range(1, 10)] + [(10, 100)])
    await clock.run_until(11, 20)
    inj = hass.data["entity_components"]["sensor"].get_entity(OUT).injector
    assert inj.silent and inj.unsub_injection is not None
    assert await hass.config_entries.async_unload(hass.config_entries.async_entries("lowpass_dt")[0].entry_id)
    assert not inj.running
    assert (inj.unsub_injection, inj.unsub_silence, inj.unsub_track) == (None, None, None)


@pytest.mark.xfail(strict=True, reason="a reset whose first value is not below the published one leaves reset_pending set: the next dip is let through")
async def test_total_increasing_dip_held_after_a_reset_never_published_lower(hass: HomeAssistant, clock, registered):
    """The meter jumps to 100, back to 50 (a reset) while the output is still at 5: nothing
    lower to accept. The dip to 47 after it (under 10 %) is a dip: held."""
    attrs = {"state_class": "total_increasing", "unit_of_measurement": "kWh", "friendly_name": "Src"}
    hass.states.async_set(SRC, "5", attrs)
    await setup_lowpass(hass, sensors=[{"source": SRC, "tau": 60, "max_rate_dt": 1, "deadband": 0, "round": 2}])
    values = [5, 100, 50, 50, 50, 47, 47.01, 47.02, 47.03]
    out = [float(v) for v in await feed(hass, clock, [(5 * i + 5, v) for i, v in enumerate(values)], attrs)]
    assert out[4] == 50
    assert out == sorted(out)
