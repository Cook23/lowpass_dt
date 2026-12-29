"""patterns: creation by entity_id pattern, cleanup, recursion guard (loader.py)."""
import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import entity_registry as er

from .conftest import setup_lowpass

ATTRS = {"unit_of_measurement": "W", "state_class": "measurement"}


def register_source(hass, object_id):
    """A source with a unique_id (most integrations): it is in the entity registry."""
    return er.async_get(hass).async_get_or_create("sensor", "demo", object_id, suggested_object_id=object_id).entity_id


async def start(hass):
    """The test core is already running: replay the startup scan."""
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()


async def restart(hass, run="next run"):
    """As at a restart of Home Assistant: a new run, and the scan of a new start (the entry
    reloaded: Home Assistant is running, the scan runs at once)."""
    hass.data["lowpass_dt_run"] = run
    entry = hass.config_entries.async_entries("lowpass_dt")[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()


def lowpass_ids(hass):
    return sorted(e.entity_id for e in er.async_get(hass).entities.values() if e.platform == "lowpass_dt")


async def test_startup_scan_creates_matching_entities(hass: HomeAssistant):
    for n in ("power_a", "power_b", "temp_c"):
        eid = register_source(hass, n)
        hass.states.async_set(eid, "10", ATTRS)
    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*", "tau": 30}])
    await start(hass)
    assert hass.states.get("sensor.lp_power_a") is not None
    assert hass.states.get("sensor.lp_power_b") is not None
    assert hass.states.get("sensor.lp_temp_c") is None


async def test_dynamic_creation_when_a_source_appears(hass: HomeAssistant):
    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*"}])
    await start(hass)
    hass.states.async_set("sensor.power_new", "5", ATTRS)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.lp_power_new") is not None


async def test_broad_pattern_does_not_filter_its_own_entities(hass: HomeAssistant):
    """A pattern such as sensor.* must not filter the filtered entities (it used to, in a
    chain lp_lp_lp_…, while a new entity was first registered under another id)."""
    eid = register_source(hass, "power_a")
    hass.states.async_set(eid, "10", ATTRS)
    await setup_lowpass(hass, patterns=[{"match": "sensor.*"}])
    await start(hass)
    for t in range(5):
        hass.states.async_set(eid, str(11 + t), ATTRS)
        await hass.async_block_till_done()
    assert lowpass_ids(hass) == ["sensor.lp_power_a"]


async def test_broad_pattern_skips_a_renamed_filtered_entity(hass: HomeAssistant):
    """The guard also knows a filtered entity the user renamed (by the registry)."""
    eid = register_source(hass, "power_a")
    hass.states.async_set(eid, "10", ATTRS)
    await setup_lowpass(hass, patterns=[{"match": "sensor.*"}])
    await start(hass)
    er.async_get(hass).async_update_entity("sensor.lp_power_a", new_entity_id="sensor.power_smooth")
    await hass.async_block_till_done()
    for t in range(3):
        hass.states.async_set(eid, str(20 + t), ATTRS)
        await hass.async_block_till_done()
    assert lowpass_ids(hass) == ["sensor.power_smooth"]


async def test_broad_pattern_is_safe_once_entities_are_registered(hass: HomeAssistant):
    """After a restart, the filtered entities are in the registry under their final id: the
    guard (platform == lowpass_dt) then works."""
    eid = register_source(hass, "power_a")
    er.async_get(hass).async_get_or_create("sensor", "lowpass_dt", "lowpass_dt::lp_power_a", suggested_object_id="lp_power_a")
    hass.states.async_set(eid, "10", ATTRS)
    await setup_lowpass(hass, patterns=[{"match": "sensor.*"}])
    await start(hass)
    for t in range(3):
        hass.states.async_set(eid, str(11 + t), ATTRS)
        await hass.async_block_till_done()
    assert lowpass_ids(hass) == ["sensor.lp_power_a"]


async def test_removed_explicit_entry_is_cleaned_up(hass: HomeAssistant):
    er.async_get(hass).async_get_or_create("sensor", "lowpass_dt", "lowpass_dt::lp_old", suggested_object_id="lp_old")
    hass.states.async_set("sensor.src", "1", ATTRS)
    hass.set_state(CoreState.starting)
    await setup_lowpass(hass, sensors=[{"source": "sensor.src"}])
    # the orphan is not attached to the config entry yet in this test: attach it
    reg = er.async_get(hass)
    entry = hass.config_entries.async_entries("lowpass_dt")[0]
    reg.async_update_entity("sensor.lp_old", config_entry_id=entry.entry_id)
    hass.set_state(CoreState.running)
    await start(hass)
    # the first start without it: kept, "no longer provided by the integration"
    assert "sensor.lp_old" in lowpass_ids(hass)
    assert "sensor.lp_src" in lowpass_ids(hass)
    # removed at the next restart
    await restart(hass)
    assert "sensor.lp_old" not in lowpass_ids(hass)
    assert "sensor.lp_src" in lowpass_ids(hass)


async def test_source_without_unique_id_is_kept_at_start(hass: HomeAssistant):
    """A source not in the entity registry (a YAML sensor without unique_id) is filtered,
    and its filtered entity survives the startup scan (it used to be removed from the
    registry at each start, and created again at the source's next state change)."""
    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*"}])
    hass.states.async_set("sensor.power_yaml", "5", ATTRS)        # no registry entry
    await hass.async_block_till_done()
    assert "sensor.lp_power_yaml" in lowpass_ids(hass)
    await start(hass)                                              # as at the next start
    assert "sensor.lp_power_yaml" in lowpass_ids(hass)


async def test_startup_scan_finds_source_without_unique_id(hass: HomeAssistant):
    hass.states.async_set("sensor.power_yaml", "5", ATTRS)
    hass.set_state(CoreState.starting)
    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*"}])
    hass.set_state(CoreState.running)
    await start(hass)
    assert hass.states.get("sensor.lp_power_yaml") is not None


async def test_non_numeric_source_is_not_filtered(hass: HomeAssistant):
    """A pattern also matches date or text sensors: they get no filtered entity."""
    eid = register_source(hass, "power_last_reset")
    hass.states.async_set(eid, "2026-10-10", {})
    hass.states.async_set("sensor.power_mode", "eco", {})
    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*"}])
    await start(hass)
    hass.states.async_set("sensor.power_mode", "boost", {})
    await hass.async_block_till_done()
    assert lowpass_ids(hass) == []


async def test_reload_after_start_scans_again(hass: HomeAssistant):
    """After a reload of the entry (Home Assistant already running), the scan runs at once:
    'homeassistant_started' will not fire again."""
    eid = register_source(hass, "power_a")
    hass.states.async_set(eid, "10", ATTRS)
    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*"}])
    await start(hass)
    entry = hass.config_entries.async_entries("lowpass_dt")[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    st = hass.states.get("sensor.lp_power_a")
    assert st is not None and st.state not in ("unavailable", "unknown")


async def test_setup_while_running_scans_at_once(hass: HomeAssistant):
    eid = register_source(hass, "power_a")
    hass.states.async_set(eid, "10", ATTRS)
    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*"}])
    assert hass.states.get("sensor.lp_power_a") is not None


async def test_guard_holds_whatever_entity_id_home_assistant_picks(hass: HomeAssistant, monkeypatch):
    """Even if Home Assistant ignored the entity_id the integration sets, and derived it from
    the friendly name instead (sensor.power_a_filtered, without the lp_ prefix), a broad
    pattern must not filter the filtered entity: the guard knows it by the entity registry
    (platform lowpass_dt), not by its entity_id."""
    from custom_components.lowpass_dt.sensor import LowpassDtSensor

    orig_init = LowpassDtSensor.__init__

    def init_without_entity_id(self, *args, **kwargs):
        orig_init(self, *args, **kwargs)
        self.entity_id = None

    monkeypatch.setattr(LowpassDtSensor, "__init__", init_without_entity_id)
    eid = register_source(hass, "power_a")
    hass.states.async_set(eid, "10", {**ATTRS, "friendly_name": "Power A"})
    await setup_lowpass(hass, patterns=[{"match": "sensor.*"}])
    await start(hass)
    for t in range(5):
        hass.states.async_set(eid, str(11 + t), {**ATTRS, "friendly_name": "Power A"})
        await hass.async_block_till_done()
    assert lowpass_ids(hass) == ["sensor.power_a_filtered"]


async def test_normal_operation_logs_no_warning(hass: HomeAssistant, caplog):
    """New entities, a broad pattern, restarts and publishing: nothing at WARNING level."""
    import logging

    caplog.set_level(logging.INFO)
    eid = register_source(hass, "power_a")
    hass.states.async_set(eid, "10", ATTRS)
    hass.states.async_set("sensor.src", "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": "sensor.src"}], patterns=[{"match": "sensor.*"}])
    await start(hass)
    for t in range(5):
        hass.states.async_set(eid, str(11 + t), ATTRS)
        hass.states.async_set("sensor.src", str(11 + t), ATTRS)
        await hass.async_block_till_done()
    entry = hass.config_entries.async_entries("lowpass_dt")[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    warnings = [r.getMessage() for r in caplog.records if r.name.startswith("custom_components.lowpass_dt") and r.levelno >= logging.WARNING]
    assert warnings == []


async def test_explicit_chaining_allowed_a_pattern_never_chains(hass: HomeAssistant):
    """A filtered entity named in sensors: is filtered again (wanted); a pattern matching
    it does not filter it (most likely a mistake)."""
    eid = register_source(hass, "power_a")
    hass.states.async_set(eid, "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": eid}, {"source": "sensor.lp_power_a"}], patterns=[{"match": "sensor.*"}])
    await start(hass)
    for t in range(3):
        hass.states.async_set(eid, str(11 + t), ATTRS)
        await hass.async_block_till_done()
    assert lowpass_ids(hass) == ["sensor.lp_lp_power_a", "sensor.lp_power_a"]
    assert hass.states.get("sensor.lp_lp_power_a").attributes["source"] == "sensor.lp_power_a"


