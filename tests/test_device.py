"""The filtered entity on its source's device (1.4.9): never an entity_id derived from the
device's or the composed name, never one changed or created behind the user's back — through
the asynchronous paths of test_entity_id.py, with the source on a device, and harder ones:
the device appearing late, renamed, moved, deleted; "Recreate entity IDs"; broad patterns,
reloads and chains."""
import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import setup_lowpass
from .test_entity_id import ATTRS, created, lowpass_ids, needs_recreate, renamed, settle, watch_registry


def device(hass, name="Météo-France", key="d"):
    entry = MockConfigEntry(domain="demo")
    entry.add_to_hass(hass)
    return dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("demo", key)}, name=name)


def on_device(hass, entity_id, dev, original_name="Power", unique_id=None):
    """entity_id registered by its integration on dev, named within it."""
    domain, object_id = entity_id.split(".", 1)
    return er.async_get(hass).async_get_or_create(
        domain, "demo", unique_id or object_id, suggested_object_id=object_id, device_id=dev.id,
        has_entity_name=True, original_name=original_name,
    )


async def reload(hass):
    entry = hass.config_entries.async_entries("lowpass_dt")[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass)


def device_of(hass, entity_id):
    return er.async_get(hass).async_get(entity_id).device_id


# ------------------------------------------------------------------ test_entity_id.py's paths, on a device


async def test_explicit_entity_on_a_device(hass: HomeAssistant):
    dev = device(hass)
    on_device(hass, "sensor.src", dev, "Kitchen power")
    events = watch_registry(hass)
    hass.states.async_set("sensor.src", "1", {**ATTRS, "friendly_name": "Météo-France Kitchen power"})
    await setup_lowpass(hass, sensors=[{"source": "sensor.src"}])
    for v in range(2, 6):
        hass.states.async_set("sensor.src", str(v), {**ATTRS, "friendly_name": "Météo-France Kitchen power"})
        await settle(hass)
    assert created(events) == ["sensor.lp_src"] and renamed(events) == []
    assert device_of(hass, "sensor.lp_src") == dev.id
    assert hass.states.get("sensor.lp_src").attributes["friendly_name"] == "Météo-France Kitchen power (Filtered)"
    for wrong in ("sensor.meteo_france_kitchen_power_filtered", "sensor.kitchen_power_filtered", "sensor.meteo_france_filtered"):
        assert hass.states.get(wrong) is None


async def test_device_appears_after_the_filtered_entity(hass: HomeAssistant):
    """The source's integration loads after lowpass_dt: the filtered entity is created with
    no device, then linked at the next start — its entity_id never changes, nothing else is
    created."""
    events = watch_registry(hass)
    await setup_lowpass(hass, sensors=[{"source": "sensor.src"}])
    dev = device(hass)
    on_device(hass, "sensor.src", dev, "Garage power")
    hass.states.async_set("sensor.src", "3", {**ATTRS, "friendly_name": "Météo-France Garage power"})
    await settle(hass)
    assert device_of(hass, "sensor.lp_src") is None
    await reload(hass)
    hass.states.async_set("sensor.src", "4", {**ATTRS, "friendly_name": "Météo-France Garage power"})
    await settle(hass)
    assert created(events) == ["sensor.lp_src"] and renamed(events) == []
    assert lowpass_ids(hass) == ["sensor.lp_src"]
    assert device_of(hass, "sensor.lp_src") == dev.id
    assert hass.states.get("sensor.lp_src").attributes["friendly_name"] == "Météo-France Garage power (Filtered)"


async def test_patterns_on_devices_startup_and_runtime(hass: HomeAssistant):
    events = watch_registry(hass)
    dev = device(hass)
    on_device(hass, "sensor.power_a", dev, "Power A")
    hass.states.async_set("sensor.power_a", "1", {**ATTRS, "friendly_name": "Météo-France Power A"})
    await setup_lowpass(hass, patterns=[{"match": "sensor.*"}])
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await settle(hass)
    on_device(hass, "sensor.power_b", dev, "Power B")                 # appears at runtime
    hass.states.async_set("sensor.power_b", "1", {**ATTRS, "friendly_name": "Météo-France Power B"})
    await settle(hass)
    for v in range(2, 6):
        hass.states.async_set("sensor.power_a", str(v), {**ATTRS, "friendly_name": "Météo-France Power A"})
        hass.states.async_set("sensor.power_b", str(v), {**ATTRS, "friendly_name": "Météo-France Power B"})
        await settle(hass)
    for _ in range(3):
        await reload(hass)
    assert sorted(created(events)) == ["sensor.lp_power_a", "sensor.lp_power_b"]
    assert renamed(events) == []
    assert lowpass_ids(hass) == ["sensor.lp_power_a", "sensor.lp_power_b"]
    assert {device_of(hass, e) for e in lowpass_ids(hass)} == {dev.id}


