"""No endless creation (lp_lp_lp_…): the widest patterns, on every domain, never filter a
filtered entity — even when Home Assistant makes its entity_id from its friendly name."""
import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .conftest import setup_lowpass
from .test_device import device, on_device, reload
from .test_entity_id import ATTRS, created, lowpass_ids, settle, watch_registry

WIDE = [{"match": "*"}, {"match": "*.*", "tau": 5}, {"match": "sensor.lp_*", "tau": 6}, {"match": "*_filtered", "tau": 7},
        {"match": "*", "attribute": "level"}, {"match": "*", "attribute": "source"}, {"match": "*", "attribute": "tau"}]


def values(hass, v):
    for eid in ("sensor.power", "input_number.setpoint", "number.gain", "counter.visits"):
        hass.states.async_set(eid, str(v), {**ATTRS, "friendly_name": "Météo " + eid.split(".")[1], "level": v * 2})
    hass.states.async_set("light.lamp", "on", {"level": v, "friendly_name": "Lamp"})


@pytest.mark.parametrize("id_ignored", [False, True])
@pytest.mark.parametrize("debug", [False, True])
@pytest.mark.parametrize("prefix", ["lp_", ""])
async def test_widest_patterns_never_chain(hass: HomeAssistant, monkeypatch, id_ignored, debug, prefix):
    """Through values, renames by the user, new starts and reloads: the same filtered entities,
    each created once. Without the guard of loader.py (_is_own), every case fails."""
    if id_ignored:          # Home Assistant derives the entity_id from the friendly name
        from custom_components.lowpass_dt.sensor import LowpassDtSensor
        orig = LowpassDtSensor.__init__

        def init(self, *a, **k):
            orig(self, *a, **k)
            self.entity_id = None
        monkeypatch.setattr(LowpassDtSensor, "__init__", init)
    dev = device(hass)
    for eid in ("sensor.power", "input_number.setpoint", "number.gain"):
        on_device(hass, eid, dev, eid.split(".")[1])
    values(hass, 1)
    events = watch_registry(hass)
    await setup_lowpass(hass, patterns=WIDE, debug=debug, prefix=prefix, max_rate_dt=0, deadband=0)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await settle(hass)
    # 4 states, and the attribute level of 5 entities
    first = lowpass_ids(hass)
    assert len(first) == 9, first
    renames = {first[0]: "sensor.zz_mine", first[1]: "sensor.power_again"}
    for old, new in renames.items():
        er.async_get(hass).async_update_entity(old, new_entity_id=new)
    await settle(hass)
    for turn in range(3):
        for v in range(2, 8):
            values(hass, v + turn)
            await settle(hass)
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        await settle(hass)
        hass.data["lowpass_dt_run"] = f"run {turn}"
        await reload(hass)
    assert lowpass_ids(hass) == sorted(renames.get(e, e) for e in first)
    assert len([e for e in created(events) if er.async_get(hass).async_get(renames.get(e, e)).platform == "lowpass_dt"]) == 9
    assert len(hass.states.async_all()) == 5 + 9, sorted(hass.states.async_entity_ids())