# (the silence timers of the filtered entities are still running when the test ends)
@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_invalid_pattern_value_reported_once(hass: HomeAssistant, caplog):
    """An invalid value in a pattern is reported once, when the integration loads — it was
    reported again at each change of each of its sources (up to 1.4.1)."""
    import logging

    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*", "name": "x", "tau": -1}])
    assert "Invalid tau" in caplog.text and "Ignoring name" in caplog.text
    await start(hass)
    caplog.clear()
    for t in range(10):
        hass.states.async_set("sensor.power_a", str(10 + t), ATTRS)
        hass.states.async_set("sensor.power_b", str(20 + t), ATTRS)
        await hass.async_block_till_done()
    assert hass.states.get("sensor.lp_power_a") is not None
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING] == []


async def test_source_gone_entity_kept_one_restart_then_removed(hass: HomeAssistant):
    """A pattern source gone: its filtered entity is kept, not provided, at the first start
    without it (a source late to start keeps it), and removed at the next restart. Reloads
    of the integration in between do not count as restarts."""
    eid = register_source(hass, "power_a")
    hass.states.async_set(eid, "10", ATTRS)
    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*"}])
    await start(hass)
    assert lowpass_ids(hass) == ["sensor.lp_power_a"]
    er.async_get(hass).async_remove(eid)
    hass.states.async_remove(eid)
    await restart(hass, "run 2")
    assert lowpass_ids(hass) == ["sensor.lp_power_a"]
    assert er.async_get(hass).async_get("sensor.lp_power_a").options["lowpass_dt"]["absent_since_run"] == "run 2"
    await restart(hass, "run 2")                  # a reload, not a restart
    assert lowpass_ids(hass) == ["sensor.lp_power_a"]
    await restart(hass, "run 3")
    assert lowpass_ids(hass) == []