async def test_name_option_on_a_device(hass: HomeAssistant):
    dev = device(hass)
    on_device(hass, "sensor.src", dev, "Kitchen power")
    events = watch_registry(hass)
    hass.states.async_set("sensor.src", "1", {**ATTRS, "friendly_name": "Météo-France Kitchen power"})
    await setup_lowpass(hass, sensors=[{"source": "sensor.src", "name": "Smooth power"}])
    await settle(hass)
    assert created(events) == ["sensor.smooth_power"] and renamed(events) == []
    assert hass.states.get("sensor.smooth_power").attributes["friendly_name"] == "Météo-France Smooth power"


@needs_recreate
async def test_recreate_entity_ids_on_a_device_gives_lp_id(hass: HomeAssistant):
    """"Recreate entity IDs" on a filtered entity on a device: still lp_src — never one
    composed from the device's name and the entity's."""
    dev = device(hass)
    on_device(hass, "sensor.src", dev, "Kitchen power")
    hass.states.async_set("sensor.src", "1", {**ATTRS, "friendly_name": "Météo-France Kitchen power"})
    await setup_lowpass(hass, sensors=[{"source": "sensor.src"}])
    reg = er.async_get(hass)
    assert reg.async_regenerate_entity_id(reg.async_get("sensor.lp_src")) == "sensor.lp_src"


# ------------------------------------------------------------------ harder paths


async def test_device_renamed(hass: HomeAssistant):
    """The device renamed by the user: the filtered entity's name follows, its entity_id
    does not move."""
    dev = device(hass)
    on_device(hass, "sensor.src", dev, "Kitchen power")
    hass.states.async_set("sensor.src", "1", {**ATTRS, "friendly_name": "Météo-France Kitchen power"})
    await setup_lowpass(hass, sensors=[{"source": "sensor.src"}])
    events = watch_registry(hass)
    dr.async_get(hass).async_update_device(dev.id, name_by_user="Villeveyrac")
    await settle(hass)
    hass.states.async_set("sensor.src", "2", {**ATTRS, "friendly_name": "Villeveyrac Kitchen power"})
    await settle(hass)
    assert created(events) == [] and renamed(events) == []
    assert hass.states.get("sensor.lp_src").attributes["friendly_name"] == "Villeveyrac Kitchen power (Filtered)"


async def test_source_moved_to_another_device(hass: HomeAssistant):
    """The source moved to another device: the filtered entity follows it at the next start,
    under the same entity_id."""
    dev1, dev2 = device(hass, "Sonde nord", "n"), device(hass, "Sonde sud", "s")
    on_device(hass, "sensor.src", dev1, "Température")
    hass.states.async_set("sensor.src", "1", {**ATTRS, "friendly_name": "Sonde nord Température"})
    await setup_lowpass(hass, sensors=[{"source": "sensor.src"}])
    events = watch_registry(hass)
    er.async_get(hass).async_update_entity("sensor.src", device_id=dev2.id)
    await settle(hass)
    await reload(hass)
    assert created(events) == [] and renamed(events) == []
    assert device_of(hass, "sensor.lp_src") == dev2.id
    assert hass.states.get("sensor.lp_src").attributes["friendly_name"] == "Sonde sud Température (Filtered)"


async def test_source_s_device_removed(hass: HomeAssistant):
    """The source's device removed (its integration gone): the filtered entity stays, under
    the same entity_id, and keeps filtering; at the next start it has no device."""
    dev = device(hass)
    on_device(hass, "sensor.src", dev, "Kitchen power")
    hass.states.async_set("sensor.src", "1", {**ATTRS, "friendly_name": "Météo-France Kitchen power"})
    await setup_lowpass(hass, sensors=[{"source": "sensor.src"}])
    events = watch_registry(hass)
    dr.async_get(hass).async_remove_device(dev.id)
    await settle(hass)
    er.async_get(hass).async_get_or_create("sensor", "demo", "src2", suggested_object_id="src")  # (kept, without device)
    hass.states.async_set("sensor.src", "5", {**ATTRS, "friendly_name": "Kitchen power"})
    await settle(hass)
    await reload(hass)
    assert renamed(events) == [] and "sensor.lp_src" in lowpass_ids(hass)
    assert [e for e in created(events) if e != "sensor.lp_src"] == []
    assert hass.states.get("sensor.lp_src").state not in ("unavailable", "unknown")


