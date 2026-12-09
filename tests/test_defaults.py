"""Options given once under lowpass_dt:, for every entry (sensors and patterns) that does not
give its own."""
import logging

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import HomeAssistant

from .conftest import setup_lowpass

ATTRS = {"unit_of_measurement": "W", "state_class": "measurement"}


def entity(hass, entity_id):
    return hass.data["entity_components"]["sensor"].get_entity(entity_id)


def friendly(hass, entity_id):
    return hass.states.get(entity_id).attributes["friendly_name"]


async def test_suffix_for_every_entry(hass: HomeAssistant):
    for s in ("a", "b", "c"):
        hass.states.async_set(f"sensor.{s}", "1", {**ATTRS, "friendly_name": s.upper()})
    await setup_lowpass(
        hass,
        sensors=[{"source": "sensor.a"}, {"source": "sensor.b", "suffix": "(own)"}],
        patterns=[{"match": "sensor.c"}],
        suffix="(lissé)",
    )
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    assert friendly(hass, "sensor.lp_a") == "A (lissé)"
    assert friendly(hass, "sensor.lp_b") == "B (own)"                # the entry's own wins
    assert friendly(hass, "sensor.lp_c") == "C (lissé)"               # a pattern's sources too


async def test_tau_and_prefix_for_every_entry(hass: HomeAssistant):
    for s in ("a", "b"):
        hass.states.async_set(f"sensor.{s}", "1", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": "sensor.a"}, {"source": "sensor.b", "tau": 30}], tau=600, prefix="f_")
    assert entity(hass, "sensor.f_a").cfg.tau == 600
    assert entity(hass, "sensor.f_b").cfg.tau == 30


async def test_name_takes_no_prefix_nor_suffix_and_no_warning(hass: HomeAssistant, caplog):
    hass.states.async_set("sensor.a", "1", ATTRS)
    with caplog.at_level(logging.WARNING):
        await setup_lowpass(hass, sensors=[{"source": "sensor.a", "name": "Puissance"}], suffix="(lissé)", prefix="f_")
    assert friendly(hass, "sensor.puissance") == "Puissance"
    assert "Ignoring" not in caplog.text


async def test_invalid_value_reported_once(hass: HomeAssistant, caplog):
    for s in ("a", "b", "c"):
        hass.states.async_set(f"sensor.{s}", "1", ATTRS)
    with caplog.at_level(logging.WARNING):
        await setup_lowpass(hass, sensors=[{"source": f"sensor.{s}"} for s in "abc"], tau=-5)
    assert caplog.text.count("Invalid tau=") == 1
    assert entity(hass, "sensor.lp_a").cfg.tau == 60                  # the default


async def test_entry_s_own_invalid_value_still_reported(hass: HomeAssistant, caplog):
    hass.states.async_set("sensor.a", "1", ATTRS)
    with caplog.at_level(logging.WARNING):
        await setup_lowpass(hass, sensors=[{"source": "sensor.a", "tau": "x"}], suffix="(lissé)")
    assert caplog.text.count("Invalid tau=") == 1


async def test_keys_of_one_entry_are_not_global(hass: HomeAssistant, caplog):
    hass.states.async_set("sensor.a", "1", ATTRS)
    with caplog.at_level(logging.WARNING):
        await setup_lowpass(hass, sensors=[{"source": "sensor.a"}], source="sensor.x", name="N", attribute="x", unique_id="u", match="*", tua=10)
    for key in ("source", "name", "attribute", "unique_id", "match", "tua"):
        assert f"unknown key '{key}' ignored" in caplog.text
    assert friendly(hass, "sensor.lp_a").endswith("(Filtered)")