async def test_source_back_before_the_next_restart_keeps_its_entity(hass: HomeAssistant):
    """The source late to start comes back: same entity (its entity_id renamed by the user
    kept), no longer due for removal."""
    eid = register_source(hass, "power_a")
    hass.states.async_set(eid, "10", ATTRS)
    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*"}])
    await start(hass)
    er.async_get(hass).async_update_entity("sensor.lp_power_a", new_entity_id="sensor.my_power")
    await hass.async_block_till_done()
    er.async_get(hass).async_remove(eid)
    hass.states.async_remove(eid)
    await restart(hass, "run 2")
    assert "absent_since_run" in er.async_get(hass).async_get("sensor.my_power").options["lowpass_dt"]
    register_source(hass, "power_a")              # late, but back
    hass.states.async_set(eid, "11", ATTRS)
    await hass.async_block_till_done()
    assert lowpass_ids(hass) == ["sensor.my_power"]
    assert not er.async_get(hass).async_get("sensor.my_power").options.get("lowpass_dt")
    await restart(hass, "run 3")
    assert lowpass_ids(hass) == ["sensor.my_power"]


async def test_source_back_at_the_next_restart_clears_the_mark(hass: HomeAssistant):
    """The source back, but with no numeric value yet: not filtered again, so the entity is
    not created again — the startup scan keeps it (its source exists) and clears its mark;
    once the source has a value, the entity is back."""
    eid = register_source(hass, "power_a")
    hass.states.async_set(eid, "10", ATTRS)
    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*"}])
    await start(hass)
    er.async_get(hass).async_remove(eid)
    hass.states.async_remove(eid)
    await restart(hass, "run 2")
    assert "absent_since_run" in er.async_get(hass).async_get("sensor.lp_power_a").options["lowpass_dt"]
    register_source(hass, "power_a")
    hass.states.async_set(eid, "off", ATTRS)      # back, no numeric value: not filtered yet
    await hass.async_block_till_done()
    assert "absent_since_run" in er.async_get(hass).async_get("sensor.lp_power_a").options["lowpass_dt"]
    await restart(hass, "run 3")
    assert lowpass_ids(hass) == ["sensor.lp_power_a"]
    assert not er.async_get(hass).async_get("sensor.lp_power_a").options.get("lowpass_dt")
    await restart(hass, "run 4")
    assert lowpass_ids(hass) == ["sensor.lp_power_a"]
    hass.states.async_set(eid, "12", ATTRS)
    await hass.async_block_till_done()
    st = hass.states.get("sensor.lp_power_a")      # provided again: filtering from its last value
    assert st.state not in ("unavailable", "unknown") and not st.attributes.get("restored")