async def test_filtered_entity_renamed_by_the_user(hass: HomeAssistant):
    """The filtered entity renamed in the UI (its name, its entity_id): both kept, through a
    change of the source's name and a restart."""
    dev = device(hass)
    on_device(hass, "sensor.src", dev, "Kitchen power")
    hass.states.async_set("sensor.src", "1", {**ATTRS, "friendly_name": "Météo-France Kitchen power"})
    await setup_lowpass(hass, sensors=[{"source": "sensor.src"}])
    reg = er.async_get(hass)
    reg.async_update_entity("sensor.lp_src", name="Ma puissance", new_entity_id="sensor.ma_puissance")
    await settle(hass)
    events = watch_registry(hass)
    reg.async_update_entity("sensor.src", name="Four")
    hass.states.async_set("sensor.src", "2", {**ATTRS, "friendly_name": "Météo-France Four"})
    await settle(hass)
    await reload(hass)
    assert created(events) == [] and renamed(events) == []
    assert lowpass_ids(hass) == ["sensor.ma_puissance"]
    # the user's name, as Home Assistant shows it (alone, or after the device's on later versions)
    assert hass.states.get("sensor.ma_puissance").attributes["friendly_name"].endswith("Ma puissance")


async def test_broad_pattern_never_filters_its_own_entities_on_a_device(hass: HomeAssistant):
    """The filtered entities now sit on their sources' devices, among the sources: a broad
    pattern still never filters them (recognised by the registry's integration), through
    values, reloads and their renames."""
    dev = device(hass)
    for n in "abc":
        on_device(hass, f"sensor.power_{n}", dev, f"Power {n}")
        hass.states.async_set(f"sensor.power_{n}", "1", {**ATTRS, "friendly_name": f"Météo-France Power {n}"})
    events = watch_registry(hass)
    await setup_lowpass(hass, patterns=[{"match": "sensor.*"}, {"match": "sensor.lp_*", "tau": 5}])
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await settle(hass)
    er.async_get(hass).async_update_entity("sensor.lp_power_a", new_entity_id="sensor.power_a_smooth")
    for v in range(2, 8):
        for n in "abc":
            hass.states.async_set(f"sensor.power_{n}", str(v), {**ATTRS, "friendly_name": f"Météo-France Power {n}"})
        await settle(hass)
    for _ in range(2):
        await reload(hass)
    assert lowpass_ids(hass) == ["sensor.lp_power_b", "sensor.lp_power_c", "sensor.power_a_smooth"]
    assert sorted(created(events)) == ["sensor.lp_power_a", "sensor.lp_power_b", "sensor.lp_power_c"]
    assert renamed(events) == [("sensor.lp_power_a", "sensor.power_a_smooth")]         # the user's, only


async def test_explicit_chain_on_a_device(hass: HomeAssistant):
    """A filtered entity, on its source's device, filtered again explicitly: on that device
    too, lp_lp_src, and nothing more."""
    dev = device(hass)
    on_device(hass, "sensor.src", dev, "Kitchen power")
    hass.states.async_set("sensor.src", "1", {**ATTRS, "friendly_name": "Météo-France Kitchen power"})
    events = watch_registry(hass)
    await setup_lowpass(hass, sensors=[{"source": "sensor.src"}, {"source": "sensor.lp_src", "tau": 600}])
    for v in range(2, 6):
        hass.states.async_set("sensor.src", str(v), {**ATTRS, "friendly_name": "Météo-France Kitchen power"})
        await settle(hass)
    await reload(hass)
    assert sorted(created(events)) == ["sensor.lp_lp_src", "sensor.lp_src"] and renamed(events) == []
    assert device_of(hass, "sensor.lp_lp_src") == dev.id
    assert hass.states.get("sensor.lp_lp_src").attributes["friendly_name"] == "Météo-France Kitchen power (Filtered) (Filtered)"


async def test_attribute_pattern_on_a_device(hass: HomeAssistant):
    dev = device(hass, "Salon")
    er.async_get(hass).async_get_or_create("climate", "demo", "c", suggested_object_id="salon", device_id=dev.id, has_entity_name=True, original_name=None)
    events = watch_registry(hass)
    hass.states.async_set("climate.salon", "heat", {"friendly_name": "Salon", "current_temperature": 20.1})
    await setup_lowpass(hass, patterns=[{"match": "climate.*", "attribute": "current_temperature"}])
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await settle(hass)
    for v in range(2, 5):
        hass.states.async_set("climate.salon", "heat", {"friendly_name": "Salon", "current_temperature": 20 + v / 10})
        await settle(hass)
    await reload(hass)
    assert created(events) == ["sensor.lp_salon_current_temperature"] and renamed(events) == []
    st = hass.states.get("sensor.lp_salon_current_temperature")
    assert st.attributes["friendly_name"] == "Salon Current temperature (Filtered)"
    assert st.attributes["source"] == "climate.salon.current_temperature"
