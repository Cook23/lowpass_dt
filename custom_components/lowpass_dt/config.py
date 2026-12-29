from __future__ import annotations

import math
import logging
import re

from dataclasses import dataclass

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.core import HomeAssistant

from .const import (
    CONF_ATTRIBUTE,
    CONF_DEADBAND,
    CONF_DEVICE_CLASS,
    CONF_STATE_CLASS,
    CONF_UNIT,
    CONF_DEADBAND_K_SIGMA,
    CONF_DEADBAND_TAU_SIGMA,
    CONF_MAX_RATE_DT,
    CONF_MIN_RATE_DT,
    CONF_NAME,
    CONF_PREFIX,
    CONF_ROUND,
    CONF_SUFFIX,
    CONF_TAU,
    CONF_UNIQUE_ID,
    CONF_DEBUG,
    CONF_CIRCULAR,
    CONF_SILENCE,
    CONF_MIN_SOURCE,
    CONF_MAX_SOURCE,
    CONF_OVER_RANGE_SOURCE,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

MAX_PATTERN_ENTITIES = 100


# ------------------------------------------------------------
# Small numeric helpers
# ------------------------------------------------------------
def _float_or_default(value, default):
    try:
        return float(value)
    except Exception:
        return default


def _number(item: dict, key: str, default, warn, *, positive: bool):
    """A numeric option: a finite number, > 0 (positive) or >= 0. Absent: the default,
    quietly. Anything else (text, a boolean, nan, inf, out of range): the default, with
    a warning."""
    if key not in item:
        return default
    raw = item.get(key)
    value = None if isinstance(raw, bool) else _float_or_default(raw, None)
    if value is None or not math.isfinite(value) or value < 0 or (positive and value == 0):
        warn("Invalid %s=%r, must be a number %s, using default %s", key, raw, "> 0" if positive else ">= 0", default)
        return default
    return value


# ------------------------------------------------------------
# A number, optionally followed by a unit: a source's state, or one of its attributes
# ------------------------------------------------------------
# The unit must not start with a digit or a separator: a date ("2026-10-10"), a time
# ("10:30"), a version ("1.2.3") is not a measurement. Two rules:
# - a state: no decimal comma ("12,5" is not a measurement), a unit without spaces;
# - an attribute: history-explorer-card's rule (shared with the card: keep it identical),
#   a decimal comma ("12,5 %") and a unit with spaces accepted.
_STATE_NUMBER_UNIT = re.compile(r"^\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([^\d\s.,:;/+\-]\S*)?\s*$")
_ATTRIBUTE_NUMBER_UNIT = re.compile(r"^\s*([-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?)\s*([^\d\s:.,/+-].*?)\s*$")


def parse_number(raw, *, attribute: bool = False) -> tuple[float | None, str | None]:
    """Numeric value and optional unit, or (None, None)."""
    if isinstance(raw, bool):
        return None, None
    try:
        value = float(raw)
        return (value, None) if math.isfinite(value) else (None, None)
    except (TypeError, ValueError):
        pass
    if not isinstance(raw, str):
        return None, None
    m = (_ATTRIBUTE_NUMBER_UNIT if attribute else _STATE_NUMBER_UNIT).match(raw)
    if m:
        value = float(m.group(1).replace(",", "."))
        if math.isfinite(value):
            return value, m.group(2)
    return None, None


def parse_state(state_str) -> tuple[float | None, str | None]:
    """Numeric value and optional unit of a source state, or (None, None)."""
    return parse_number(state_str)


@dataclass(frozen=True)
class LowpassCfg:
    source: str
    tau: float
    name: str | None
    rounding: int | None

    circular: float | None
    # circular absent / null / 'none': resolved from the source once its unit and
    # state_class are known (see LowpassDtSensor._resolve_auto_circular; the period in
    # effect is the core's)
    circular_auto: bool
    silence: str | None

    deadband: float | None
    deadband_k_sigma: float
    deadband_tau_sigma: float
    min_rate_dt: float
    max_rate_dt: float

    prefix: str
    suffix: str

    unique_id: str | None
    debug: bool

    # filter this attribute of the source instead of its state
    attribute: str | None = None

    # overrides of what the source gives or what is derived ('none': none at all)
    unit: str | None = None
    device_class: str | None = None
    state_class: str | None = None

    # the range accepted from the source
    min_source: float | None = None
    max_source: float | None = None
    over_range_unknown: bool = False

    def in_range(self, value: float | None) -> float | None:
        """A value of the source as the filter takes it: out of min_source / max_source, the
        bound, or None (over_range_source: unknown) — as if the source were unknown."""
        if value is None:
            return None
        limited = value
        if self.min_source is not None:
            limited = max(limited, self.min_source)
        if self.max_source is not None:
            limited = min(limited, self.max_source)
        return None if limited != value and self.over_range_unknown else limited

    @property
    def key(self) -> str:
        """What the filter reads: the source, or the source and one of its attributes."""
        return cfg_key(self.source, self.attribute)


def cfg_key(source: str, attribute: str | None) -> str:
    return f"{source}.{attribute}" if attribute else source


@dataclass(frozen=True, slots=True)
class CfgMeta:
    name_final: str
    slug: str
    use_name: bool
    unique_id: str
    unique_id_seed: str


# ------------------------------------------------------------
# device_class / state_class override: a value Home Assistant knows, or 'none'
# ------------------------------------------------------------
def _class_override(item: dict, key: str, enum, source: str, warn=_LOGGER.warning) -> str | None:
    raw = item.get(key)
    if raw is None:
        return None
    value = str(raw).strip().lower()
    if value == "none" or value in {str(v) for v in enum}:
        return value
    warn("Invalid %s=%r for source=%r, ignored (expected one of Home Assistant's, or none)", key, raw, source)
    return None


# ------------------------------------------------------------
# max_rate_dt and min_rate_dt, checked together
# ------------------------------------------------------------
def parse_rates(item: dict, source: str, warn, warn_conflict) -> tuple[float, float]:
    max_rate_dt = _number(item, CONF_MAX_RATE_DT, 10.0, warn, positive=False)
    min_rate_dt = _number(item, CONF_MIN_RATE_DT, 3600.0, warn, positive=False)

    # Only one of the two given, at odds with the other's default: the other follows it
    # (min_rate_dt: 2 alone asks for a write every 2 s at least, not for the defaults)
    if max_rate_dt >= min_rate_dt:
        if CONF_MAX_RATE_DT not in item and CONF_MIN_RATE_DT in item:
            max_rate_dt = min_rate_dt / 2
        elif CONF_MIN_RATE_DT not in item and CONF_MAX_RATE_DT in item:
            min_rate_dt = max_rate_dt * 2

    if max_rate_dt >= min_rate_dt:
        warn_conflict("Invalid max_rate_dt=%r >= min_rate_dt=%r for %r, publish interval must satisfy max_rate_dt < min_rate_dt, using defaults 10.0 and 3600.0", item.get(CONF_MAX_RATE_DT), item.get(CONF_MIN_RATE_DT), source)
        return 10.0, 3600.0
    return max_rate_dt, min_rate_dt


# ------------------------------------------------------------
# min_source and max_source, checked together
# ------------------------------------------------------------
def _bound(item: dict, key: str, warn) -> float | None:
    raw = item.get(key)
    if raw is None:
        return None
    value = None if isinstance(raw, bool) else _float_or_default(raw, None)
    if value is None or not math.isfinite(value):
        warn("Invalid %s=%r, must be a number, ignored", key, raw)
        return None
    return value


def parse_source_range(item: dict, source: str, warn, warn_conflict) -> tuple[float | None, float | None]:
    min_source = _bound(item, CONF_MIN_SOURCE, warn)
    max_source = _bound(item, CONF_MAX_SOURCE, warn)
    if min_source is not None and max_source is not None and min_source >= max_source:
        warn_conflict("Invalid min_source=%r >= max_source=%r for %r, min_source must be smaller than max_source, both ignored", item.get(CONF_MIN_SOURCE), item.get(CONF_MAX_SOURCE), source)
        return None, None
    return min_source, max_source


# ------------------------------------------------------------
# Build LowpassCfg from raw config entry
# ------------------------------------------------------------
def build_cfg(item: dict, *, source: str, allow_unique_id: bool = False, quiet: bool = False) -> LowpassCfg:
    """Parse config dict into LowpassCfg.

    quiet: invalid values are logged at debug level only — a pattern's item is built again
    for each of its sources, and checked once, with warnings, when the integration loads."""
    warn = _LOGGER.debug if quiet else _LOGGER.warning

    tau = _number(item, CONF_TAU, 60.0, warn, positive=True)

    # circular: absent / null / 'none' = automatic (state_class measurement_angle or a
    # unit of exactly '°' gives 360, resolved at runtime), false = never, a number or a
    # numeric string = the period, '2pi' = 2π. Anything else, or a period <= 0, disables
    # it with a warning. (Same values as the history-explorer-card `circular` option.)
    raw_circular = item.get(CONF_CIRCULAR)
    circular = None
    circular_auto = False
    if raw_circular is None or ( isinstance(raw_circular, str) and raw_circular.strip().lower() == "none" ):
        circular_auto = True

    elif raw_circular is False:
        pass

    elif isinstance(raw_circular, bool):
        warn("Invalid circular=%r, expected false, none, a period > 0 or '2pi', disabling circular mode", raw_circular)

    else:
        if isinstance(raw_circular, str):
            v = "".join(raw_circular.split()).lower()
            circular = 2 * math.pi if v == "2pi" else _float_or_default(v, None)
        else:
            circular = _float_or_default(raw_circular, None)

        if circular is None or not math.isfinite(circular) or circular <= 0:
            warn("Invalid circular=%r, expected false, none, a period > 0 or '2pi', disabling circular mode", raw_circular)
            circular = None

    # deadband: absent (or null) = adaptive
    deadband = None
    if item.get(CONF_DEADBAND) is not None:
        deadband = _number(item, CONF_DEADBAND, None, warn, positive=False)

    deadband_k_sigma = _number(item, CONF_DEADBAND_K_SIGMA, 2.0, warn, positive=True)
    deadband_tau_sigma = _number(item, CONF_DEADBAND_TAU_SIGMA, max(100.0 * tau, 10.0), warn, positive=True)

    # rounding: a whole number of decimals (2, or 2.0; negative: tens, hundreds…)
    rounding = None
    if CONF_ROUND in item:
        raw_round = item.get(CONF_ROUND)
        value = None if isinstance(raw_round, bool) else _float_or_default(raw_round, None)
        if value is None or not math.isfinite(value) or value != int(value):
            warn("Invalid round=%r, must be a whole number, using dynamic rounding", raw_round)
        else:
            rounding = int(value)

    max_rate_dt, min_rate_dt = parse_rates(item, source, warn, warn)

    # range accepted from the source
    min_source, max_source = parse_source_range(item, source, warn, warn)
    over_range = item.get(CONF_OVER_RANGE_SOURCE)
    if over_range is not None:
        over_range = str(over_range).strip().lower()
        if over_range not in ("limit", "unknown"):
            warn("Invalid over_range_source=%r, must be limit or unknown, using default limit", item.get(CONF_OVER_RANGE_SOURCE))

    # prefix
    prefix = item.get(CONF_PREFIX, "lp_")
    if not isinstance(prefix, str):
        warn("Invalid prefix=%r, must be a string, using default 'lp_'", item.get(CONF_PREFIX))
        prefix = "lp_"

    # suffix
    suffix = item.get(CONF_SUFFIX, "(Filtered)")
    if not isinstance(suffix, str):
        warn("Invalid suffix=%r, must be a string, using default '(Filtered)'", item.get(CONF_SUFFIX))
        suffix = "(Filtered)"

    # unique_id (sensors/source only)
    unique_id: str | None = None
    if CONF_UNIQUE_ID in item and not allow_unique_id:
        warn("Ignoring unique_id=%r for pattern-based sensor %r, use explicit sensor config", item.get(CONF_UNIQUE_ID), source)
    elif CONF_UNIQUE_ID in item:
        raw_uid = item.get(CONF_UNIQUE_ID)
        if isinstance(raw_uid, str) and raw_uid.strip():
            unique_id = raw_uid.strip()
        else:
            warn("Invalid unique_id=%r, must be a non-empty string, ignored for source=%r.", item.get(CONF_UNIQUE_ID), source)

    # incompatibilities name vs prefix/suffix
    name=item.get(CONF_NAME)
    if allow_unique_id and name:
        if CONF_PREFIX in item:
            warn("Ignoring prefix=%r because name=%r is defined for sensor %r",item.get(CONF_PREFIX), name, source)
        if CONF_SUFFIX in item:
            warn("Ignoring suffix=%r because name=%r is defined for sensor %r",item.get(CONF_SUFFIX), name, source)

    elif name and not allow_unique_id:
        warn("Ignoring name=%r for pattern-based sensor %r, use explicit sensor config", name, source)
        name = None

    # debug mode
    raw_debug = item.get(CONF_DEBUG, False)
    if isinstance(raw_debug, bool):
        debug = raw_debug
    else:
        warn("Invalid debug=%r, must be true/false, using default False", raw_debug)
        debug = False

    # silence mode
    raw_silence = item.get(CONF_SILENCE)
    if raw_silence is None:
        silence = None
    else:
        raw_silence = str(raw_silence).strip().lower()
        if raw_silence in ("last", "none", "0", "zero", "unknown"):
            silence = raw_silence
        else:
            warn("Invalid silence=%r, must be last, zero or unknown, using default last", item.get(CONF_SILENCE))
            silence = None

    # attribute (a non-empty string), or written after the entity_id as in
    # history-explorer-card: climate.salon.current_temperature (an entity_id has one dot)
    attribute = item.get(CONF_ATTRIBUTE)
    if attribute is not None:
        if isinstance(attribute, str) and attribute.strip():
            attribute = attribute.strip()
        else:
            warn("Invalid attribute=%r, must be a non-empty string, filtering the state of %r", attribute, source)
            attribute = None
    parts = source.split(".", 2)
    if len(parts) == 3:
        if attribute is not None and attribute != parts[2]:
            warn("source=%r names attribute %r, but attribute=%r: using %r", source, parts[2], attribute, attribute)
        source = f"{parts[0]}.{parts[1]}"
        attribute = attribute or parts[2]

    # unit (a non-empty string)
    unit = item.get(CONF_UNIT)
    if unit is not None:
        if isinstance(unit, str) and unit.strip():
            unit = unit.strip()
        else:
            warn("Invalid unit=%r, must be a non-empty string, ignored for source=%r", unit, source)
            unit = None

    device_class = _class_override(item, CONF_DEVICE_CLASS, SensorDeviceClass, source, warn)
    state_class = _class_override(item, CONF_STATE_CLASS, SensorStateClass, source, warn)

    return LowpassCfg(
        source=source,
        attribute=attribute,
        unit=unit,
        device_class=device_class,
        state_class=state_class,
        tau=tau,
        name=name,
        circular=circular,
        circular_auto=circular_auto,
        rounding=rounding,
        deadband=deadband,
        deadband_k_sigma=deadband_k_sigma,
        deadband_tau_sigma=deadband_tau_sigma,
        min_rate_dt=min_rate_dt,
        max_rate_dt=max_rate_dt,
        prefix=prefix,
        suffix=suffix,
        unique_id=unique_id,
        debug=debug,
        silence=silence,
        min_source=min_source,
        max_source=max_source,
        over_range_unknown=over_range == "unknown",
    )


# ------------------------------------------------------------
# Friendly name from the source's: "Salon (Filtered)", "Salon : Current temperature (Filtered)"
# ------------------------------------------------------------
def source_display_name(base: str, cfg: LowpassCfg) -> str:
    if cfg.attribute:
        from .attributes import attribute_label
        base = f"{base} : {attribute_label(cfg.attribute)}"
    return f"{base} {cfg.suffix}"


def slugify_name(text: str) -> str:
    slug = "".join(c if c.isalnum() else "_" for c in text.lower())
    while "__" in slug:
        slug = slug.replace("__", "_")
    return slug.strip("_")


# ------------------------------------------------------------
# The source's own name, without its device's (Home Assistant puts the device's name in front
# of the entity's in the friendly name): the entity registry's own name, as Home Assistant
# shows it (entity_name, 2026.11)
# ------------------------------------------------------------
def entry_own_part(entry) -> str | None:
    """The entity's own name, without its device's; None for a device's main entity
    (named as the device), or with no registry entry."""
    if entry is None:
        return None
    if hasattr(entry, "entity_name"):
        own = entry.entity_name
    elif entry.name:
        own = entry.name
    elif entry.has_entity_name:
        # (before 2026.11: an integration naming its entities apart from their device)
        own = entry.original_name
    else:
        own = None
    return own or None


def entry_own_name(entry, friendly: str) -> str:
    # (none: the device's main entity, named as the device; or no registry entry, so no
    # device: the friendly name is the entity's)
    return entry_own_part(entry) or friendly


def name_in_device(own: str | None, cfg: LowpassCfg) -> str:
    """The filtered entity's name within its source's device, which Home Assistant puts in
    front: the source's own name (none for the device's main entity), its attribute, the
    suffix — "Pression atmosphérique (Filtered)", "Current temperature (Filtered)",
    "(Filtered)"."""
    from .attributes import attribute_label

    base = own
    if cfg.attribute:
        label = attribute_label(cfg.attribute)
        base = f"{own} : {label}" if own else label
    return f"{base} {cfg.suffix}" if base else cfg.suffix


def source_own_name(hass: HomeAssistant, source: str, friendly: str) -> str:
    from homeassistant.helpers import entity_registry as er

    return entry_own_name(er.async_get(hass).async_get(source), friendly)


# ------------------------------------------------------------
# Name + slug computation (single source of truth)
# ------------------------------------------------------------
def compute_name_and_slug(
    hass: HomeAssistant,
    cfg: LowpassCfg,
) -> tuple[str, str, bool]:
    """Compute final friendly_name, slug(name_final), and name_mode flag."""

    use_name = cfg.name is not None
    if use_name:
        name_final = cfg.name
    else:
        st = hass.states.get(cfg.source)
        base = None
        if st is not None:
            base = (st.attributes or {}).get("friendly_name")
        if base and base.startswith("sensor."):
            base = None
        if base:
            base = source_own_name(hass, cfg.source, base)
        else:
            if "." in cfg.source:
                base = cfg.source.split(".", 1)[1]
            else:
                _LOGGER.warning("Invalid source entity_id=%r (missing domain)", cfg.source)
                base = cfg.source

        name_final = source_display_name(base, cfg)

    slug = slugify_name(name_final)

    return name_final, slug, use_name


# ------------------------------------------------------------
# Precompute meta (single source of truth)
# ------------------------------------------------------------
def make_meta(
    hass: HomeAssistant,
    cfg: LowpassCfg,
) -> CfgMeta:

    name_final, slug, use_name = compute_name_and_slug(hass, cfg)

    # unique_id:
    # - sensors/source: if cfg.unique_id is provided, use it as seed
    # - otherwise: seed = prefix + source_object_id (without "sensor.")
    if cfg.unique_id:
        seed = cfg.unique_id
    else:
        source_object_id = (
            cfg.source.split(".", 1)[1]
            if "." in cfg.source
            else cfg.source
        )
        seed = f"{cfg.prefix}{source_object_id}"
        if cfg.attribute:
            # (the whole entity_id: weather.home and sensor.home, or sensor.home_temperature,
            # never share a unique_id)
            seed = f"{cfg.prefix}{cfg.source}.{cfg.attribute}"

    unique_id = f"{DOMAIN}::{seed}"

    return CfgMeta(
        name_final=name_final,
        slug=slug,
        use_name=use_name,
        unique_id=unique_id,
        unique_id_seed=seed,
    )