def absent_mark(hass, entity_id):
    return (er.async_get(hass).async_get(entity_id).options.get("lowpass_dt") or {}).get("absent_since_run")


async def gone(hass, eid):
    er.async_get(hass).async_remove(eid)
    hass.states.async_remove(eid)
    await hass.async_block_till_done()


async def back(hass, object_id, value="10"):
    eid = register_source(hass, object_id)
    hass.states.async_set(eid, value, ATTRS)
    await hass.async_block_till_done()


async def test_removal_mark_every_case(hass: HomeAssistant):
    """The mark's whole life: set at the first start without the source, cleared whenever
    the source is back, set again — counted from that start — when it is gone again."""
    await back(hass, "power_a")
    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*"}])
    await start(hass)
    assert absent_mark(hass, "sensor.lp_power_a") is None             # A: present, no mark

    # G: gone, back exactly at the restart (present at the scan) — kept, mark cleared
    await gone(hass, "sensor.power_a")
    await restart(hass, "run 2")
    assert absent_mark(hass, "sensor.lp_power_a") == "run 2"
    await back(hass, "power_a")
    await restart(hass, "run 3")
    assert lowpass_ids(hass) == ["sensor.lp_power_a"]
    assert absent_mark(hass, "sensor.lp_power_a") is None

    # I: gone, back while running, gone again before the restart — the old mark was
    # cleared, so this restart only marks it again, counted from now
    await gone(hass, "sensor.power_a")
    await restart(hass, "run 4")
    assert absent_mark(hass, "sensor.lp_power_a") == "run 4"
    await back(hass, "power_a", "11")
    assert absent_mark(hass, "sensor.lp_power_a") is None
    await gone(hass, "sensor.power_a")
    await restart(hass, "run 5")
    assert lowpass_ids(hass) == ["sensor.lp_power_a"]                 # not removed
    assert absent_mark(hass, "sensor.lp_power_a") == "run 5"          # H: a new mark

    # D: still gone at the next restart — removed
    await restart(hass, "run 6")
    assert lowpass_ids(hass) == []


