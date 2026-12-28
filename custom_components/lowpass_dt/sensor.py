from __future__ import annotations

import logging

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback, Event
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.restore_state import ExtraStoredData
from homeassistant.util import dt as dt_util

from .attributes import attribute_at, attribute_value, derived_attributes, is_circular_attribute, is_not_around_a_circle
from .config import (
    LowpassCfg,
    CfgMeta,
    parse_state,
    slugify_name,
    entry_own_part,
    name_in_device,
    source_display_name,
    source_own_name,
)

from .const import ABSENT_SINCE_RUN, DOMAIN
from .filter import LowpassCore
from .injector import TauInjector
from .publisher import Publisher

_LOGGER = logging.getLogger(__name__)

_MISSING = object()

# state_class inferred from the device_class, when the source has none
_MEASUREMENT_DEVICE_CLASSES = (
    "power",
    "current",
    "voltage",
    "temperature",
    "humidity",
    "pressure",
    "frequency",
    "signal_strength",
)
_TOTAL_DEVICE_CLASSES = ("energy", "gas", "water")

# total_increasing: a drop of more than this share of the value before is a reset of the
# meter — Home Assistant's rule for its statistics (sensor/recorder.py, reset_detected) —
_RESET_SHARE = 0.1
# ...plus this many steps of the output's rounding, at most _RESET_MARGIN_MAX (source's unit)
_RESET_MARGIN_STEPS = 10
_RESET_MARGIN_MAX = 1.0


# ------------------------------------------------------------
# Setup entry (wrapper): delegated to loader.py
# ------------------------------------------------------------
async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities,
) -> None:
    from .loader import async_setup_entry_loader  # local import avoids circular import

    await async_setup_entry_loader(
        hass,
        entry,
        async_add_entities,
        sensor_cls=LowpassDtSensor,
    )

# ------------------------------------------------------------
# Extra-data
# ------------------------------------------------------------
class LowpassExtraData(ExtraStoredData):

    def __init__(self, data: dict):
        self._data = data

    def as_dict(self) -> dict:
        return self._data

    @classmethod
    def from_dict(cls, data: dict):
        return cls(data)

