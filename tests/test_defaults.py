"""Options given once under lowpass_dt:, for every entry (sensors and patterns) that does not
give its own."""
import logging

import pytest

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


async def test_global_options_never_change_an_entity_id(hass: HomeAssistant):
    """A prefix given for every entry gives the entity_id of a new entity; one already
    there keeps its own, through a change of the options and a reload."""
    from homeassistant.helpers import entity_registry as er
    hass.states.async_set("sensor.a", "1", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": "sensor.a"}], suffix="(lissé)")
    entry = hass.config_entries.async_entries("lowpass_dt")[0]
    hass.config_entries.async_update_entry(entry, data={**entry.data, "suffix": "(autre)", "tau": 120})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert [e.entity_id for e in er.async_get(hass).entities.values() if e.platform == "lowpass_dt"] == ["sensor.lp_a"]
    assert friendly(hass, "sensor.lp_a") == "a (autre)"
    assert entity(hass, "sensor.lp_a").cfg.tau == 120


async def test_pattern_on_an_attribute_with_global_options(hass: HomeAssistant):
    hass.states.async_set("climate.salon", "heat", {"friendly_name": "Salon", "current_temperature": 20.1})
    await setup_lowpass(hass, patterns=[{"match": "climate.*", "attribute": "current_temperature"}], suffix="(lissé)", round=1)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    eid = "sensor.lp_salon_current_temperature"
    assert friendly(hass, eid) == "Salon : Current temperature (lissé)"
    assert entity(hass, eid).cfg.rounding == 1


async def test_global_option_on_a_source_on_a_device(hass: HomeAssistant):
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    ce = MockConfigEntry(domain="demo")
    ce.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=ce.entry_id, identifiers={("demo", "d")}, name="Météo-France")
    er.async_get(hass).async_get_or_create("sensor", "demo", "p", suggested_object_id="p", device_id=dev.id, has_entity_name=True, original_name="Pression")
    hass.states.async_set("sensor.p", "1013", {**ATTRS, "friendly_name": "Météo-France Pression"})
    await setup_lowpass(hass, sensors=[{"source": "sensor.p"}], suffix="(lissé)")
    assert friendly(hass, "sensor.lp_p") == "Météo-France Pression (lissé)"


async def test_global_min_max_rate_checked_together_with_the_entry_s(hass: HomeAssistant):
    """max_rate_dt for every entry, min_rate_dt in one: the entry gets both."""
    hass.states.async_set("sensor.a", "1", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": "sensor.a", "min_rate_dt": 600}], max_rate_dt=30)
    cfg = entity(hass, "sensor.lp_a").cfg
    assert (cfg.max_rate_dt, cfg.min_rate_dt) == (30, 600)


@pytest.mark.xfail(strict=True, reason="the pattern's name is ignored, yet it cancels the prefix and suffix given for every entry")
async def test_ignored_name_of_a_pattern_keeps_the_global_prefix(hass: HomeAssistant):
    hass.states.async_set("sensor.a", "1", ATTRS)
    await setup_lowpass(hass, patterns=[{"match": "sensor.a", "name": "N"}], prefix="g_")
    assert hass.states.get("sensor.g_a") is not None


@pytest.mark.xfail(strict=True, reason="the two rates conflict only once merged, built quietly: both back to their defaults with no warning")
async def test_global_rate_in_conflict_with_an_entry_s_is_never_silent(hass: HomeAssistant, caplog):
    """max_rate_dt: 30 for every entry, min_rate_dt: 20 in one: whatever is then chosen, the
    entry's own value is kept or the conflict reported."""
    hass.states.async_set("sensor.a", "1", ATTRS)
    with caplog.at_level(logging.WARNING):
        await setup_lowpass(hass, sensors=[{"source": "sensor.a", "min_rate_dt": 20}], max_rate_dt=30)
    assert entity(hass, "sensor.lp_a").cfg.min_rate_dt == 20 or "max_rate_dt" in caplog.text