async def test_explicit_sensor_without_source_is_never_marked(hass: HomeAssistant):
    """J: an explicit sensor is wanted by the user — kept whatever its source does."""
    await setup_lowpass(hass, sensors=[{"source": "sensor.power_a"}])
    await start(hass)
    for run in ("run 2", "run 3", "run 4"):
        await restart(hass, run)
        assert lowpass_ids(hass) == ["sensor.lp_power_a"]
        assert absent_mark(hass, "sensor.lp_power_a") is None


async def test_pattern_removed_from_the_configuration(hass: HomeAssistant):
    """L: the pattern leaves the configuration, its source still there: marked at the next
    start, removed at the one after."""
    from .conftest import setup_lowpass as _setup

    await back(hass, "power_a")
    await _setup(hass, patterns=[{"match": "sensor.power_*"}])
    await start(hass)
    entry = hass.config_entries.async_entries("lowpass_dt")[0]
    hass.config_entries.async_update_entry(entry, data={"patterns": [{"match": "sensor.other_*"}]})
    await restart(hass, "run 2")
    assert lowpass_ids(hass) == ["sensor.lp_power_a"]
    assert absent_mark(hass, "sensor.lp_power_a") == "run 2"
    await restart(hass, "run 3")
    assert lowpass_ids(hass) == []



async def test_source_unknown_at_start_waits_for_a_number(hass: HomeAssistant):
    """A source not ready at the start (unknown) gets no filtered entity until it has a
    number: a text sensor not initialised yet used to get one, kept for ever."""
    eid = register_source(hass, "power_mode")
    hass.states.async_set(eid, "unknown", {})
    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*"}])
    await start(hass)
    assert lowpass_ids(hass) == []
    hass.states.async_set(eid, "eco", {})
    await hass.async_block_till_done()
    assert lowpass_ids(hass) == []
    hass.states.async_set(eid, "12", ATTRS)                     # a number after all
    await hass.async_block_till_done()
    assert lowpass_ids(hass) == ["sensor.lp_power_mode"]


async def test_source_unknown_at_restart_keeps_its_filtered_entity(hass: HomeAssistant):
    """A source late at a restart (unknown), already filtered before: its entity is
    provided at once, as before."""
    eid = register_source(hass, "power_a")
    hass.states.async_set(eid, "10", ATTRS)
    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*"}])
    await start(hass)
    hass.states.async_set(eid, "unknown", ATTRS)
    await restart(hass, "run 2")
    assert lowpass_ids(hass) == ["sensor.lp_power_a"]
    assert absent_mark(hass, "sensor.lp_power_a") is None
    assert hass.states.get("sensor.lp_power_a").state not in ("unavailable", "unknown")



async def test_pattern_limit_counts_every_creation_and_keeps_existing_entities(hass: HomeAssistant, monkeypatch, caplog):
    """MAX_PATTERN_ENTITIES per pattern, at the start and for sources appearing later
    alike (the later ones had a count of their own). Past the limit, the startup scan goes
    on: an existing filtered entity whose source is there is never marked for removal."""
    from custom_components.lowpass_dt import loader

    for n in "abcde":
        hass.states.async_set(register_source(hass, f"power_{n}"), "10", ATTRS)
    monkeypatch.setattr(loader, "MAX_PATTERN_ENTITIES", 5)
    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*"}])
    await start(hass)
    assert len(lowpass_ids(hass)) == 5

    monkeypatch.setattr(loader, "MAX_PATTERN_ENTITIES", 3)
    await restart(hass, "run 2")
    await restart(hass, "run 3")
    assert len(lowpass_ids(hass)) == 5                                 # none marked, none removed
    assert all(absent_mark(hass, e) is None for e in lowpass_ids(hass))
    assert "reached its limit" in caplog.text

    caplog.clear()
    hass.states.async_set("sensor.power_f", "10", ATTRS)               # appears later: over the limit
    await hass.async_block_till_done()
    assert "sensor.lp_power_f" not in lowpass_ids(hass)
    assert "reached its limit" not in caplog.text                     # (reported once, at the scan)