# ------------------------------------------------------------
# Low-pass sensor entity with tau injection and HA-native restore
# ------------------------------------------------------------
class LowpassDtSensor(SensorEntity, RestoreEntity):
    """Time-aware low-pass filter with optional tau injection."""

    _attr_should_poll = False

    def __init__(
        self,
        hass: HomeAssistant,
        cfg: LowpassCfg,
        meta: CfgMeta,
    ) -> None:

        self.hass = hass
        self.cfg = cfg

        self.core = LowpassCore(cfg)
        self.publisher = Publisher(self, cfg, self.core)

        self._last_source_value = None
        self._restored_silence_source = None

        # circular: period of the restored filter state, whether the current one was
        # auto-detected, and whether the entity is running (see _resolve_auto_circular)
        self._restored_circular = None
        self._restored_silence_shown = False
        self._circular_from_auto = False
        self._running = False

        self.injector = TauInjector(
            hass,
            cfg,
            self.core,
            lambda: self.held_value,
            self.publisher.publish_injected,
            self.publisher.publish_tracked,
        )

        self._unsub_source = None
        self._unsub_name = None

        # ------------------------------------------------------------
        # Decide name_final, slug, use_name_mode
        # ------------------------------------------------------------
        object_id_src = (
            cfg.source.split(".", 1)[1]
            if "." in cfg.source
            else cfg.source
        )

        name_final = meta.name_final
        slug = meta.slug
        use_name = meta.use_name

        self._attr_unique_id = meta.unique_id
        self.unique_id_seed = meta.unique_id_seed

        # ------------------------------------------------------------
        # ENTITY_ID
        # ------------------------------------------------------------
        # Set before the entity is added: Home Assistant takes it as the entity_id of a
        # new registry entry, and keeps the registered one (renamed by the user, or
        # suffixed on a collision) for an existing entry.
        if use_name:
            object_id = slug
        else:
            object_id = f"{cfg.prefix}{object_id_src}"
            if cfg.attribute:
                # (a sub-attribute's path, forecast.0.temperature: forecast_0_temperature)
                object_id = f"{object_id}_{slugify_name(cfg.attribute)}"

        self.entity_id = f"sensor.{object_id}"
        self._object_id = object_id

        # ------------------------------------------------------------
        # FRIENDLY NAME
        # ------------------------------------------------------------
        self._attr_name = name_final
        self._use_name_mode = use_name

        # ------------------------------------------------------------
        # DEVICE: the source's, as Home Assistant's own helpers (derivative…) link theirs —
        # the filtered entity named within it, Home Assistant putting its name in front
        # ------------------------------------------------------------
        self._on_source_device = self._link_to_source_device()
        if self._on_source_device:
            self._attr_has_entity_name = True
            if not use_name:
                self._attr_name = self._name_in_device()

        # ------------------------------------------------------------
        # ATTRIBUTES
        # ------------------------------------------------------------

        self._attr_native_unit_of_measurement = None
        self._attr_state_class = None
        self._attr_device_class = None
        self._attr_native_value = None
        self._attr_extra_state_attributes = {}

    def _link_to_source_device(self) -> bool:
        """Link the entity to its source's device, if it has one (an attribute's source: its
        entity's). Home Assistant 2025.10 on: the entity's device_entry, the device left as
        it is; before: a device_info linking to it."""
        if er.async_get(self.hass).async_get(self.cfg.source) is None:
            return False
        try:
            from homeassistant.helpers.device import async_entity_id_to_device
        except ImportError:
            from homeassistant.helpers.device import async_device_info_to_link_from_entity

            self._attr_device_info = async_device_info_to_link_from_entity(self.hass, self.cfg.source)
            return self._attr_device_info is not None
        self.device_entry = async_entity_id_to_device(self.hass, self.cfg.source)
        return self.device_entry is not None

    def _name_in_device(self) -> str:
        return name_in_device(entry_own_part(er.async_get(self.hass).async_get(self.cfg.source)), self.cfg)

    def write_output(self, value, attributes) -> None:
        """The value and attributes the publisher decided, written to Home Assistant."""
        self._attr_native_value = value
        self._attr_extra_state_attributes = attributes
        self.async_write_ha_state()

    @property
    def held_value(self):
        """The value in effect while the source is silent: its last value, or 0 once
        silence: zero shows it."""
        return 0.0 if self.publisher.holds_zero() else self._last_source_value

    # ------------------------------------------------------------
    # Source value (numeric extraction with unit detection)
    # ------------------------------------------------------------
    def _source_value(self, state):
        """Numeric value and optional unit of the source — its state, or its attribute —,
        within min_source and max_source. The one place where the source is read: everything
        after it takes a value ignored (None) as a source unknown."""
        if self.cfg.attribute:
            value, unit = attribute_value(self.cfg.source, self.cfg.attribute, state.attributes)
        else:
            value, unit = parse_state(state.state)
        return self.cfg.in_range(value), unit

    def _source_attributes(self, attrs) -> dict:
        """What the entity takes from the source: its attributes, or for an attribute
        source, the unit, device_class and state_class derived for that attribute."""
        if self.cfg.attribute:
            return derived_attributes(
                self.hass.config.units.temperature_unit,
                self.cfg.source,
                self.cfg.attribute,
                attrs,
                unit=self.cfg.unit,
                device_class=self.cfg.device_class,
            )
        return attrs

    def _apply_overrides(self) -> None:
        """unit, device_class and state_class set in the configuration win over the source's."""
        cfg = self.cfg
        if cfg.unit is not None:
            self._attr_native_unit_of_measurement = cfg.unit
        if cfg.device_class is not None:
            self._attr_device_class = None if cfg.device_class == "none" else cfg.device_class
        if cfg.state_class is not None:
            self._attr_state_class = None if cfg.state_class == "none" else cfg.state_class


    # ------------------------------------------------------------
    # Add to HA
    # ------------------------------------------------------------
    async def async_added_to_hass(self) -> None:
        """Restore internal state and register listeners."""

        # ------------------------------------------------------------
        # HA-native restore
        # ------------------------------------------------------------

        await super().async_added_to_hass()

        # (the entity can be removed and added again, when its entity_id is changed)
        self.injector.start()

        # Provided again: no longer due for removal (see loader.py, CLEANUP)
        reg_entry = self.registry_entry
        if reg_entry is not None and (reg_entry.options.get(DOMAIN) or {}).get(ABSENT_SINCE_RUN) is not None:
            er.async_get(self.hass).async_update_entity_options(self.entity_id, DOMAIN, {})

        # ------------------------------------------------------------
        # Restore extra_data
        # ------------------------------------------------------------
        data = await self.async_get_last_extra_data()

        if data:
            self._restore_internal_state(data.as_dict())
        else:
            if self.entity_id == f"sensor.{self._object_id}":
                _LOGGER.info("context lost or new entity for %r (empty filter state).", self.entity_id)

        # ------------------------------------------------------------
        # Exclude HA down time from stats
        # ------------------------------------------------------------
        self.injector.source_just_resumed = True
        self.publisher.output_just_resumed = True

        # ------------------------------------------------------------
        # Restore last visible state (robust + immediate write)
        # ------------------------------------------------------------
        last_state = await self.async_get_last_state()
        src = self.hass.states.get(self.cfg.source)

        restore_attrs = last_state.attributes if last_state else {}

        if src is not None:
            val, unit = self._source_value(src)
            if val is not None:
                self._last_source_value = val
                if unit:
                    self._attr_native_unit_of_measurement = unit

        # Source may be unknown/unavailable but attributes can still exist
        source_attrs = {}
        if src is not None and isinstance(src.attributes, dict):
            source_attrs = src.attributes
        source_attrs = self._source_attributes(source_attrs)

        # ---- UNIT ----
        unit = restore_attrs.get("unit_of_measurement")
        if not unit:
            unit = source_attrs.get("unit_of_measurement")
        if unit:
            self._attr_native_unit_of_measurement = unit

        # ---- STATE CLASS ----
        state_class = restore_attrs.get("state_class")
        if not state_class:
            state_class = source_attrs.get("state_class")
        if state_class:
            self._attr_state_class = state_class

        self._apply_overrides()
        self._resolve_auto_circular()

        if self.core.period is not None and self._attr_state_class == "total_increasing":
            _LOGGER.warning(
                "Sensor %s configured as circular (period=%s) but state_class=total_increasing. Disabling circular mode.",
                self.entity_id,
                self.core.period,
            )
            self.core.set_period(None)

        # A restored filter state computed with another period (circular just turned on
        # or off — by the automatic detection after an upgrade, for instance) has a
        # meaningless mean and σ for the new mode: σ of a wind direction averaged as a
        # plain number reaches ~150°, which would hold the adaptive deadband wide open
        # for hours. Restart the statistics instead.
        if data:
            prev = self._restored_circular
            if prev is _MISSING:
                prev = None if self._circular_from_auto else self.core.period
            if prev != self.core.period:
                self._reset_circular_stats(prev)

        # ---- DEVICE CLASS ----
        device_class = restore_attrs.get("device_class")
        if not device_class:
            device_class = source_attrs.get("device_class")
        if device_class:
            self._attr_device_class = device_class
        self._apply_overrides()

        # ---- VALUE ----
        if last_state and last_state.state not in ("unknown", "unavailable"):
            try:
                self._attr_native_value = float(last_state.state)
            except (ValueError, TypeError):
                pass

        # Keep the full-precision filter state restored from extra data,
        # the published (rounded) value is only a fallback
        if self.core.y is None:
            self.core.y = self._attr_native_value

        if self.core.y is None and self._last_source_value is not None:
            self.core.y = self._last_source_value
            self._attr_native_value = self._last_source_value

        # ---- total_increasing reset while Home Assistant was stopped ----
        # (the same rule as at a sample: a strong drop is a reset — without it, every value
        # below the restored total would be held back until the meter passes it again)
        if self._last_source_value is not None and self._is_reset(self._last_source_value, self.core.x_prev):
            self.core.y = self._last_source_value
            self.core.x_prev = self._last_source_value
            self.publisher.reset_pending = True

        # ---- SOURCE WITHOUT A VALUE AT STARTUP ----
        # (unavailable, or not created yet: its last known value is held, as during a
        # silence while running — the output used to stay where it was, never converging)
        startup_sample = self._last_source_value is not None
        if not startup_sample:
            # (silence: zero shown, the filter holds 0: the source's own last value is saved apart)
            last_known = self._restored_silence_source
            if last_known is None:
                last_known = self.core.x_prev
            if last_known is not None:
                self._last_source_value = last_known

        # ---- SILENCE VALUE SHOWN BEFORE THE RESTART ----
        # (silence: zero / unknown, the source still at the value it fell silent on: the
        # silence goes on — 0 or unknown again, not the plateau's value for a moment)
        silence_shown = self._restored_silence_shown
        if silence_shown is None and last_state is not None:
            silence_shown = (
                (self.cfg.silence == "unknown" and last_state.state == "unknown")
                or (self.cfg.silence in ("zero", "0") and last_state.state in ("0", "0.0"))
            )
        silence_source = self._restored_silence_source
        if silence_source is None:
            silence_source = self.core.x_prev      # (saved before 1.4.4: x_prev was that value)
        if silence_shown and self._last_source_value == silence_source:
            self.publisher.clamped_to_source = True
            self.publisher.silence_shown = True
            self.publisher.silence_source = silence_source
            if self.publisher.holds_zero():
                self.core.y = 0.0
                self.core.x_prev = 0.0
            # (the same value as before the restart: not a new sample)
            startup_sample = False

        # ---- HA DOWNTIME (ZOH) ----
        # The source value read at startup is a real sample: the downtime is
        # weighted on the last value known before shutdown, and the startup
        # value only takes effect from now on.
        if startup_sample:
            self.core.update_from_source(self._last_source_value, dt_util.utcnow().timestamp())

        # ---- SOURCE via EXTRA_STATE ----
        # (what the filter reads: the source, or the source and its attribute written as in
        # the configuration, climate.salon.current_temperature)
        self._attr_extra_state_attributes["source"] = self.cfg.key

        # ---- WRITE IMMEDIATELY IF VALUE OR STRUCTURE EXISTS ----
        if (
            self._attr_native_unit_of_measurement
            or self._attr_state_class
            or self._attr_device_class
            or self._attr_native_value is not None
        ):
            self.async_write_ha_state()
        else:
            _LOGGER.info(
                "restore failed for %r — no value and no structural attributes (restore=%s, source=%s)",
                self.entity_id,
                list(restore_attrs.keys()) if restore_attrs else [],
                list(source_attrs.keys()) if source_attrs else [],
            )

        # ------------------------------------------------------------
        # Dynamic naming only when name mode is not active
        # ------------------------------------------------------------
        if not self._use_name_mode:

            # (kept for the entity's life: the source can be renamed at any time; the state is
            # written only when the name changes, never at each value of the source)
            @callback
            def _update_name(_event):
                st2 = self.hass.states.get(self.cfg.source)
                if st2 is None:
                    return
                base2 = (st2.attributes or {}).get("friendly_name")
                if not base2 or base2.startswith("sensor."):
                    return
                if self._on_source_device:
                    name = self._name_in_device()
                else:
                    name = source_display_name(source_own_name(self.hass, self.cfg.source, base2), self.cfg)
                if name != self._attr_name:
                    self._attr_name = name
                    self.async_write_ha_state()

            self._unsub_name = async_track_state_change_event(
                self.hass,
                [self.cfg.source],
                _update_name,
            )

        # ------------------------------------------------------------
        # Source state listener
        # ------------------------------------------------------------
        self._unsub_source = async_track_state_change_event(
            self.hass,
            [self.cfg.source],
            self._handle_source_event,
        )

        # simulate silence timer expiration after restore
        if self.core.y is not None and self._last_source_value is not None:
            if self.injector.dt_mean is not None:
                self.injector.restart_silence_timer()
            else:
                self.injector.detect_silence_soon()
        else:
            _LOGGER.debug("no source or output value for %s source=%s", self.entity_id, self.cfg.source)


        self._running = True

        _LOGGER.debug("entity added: %s source=%s", self.entity_id, self.cfg.source)

    # ------------------------------------------------------------
    # Remove from HA
    # ------------------------------------------------------------
    async def async_will_remove_from_hass(self) -> None:
        """Cleanup listeners and timers on unload."""
        if self._unsub_source:
            self._unsub_source()
            self._unsub_source = None
        if self._unsub_name:
            self._unsub_name()
            self._unsub_name = None
        self.injector.stop()

    # ------------------------------------------------------------
    # Restore internal engine state (HA-native)
    # ------------------------------------------------------------
    def _restore_internal_state(self, data):

        core = self.core
        inj = self.injector
        pub = self.publisher

        # Low-pass core state
        lp = data.get("low_pass", {})
        core.y = lp.get("y")
        core.t_prev = lp.get("t_prev")
        core.x_prev = lp.get("x_prev")
        # (circular: the mean's vector; absent before 1.4.5, taken again from y)
        core.y_vec = lp.get("y_vec")
        pub.time_last_pub = lp.get("time_last_pub")
        # (period the saved state was computed with; key absent before v1.3.17)
        self._restored_circular = lp.get("circular", _MISSING)
        # (None: saved before 1.4.2, told from the restored state below)
        self._restored_silence_shown = lp.get("silence_shown")
        self._restored_silence_source = lp.get("silence_source")
        # (min_source, max_source set or changed since: the source's value saved is taken
        # within them — except the 0 held by silence: zero, not a value of the source)
        self._restored_silence_source = self.cfg.in_range(self._restored_silence_source)
        if not self._restored_silence_shown:
            core.x_prev = self.cfg.in_range(core.x_prev)

        # EMA filtered signal
        ema = data.get("ema_source", {})
        core.src_mean = ema.get("src_mean")
        core.mean_vec = ema.get("mean_vec")
        raw_var = ema.get("src_var")
        core.src_var = max(float(raw_var), 0.0) if raw_var is not None else 0.0
        core.src_sigma = core.src_var ** 0.5
        core.t_sigma_start = ema.get("t_sigma_start")

        # EMA dt_source
        dt_src = data.get("ema_dt_source", {})
        inj.restore_stats(dt_src.get("dt_mean"), dt_src.get("dt_m2"), dt_src.get("t_last_source"))

        # EMA dt_output
        dt_out = data.get("ema_dt_output", {})
        pub.dt_output_mean = dt_out.get("dt_output_mean")
        pub.dt_output_m2 = dt_out.get("dt_output_m2")
        pub.decimals = dt_out.get("decimals")

    # ------------------------------------------------------------
    # Export internal state (HA-native persistence)
    # ------------------------------------------------------------

    @property
    def extra_restore_state_data(self):
        data = {
            "low_pass": {
                "y": self.core.y,
                "t_prev": self.core.t_prev,
                "x_prev": self.core.x_prev,
                "y_vec": self.core.y_vec,
                "time_last_pub": self.publisher.time_last_pub,
                "circular": self.core.period,
                "silence_shown": self.publisher.silence_shown,
                "silence_source": self.publisher.silence_source,
            },
            "ema_source": {
                "src_mean": self.core.src_mean,
                "mean_vec": self.core.mean_vec,
                "src_var": self.core.src_var,
                "t_sigma_start": self.core.t_sigma_start,
            },
            "ema_dt_source": {
                "dt_mean": self.injector.dt_mean,
                "dt_m2": self.injector.dt_m2,
                "t_last_source": self.injector.t_last_source,
            },
            "ema_dt_output": {
                "dt_output_mean": self.publisher.dt_output_mean,
                "dt_output_m2": self.publisher.dt_output_m2,
                "decimals": self.publisher.decimals,
            },
        }

        return LowpassExtraData(data)

    # ------------------------------------------------------------
    # Unit, icon, device_class and state_class follow the source's
    # ------------------------------------------------------------
    def sync_source_attributes(self, attrs) -> None:
        if self.cfg.attribute and attribute_at(attrs, self.cfg.attribute) is None:
            # (the source is unavailable, or lost the attribute: nothing to derive from —
            # keep what is known, instead of a unit and device class of none)
            self._apply_overrides()
            return
        attrs = self._source_attributes(attrs)

        unit = attrs.get("unit_of_measurement")
        if unit is not None:
            self._attr_native_unit_of_measurement = unit

        icon = attrs.get("icon")
        if icon is not None:
            self._attr_icon = icon

        device_class = attrs.get("device_class")
        if self.cfg.device_class is not None:
            device_class = self.cfg.device_class
        if device_class is not None or self.cfg.attribute:
            # (derived for an attribute: none is a result too)
            self._attr_device_class = device_class

        # state_class: the source's, or else inferred from its device_class
        state_class = attrs.get("state_class")
        if state_class is not None:
            self._attr_state_class = state_class
        elif self._attr_state_class is None:
            if device_class in _MEASUREMENT_DEVICE_CLASSES:
                self._attr_state_class = "measurement"
            elif device_class in _TOTAL_DEVICE_CLASSES:
                self._attr_state_class = "total"

        self._apply_overrides()

        # (unit / state_class only known now can make the source an angle)
        self._resolve_auto_circular()

    # ------------------------------------------------------------
    # circular: automatic detection (circular absent / null / 'none')
    # ------------------------------------------------------------
    def _resolve_auto_circular(self) -> None:
        """An angle — state_class measurement_angle, or a unit of exactly '°' (not °C/°F) —
        is circular with a period of 360. Resolved once, as soon as it applies."""
        if not self.cfg.circular_auto or self.core.period is not None:
            return
        if self._attr_state_class == "total_increasing":
            return
        angle_unit = self._attr_native_unit_of_measurement == "°"
        if self.cfg.attribute and not is_circular_attribute(self.cfg.attribute):
            # (a sun's elevation, a cover's tilt: in °, but not around a circle)
            angle_unit = False
        elif not self.cfg.attribute and angle_unit:
            st = self.hass.states.get(self.cfg.source)
            friendly = (st.attributes or {}).get("friendly_name") if st else None
            own = source_own_name(self.hass, self.cfg.source, friendly) if friendly else None
            if is_not_around_a_circle(self.cfg.source.split(".", 1)[-1], own):
                # (a sun's elevation: in °, but not around a circle)
                angle_unit = False
        if self._attr_state_class == "measurement_angle" or angle_unit:
            self.core.set_period(360.0)
            self._circular_from_auto = True
            _LOGGER.info(
                "Sensor %s detected as an angle (unit=%r, state_class=%r): circular mode, period 360",
                self.entity_id,
                self._attr_native_unit_of_measurement,
                self._attr_state_class,
            )
            # (detected while running: the statistics so far were computed as plain numbers)
            if self._running:
                self._reset_circular_stats(None)

    def _reset_circular_stats(self, prev_period) -> None:
        """Restart the mean/σ statistics after a change of circular period."""
        core = self.core
        # (the filter output itself was computed in the other mode — 175° for a wind
        # around the north averaged as a plain number: restart from the source)
        if self._last_source_value is not None:
            core.y = self._last_source_value
            core.x_prev = self._last_source_value
        if core.y is not None and core.period is not None:
            core.y = core.y % core.period
        core.src_mean = None
        core.src_m2 = None
        core.src_var = 0.0
        core.src_sigma = 0.0
        core.t_sigma_start = dt_util.utcnow().timestamp()
        _LOGGER.info(
            "Sensor %s: circular period changed (%s → %s), deadband statistics restarted",
            self.entity_id,
            prev_period,
            core.period,
        )

    # ------------------------------------------------------------
    # total_increasing: a reset of the meter
    # ------------------------------------------------------------
    def _is_reset(self, x, previous) -> bool:
        """A meter reset: x below the source's value before, or the value published, by more
        than 10 % of it (of its size: a negative value too) plus min(10 steps of the output's
        rounding, 1). (The value published too: a source that went down in several smaller
        steps would otherwise leave the output held above it for good. The steps: a value
        near zero written with more decimals than before — 0.2 for 0.16, then 0.17 — is not
        a reset.)"""
        if self._attr_state_class != "total_increasing":
            return False
        margin = min(_RESET_MARGIN_STEPS * self.publisher.output_step(), _RESET_MARGIN_MAX)
        return any(
            ref is not None and ref - x > _RESET_SHARE * abs(ref) + margin
            for ref in (previous, self._attr_native_value)
        )

    # ------------------------------------------------------------
    # Handle real source updates
    # ------------------------------------------------------------
    @callback
    def _handle_source_event(self, event: Event) -> None:

        new_state = event.data.get("new_state")
        if new_state is None:
            return

        x, unit = self._source_value(new_state)
        if x is None:
            return
        if self.cfg.attribute:
            # (the source changes for its state or its other attributes too: only a new
            # value of the attribute is a sample)
            old_state = event.data.get("old_state")
            if old_state is not None and self._source_value(old_state)[0] == x:
                return
        if unit and not self._attr_native_unit_of_measurement:
            self._attr_native_unit_of_measurement = unit
            # (a unit only known now can make the source an angle)
            self._resolve_auto_circular()

        now = dt_util.utcnow().timestamp()

        # RESET detection
        prev_src = self._last_source_value
        if self._is_reset(x, prev_src):
            _LOGGER.debug("total_increasing RESET detected for source %s dropped from %.6f to %.6f", self.entity_id, prev_src, x)

            # Hard reset of filter state
            self.core.y = x
            self.core.x_prev = x
            self.core.t_prev = now

            self.publisher.reset_pending = True

        # Update filter with real measurement
        dt = self.core.update_from_source(x, now)

        # PASS dt_silence_raw TO PUBLISHER
        self.publisher.dt_silence = self.injector.dt_silence_raw

        # Publish end-of-silence marker before source resumes.
        # Only if the output converged to the frozen source value during the
        # silence (a real flat plateau exists) and the new value departs from
        # that published plateau. Tested on the new value itself: with ZOH the
        # filter output only moves toward it at the next sample.
        deadband = self.core.effective_deadband()
        converged_before_resume = self.publisher.check_convergence(self.held_value, deadband)
        departs_from_plateau = self._attr_native_value is not None and abs(self.core.diff(x, self._attr_native_value)) >= deadband
        if self.injector.silent and converged_before_resume and departs_from_plateau and self._attr_state_class not in ("total", "total_increasing"):
            marker_dt = self.injector.dt_mean if self.injector.dt_mean is not None else 0.0
            self.publisher.publish(
                new_state,
                now-0.1,
                marker_dt,
                force=True,
                injected=False,
                toward=x,
            )
            _LOGGER.debug(
                "end-of-silence marker in sensor for %s last_source_value=%f",
                self.entity_id,
                self._last_source_value,
            )

        # Update dt stats + stop injector
        self.injector.set_last_source_time(now)
        self.publisher.source_resumed()

        # Update last source value
        self._last_source_value = x

        # Publish real measurement
        self.publisher.publish(
            new_state,
            now,
            dt,
            force=False,
            injected=False,
        )