async def test_two_entries_on_one_source_with_names_of_their_own(hass: HomeAssistant, caplog):
    """Two sensors: entries on the same source, each with a name of its own: two filters
    (only the last one was created, with no message)."""
    hass.states.async_set("sensor.src", "10", ATTRS)
    await setup_lowpass(hass, sensors=[
        {"source": "sensor.src", "tau": 30, "name": "Fast"},
        {"source": "sensor.src", "tau": 600, "name": "Slow"},
    ])
    assert lowpass_ids(hass) == ["sensor.fast", "sensor.slow"]
    ents = hass.data["entity_components"]["sensor"]
    assert ents.get_entity("sensor.fast").cfg.tau == 30 and ents.get_entity("sensor.slow").cfg.tau == 600
    assert "same filtered entity" not in caplog.text


@pytest.mark.parametrize(
    "second",
    [
        {"source": "sensor.src", "tau": 600},                   # no name
        {"source": "sensor.src", "tau": 600, "name": "Fast"},   # the same name
    ],
)
async def test_two_entries_on_one_source_without_names_of_their_own(hass: HomeAssistant, caplog, second):
    """Without a name of its own, the second entry would be the same filtered entity: the
    first one is kept, the other reported."""
    hass.states.async_set("sensor.src", "10", ATTRS)
    first = {"source": "sensor.src", "tau": 30, **({"name": "Fast"} if "name" in second else {})}
    await setup_lowpass(hass, sensors=[first, second])
    assert len(lowpass_ids(hass)) == 1
    assert hass.data["entity_components"]["sensor"].get_entity(lowpass_ids(hass)[0]).cfg.tau == 30
    assert "same filtered entity" in caplog.text


async def test_sources_of_two_domains_with_one_object_id(hass: HomeAssistant, caplog):
    """sensor.x and input_number.x give the same filtered entity: the second is reported
    (Home Assistant used to drop it, with an error of its own); a unique_id makes it a
    filter of its own."""
    hass.states.async_set("sensor.x", "10", ATTRS)
    hass.states.async_set("input_number.x", "20", {})
    await setup_lowpass(hass, sensors=[{"source": "sensor.x"}, {"source": "input_number.x"}])
    assert lowpass_ids(hass) == ["sensor.lp_x"]
    assert "same filtered entity" in caplog.text
    assert "does not generate unique IDs" not in caplog.text


async def test_sources_of_two_domains_with_a_unique_id(hass: HomeAssistant, caplog):
    hass.states.async_set("sensor.x", "10", ATTRS)
    hass.states.async_set("input_number.x", "20", {})
    await setup_lowpass(hass, sensors=[{"source": "sensor.x"}, {"source": "input_number.x", "unique_id": "lp_number_x"}])
    assert len(lowpass_ids(hass)) == 2
    assert "same filtered entity" not in caplog.text


async def test_yaml_changed_between_two_starts(hass: HomeAssistant):
    """The YAML changed while Home Assistant was stopped: the entry takes the new one."""
    from homeassistant.setup import async_setup_component
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    MockConfigEntry(domain="lowpass_dt", source="import", unique_id="lowpass_dt", data={"sensors": [{"source": "sensor.src", "tau": 30}]}).add_to_hass(hass)
    hass.states.async_set("sensor.src", "10", ATTRS)
    assert await async_setup_component(hass, "lowpass_dt", {"lowpass_dt": {"sensors": [{"source": "sensor.src", "tau": 600}]}})
    await hass.async_block_till_done()
    assert hass.data["entity_components"]["sensor"].get_entity("sensor.lp_src").cfg.tau == 600


async def test_yaml_section_removed(hass: HomeAssistant):
    """lowpass_dt: removed from the YAML: its entry, and its entities, go."""
    from homeassistant.setup import async_setup_component
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    MockConfigEntry(domain="lowpass_dt", source="import", unique_id="lowpass_dt", data={"sensors": [{"source": "sensor.src"}]}).add_to_hass(hass)
    hass.states.async_set("sensor.src", "10", ATTRS)
    assert await async_setup_component(hass, "lowpass_dt", {})
    await hass.async_block_till_done()
    assert hass.config_entries.async_entries("lowpass_dt") == []
    assert hass.states.get("sensor.lp_src") is None


async def test_broad_pattern_over_a_source_on_a_device(hass: HomeAssistant):
    """A broad pattern over a source on a device: one filtered entity, on that device, named
    within it — never filtered again (no lp_lp_…), through a rename and restarts."""
    from homeassistant.helpers import device_registry as dr
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain="demo")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("demo", "d")}, name="Météo-France")
    reg = er.async_get(hass)
    reg.async_get_or_create("sensor", "demo", "p", suggested_object_id="villeveyrac_pressure", device_id=device.id, has_entity_name=True, original_name="Pression atmosphérique")
    eid = "sensor.villeveyrac_pressure"
    hass.states.async_set(eid, "1013", {**ATTRS, "friendly_name": "Météo-France Pression atmosphérique"})
    await setup_lowpass(hass, patterns=[{"match": "sensor.*"}])
    await start(hass)
    for k in range(20):
        hass.states.async_set(eid, str(1013 + k / 10), {**ATTRS, "friendly_name": "Météo-France Pression atmosphérique"})
        await hass.async_block_till_done()
    reg.async_update_entity(eid, name="Pression")
    hass.states.async_set(eid, "1015", {**ATTRS, "friendly_name": "Météo-France Pression"})
    await hass.async_block_till_done()
    for run in ("run 2", "run 3"):
        await restart(hass, run)
        hass.states.async_set(eid, "1016", {**ATTRS, "friendly_name": "Météo-France Pression"})
        await hass.async_block_till_done()
    assert lowpass_ids(hass) == ["sensor.lp_villeveyrac_pressure"]
    assert reg.async_get("sensor.lp_villeveyrac_pressure").device_id == device.id
    assert hass.states.get("sensor.lp_villeveyrac_pressure").attributes["friendly_name"] == "Météo-France Pression (Filtered)"


# ------------------------------------------------------------------ invalid items


@pytest.mark.parametrize("item", ["sensor.a", {}, {"source": 3}, {"source": "a"}])
async def test_invalid_sensor_item_is_skipped_with_a_warning(hass: HomeAssistant, caplog, item):
    hass.states.async_set("sensor.b", "10", ATTRS)
    await setup_lowpass(hass, sensors=[item, {"source": "sensor.b"}])
    assert lowpass_ids(hass) == ["sensor.lp_b"]
    assert "sensors[]: invalid" in caplog.text


@pytest.mark.parametrize("item", ["sensor.*", {}, {"match": 3}, {"match": ""}])
async def test_invalid_pattern_item_is_skipped_with_a_warning(hass: HomeAssistant, caplog, item):
    hass.states.async_set("sensor.b", "10", ATTRS)
    await setup_lowpass(hass, patterns=[item, {"match": "sensor.b"}])
    assert lowpass_ids(hass) == ["sensor.lp_b"]
    assert "patterns[]: invalid" in caplog.text


# ------------------------------------------------------------------ which pattern, when


@pytest.mark.parametrize("at_start", [True, False])
async def test_first_matching_pattern_applies(hass: HomeAssistant, at_start):
    """At the start and for a source appearing later alike."""
    if at_start:
        hass.states.async_set("sensor.power_a", "10", ATTRS)
    await setup_lowpass(hass, patterns=[{"match": "sensor.power_*", "tau": 30}, {"match": "sensor.*", "tau": 600}])
    if not at_start:
        hass.states.async_set("sensor.power_a", "10", ATTRS)
        await hass.async_block_till_done()
    assert lowpass_ids(hass) == ["sensor.lp_power_a"]
    assert hass.data["entity_components"]["sensor"].get_entity("sensor.lp_power_a").cfg.tau == 30


@pytest.mark.parametrize("at_start", [True, False])
async def test_explicit_entry_wins_over_a_pattern(hass: HomeAssistant, at_start):
    if at_start:
        hass.states.async_set("sensor.a", "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": "sensor.a", "tau": 30}], patterns=[{"match": "sensor.*", "tau": 600}])
    hass.states.async_set("sensor.a", "11", ATTRS)
    await hass.async_block_till_done()
    assert lowpass_ids(hass) == ["sensor.lp_a"]
    assert hass.data["entity_components"]["sensor"].get_entity("sensor.lp_a").cfg.tau == 30


async def test_loaded_while_home_assistant_starts(hass: HomeAssistant):
    """The explicit entries at once; the patterns only once Home Assistant has started, even
    for a source that changes before."""
    hass.set_state(CoreState.starting)
    hass.states.async_set("sensor.a", "10", ATTRS)
    hass.states.async_set("sensor.b", "10", ATTRS)
    await setup_lowpass(hass, sensors=[{"source": "sensor.a"}], patterns=[{"match": "sensor.b"}])
    hass.states.async_set("sensor.b", "11", ATTRS)
    await hass.async_block_till_done()
    assert lowpass_ids(hass) == ["sensor.lp_a"]
    hass.set_state(CoreState.running)
    await start(hass)
    assert lowpass_ids(hass) == ["sensor.lp_a", "sensor.lp_b"]


async def test_sources_of_two_domains_with_a_name(hass: HomeAssistant, caplog):
    hass.states.async_set("sensor.x", "10", ATTRS)
    hass.states.async_set("input_number.x", "20", {})
    await setup_lowpass(hass, sensors=[{"source": "sensor.x"}, {"source": "input_number.x", "name": "Other"}])
    assert lowpass_ids(hass) == ["sensor.lp_x", "sensor.other"]
    assert "same filtered entity" not in caplog.text


@pytest.mark.parametrize("match", ["input_number.*", "*"])
async def test_pattern_on_another_domain_than_sensor(hass: HomeAssistant, match):
    """Filtered from the start, still after restarts with no change of the source, and for a
    source appearing later; a source that is no number never."""
    hass.states.async_set("input_number.x", "20", {})
    hass.states.async_set("input_number.text", "off", {})
    hass.states.async_set("light.lamp", "on", {})
    await setup_lowpass(hass, patterns=[{"match": match}])
    assert lowpass_ids(hass) == ["sensor.lp_x"]
    for run in ("run 2", "run 3"):
        await restart(hass, run)
        assert lowpass_ids(hass) == ["sensor.lp_x"]
        assert hass.states.get("sensor.lp_x").state == "20.0"
    hass.states.async_set("input_number.y", "5", {})
    await hass.async_block_till_done()
    assert lowpass_ids(hass) == ["sensor.lp_x", "sensor.lp_y"]


async def test_broad_pattern_takes_the_sensors_first(hass: HomeAssistant, monkeypatch):
    """Within the limit of a pattern, and when two sources give the same filtered entity."""
    monkeypatch.setattr("custom_components.lowpass_dt.loader.MAX_PATTERN_ENTITIES", 2)
    for eid in ("input_number.a", "input_number.b", "number.c", "sensor.a", "sensor.z"):
        hass.states.async_set(eid, "20", {})
    await setup_lowpass(hass, patterns=[{"match": "*"}])
    assert lowpass_ids(hass) == ["sensor.lp_a", "sensor.lp_z"]
    assert hass.states.get("sensor.lp_a").attributes["source"] == "sensor.a"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("at_start", [True, False])
async def test_which_entry_applies(hass: HomeAssistant, at_start, reverse):
    """The README's example (Which entry applies): one entry only, its settings never added
    to another's; an attribute apart from the state."""
    names = ("wind_direction", "outdoor_temperature", "humidity")

    async def values(v):
        for n in names:
            hass.states.async_set(f"sensor.ecowitt_{n}", v, {**ATTRS, "level": 5})
        await hass.async_block_till_done()

    if at_start:
        await values("10")
    patterns = [
        {"match": "sensor.ecowitt_*_temperature", "tau": 1200, "min_source": -30},
        {"match": "sensor.ecowitt_*", "tau": 600, "round": 1},
    ]
    await setup_lowpass(
        hass,
        suffix="*",
        sensors=[{"source": "sensor.ecowitt_wind_direction", "tau": 300}],
        patterns=(patterns[::-1] if reverse else patterns) + [{"match": "sensor.ecowitt_*", "attribute": "level", "tau": 7}],
    )
    await values("11")
    get = hass.data["entity_components"]["sensor"].get_entity
    got = {n: (c.tau, c.min_source, c.rounding, c.suffix) for n in names for c in [get(f"sensor.lp_ecowitt_{n}").cfg]}
    assert got == {
        "wind_direction": (300, None, None, "*"),
        "outdoor_temperature": (600, None, 1, "*") if reverse else (1200, -30, None, "*"),
        "humidity": (600, None, 1, "*"),
    }
    assert {get(f"sensor.lp_ecowitt_{n}_level").cfg.tau for n in names} == {7}
    assert len(lowpass_ids(hass)) == 6
