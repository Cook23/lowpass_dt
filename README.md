[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg?style=for-the-badge)](https://github.com/hacs/integration)
[![GitHub release](https://img.shields.io/github/v/release/Cook23/lowpass_dt?style=for-the-badge)](https://github.com/Cook23/lowpass_dt/releases)
[![GitHub stars](https://img.shields.io/github/stars/Cook23/lowpass_dt?style=for-the-badge)](https://github.com/Cook23/lowpass_dt/stargazers)
![Experimental](https://img.shields.io/badge/status-experimental-yellow?style=for-the-badge)
![Math Driven](https://img.shields.io/badge/design-math%20driven-black?style=for-the-badge)

<a href="https://buymeacoffee.com/thierry_couquillou" target="_blank"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me A Coffee" height="50"></a>

# Lowpass DT – Deterministic Time-Aware Filter for Home Assistant

> ⚠️ **Experimental – used in real life by a few beta testers**, and checked by an automated test suite against a real Home Assistant.
> Works well in our environments. May break yours. Back up Home Assistant before installing.

*Developed with Claude Code, which modifies, reviews and tests the integration, and runs its automated tests against a real Home Assistant core.*

---

## 📋 Version highlights

A quick look at the milestones — see [CHANGELOG.md](https://github.com/Cook23/lowpass_dt/blob/v1.4-dev/CHANGELOG.md) for the complete, version-by-version detail.

- **v1.4.10** — Options given once under `lowpass_dt:`, for every entry (`suffix`, `tau`…).
- **v1.4.4** — The 1.4 line out of beta. Several filters on one source, each with a `name` of its own.
- **v1.4.3 (beta)** — Sub-attributes as the source, by their path (`forecast.0.temperature`), as history-explorer-card reads them.
- **v1.4.1 (beta)** — An attribute as the source (`attribute:`, or `climate.salon.current_temperature`): a weather's wind speed, a thermostat's temperature, filtered into an ordinary sensor with its unit, device class and state class; `unit`, `device_class` and `state_class` to set them on any filtered entity.
- **v1.4.0 (beta)** — The exact first-order low-pass whatever the source's rhythm, the output followed between two samples (no more delay of one sample on slow sources); a test suite against a real Home Assistant.
- **v1.3.17** — Angles detected automatically: a source in `°` or with state class `measurement_angle` is filtered as circular (no more 180° averages around the north); `circular: false` turns it off.
- **v1.3.15** — Zero-order hold (ZOH): each value weighted by the time it was actually in effect, for sparse or impulsive sources.
- **v1.3.14** — End-of-silence marker, so that a graph drawn with straight lines shows a flat plateau over a silence instead of a diagonal.

---

## 📑 Table of contents

- [Version highlights](#-version-highlights)
- [Objective](#-objective)
- [Why This Exists](#-why-this-exists)
- [What Makes It Different](#-what-makes-it-different)
- [Install](#-install)
- [Configuration](#-configuration)
- [Fine-Tuning](#-fine-tuning)
- [Parameters](#-parameters)
- [Architecture](#-architecture)
- [Performance](#-performance)
- [Known Limitations](#-known-limitations)
- [License](#-license)
- [Author](#-author)
- [References](#references)

---

## 🎯 Objective

This integration exists to:

**Keep only what is significant in your measurements and discard the rest.**

It is designed to:

- Prevent unnecessary state updates
- Avoid flooding the Recorder database
- Handle sensors that:
  - Publish whenever they want
  - Stop publishing without warning
  - Resume at random intervals
- Work in batch mode without per-sensor tuning
- Automatically compute statistical parameters
- Preserve signal integrity
- Avoid false frozen values during silence

---

## ❗ Why This Exists

Home Assistant already provides filters.

However:

- Standard filters are not Δt-aware.
- Most filters assume regular sampling.
- During long silences, many filters simply freeze the last value.
- Frozen values are mathematically incorrect.
- Frozen values pollute the Recorder with incorrect states.
- No built-in filter properly handles irregular sampling + silence + adaptive deadband.

Home Assistant's own built-in low-pass filter, for instance, has nothing left to react to once its source goes silent — no new events means no further computation, so its output simply stays wherever it was when the source stopped, however far that is from reality (a heater that was ramping up when its power sensor died, for example, stays frozen mid-ramp).

This component does.

---

## 🧠 What Makes It Different

### ✔ Time-aware integration (Δt-based, zero-order hold)

Handles irregular update intervals correctly:

```
dt[n]    = t[n] - t[n-1]
alpha[n] = 1 - exp(-dt[n] / tau)
y[n]     = y[n-1] + alpha[n] * (x[n-1] - y[n-1])
```

The filter time constant `tau` is always expressed in real seconds, regardless of how often the source updates. A sensor publishing every 5 seconds and one publishing every 5 minutes will both be filtered with the same physical time constant if `tau` is identical. With `alpha = 1 - exp(-dt / tau)` — the exact solution of a first-order low-pass whose input is held over `dt` — the result does not depend on how the time is split: one step of 5 minutes or sixty steps of 5 seconds give the same output.

The integration uses a **zero-order hold (ZOH)** formulation: `dt[n]` — the time that has just elapsed — is applied to `x[n-1]`, the value that was actually in effect during that interval, not to the newly arrived `x[n]`. The new sample only becomes "the value in effect" for the *next* interval. This matters for sparse or impulsive signals: a short-lived spike arriving after a long silence is not mistakenly weighted as if it had lasted the whole preceding interval. Between two samples, the output follows its known course toward the value in effect, and is published whenever it moves by the deadband: on a slow source (weather updated every 10 minutes), a new value moves the output at once instead of one sample later.

- No sample-rate dependency.
- No overshoot. No instability.
- Acts as a true first-order low-pass filter.
- Correct behavior after long gaps — no artificial jump on resume.
- Correct time attribution for irregularly sampled, impulsive signals.

---

### ✔ Silence detection

When a sensor stops publishing for longer than:

```
dt_silence = min(mean(dt) + 3σ + 0.1 s, tau)      (never less than 1 s)
```

The silence threshold is learned automatically from the source's observed update rate, and capped at `tau`: once `tau` has elapsed with no new value, the last value is treated as still in effect and the output is driven all the way to it. This is a *timing* estimate (how long between updates), completely independent from the adaptive deadband (which estimates the variability of the *value*). Disabling the deadband with `deadband: 0` has no effect on silence detection, and vice versa. When silence is detected:

- Synthetic updates are injected at the source's mean interval (at most `tau`, never less than 1 s).
- The filter converges smoothly toward the last known real value.
- The final published output equals the last real value received before silence, or what [`silence`](#-parameters) sets.
- When the source resumes, an end-of-silence marker closes the flat plateau, so that a graph drawn from the stored points shows it flat rather than as a diagonal: the plateau's value, nudged by 10^-(decimals+1) toward the new value (never outside the source's range). It is published when the output had reached the last value and the new value departs from it by at least the deadband — not on `total` / `total_increasing` sources, nor once `silence: unknown` has replaced the plateau.

What counts as a sample, and so ends a silence: for a source's state, every change Home Assistant reports — a new value, but also the same value with another attribute changed, or a sensor that reports each measure even when equal (`force_update`); for an [attribute](#filtering-an-attribute), only a new value of that attribute. A source repeating the same state with nothing else changed is not seen, and is silent.

No frozen fake values. No interpolation artifacts.

Unlike Home Assistant's built-in low-pass filter, which simply has nothing left to do once its source stops emitting events, lowpass_dt keeps working during silence: it actively drives the output toward the source's last known value instead of leaving it wherever it happened to be.

Like the adaptive deadband, this threshold is learned from an EMA and assumes there's a real gap between "normal update rhythm" and "actual silence" to detect. If a source already publishes near Home Assistant's practical ceiling (~1 reading/second) with a short `tau`, that learned threshold can end up quite tight, and the mechanism may occasionally trigger on ordinary timing jitter rather than a real silence. This is a narrow edge case — a false trigger here only starts an unnecessary injection cycle and does not, by itself, publish an incorrect value — but it's worth knowing about if you're pushing `tau` close to your source's real update interval.

---

### ✔ Adaptive deadband

Optional adaptive deadband:

```
deadband = k × sigma(filtered_signal)
```

The deadband threshold is estimated from the signal's own variability over time, without any manual configuration. σ is measured on the filtered output over `deadband_tau_sigma` (100 × `tau` by default), a period that covers the system's significant events: what the system does all the time is written now and then, what changes its state is written at once.

- Self-tuning — adapts to the amplitude of the system's own variations automatically.
- Divides the writes by 10 or more, while keeping the changes of state.
- Falls back to a fixed deadband if `deadband` is explicitly set.
- Integral correction ensures slow drifts are still captured even below the threshold.
- Never below 0.001 in the source's unit: for a source whose variations stay under that (2·10⁻⁴ ± 10⁻⁵), set `deadband` and `round` by hand, or use a smaller unit.

---

### ✔ Recorder-friendly

- Suppresses insignificant updates — recorder writes divided by ~10 on typical sensors.
- Keeps long-term statistics meaningful.
- Designed for chatty sensors (power, temperature…) as well as slow ones (weather).
- Pattern mode allows a single config line to cover dozens of sensors.

---

## 📦 Install

### Home Assistant versions

The 1.4 line is tested with automated tests against **Home Assistant 2025.1, 2025.6, 2025.10, 2026.2 and 2026.10**: the creation of filtered entities and their `entity_id` (never derived from the friendly name, no creation loop with a broad pattern), the filter, silences, patterns and restarts. These recent versions are therefore relatively safe; older Home Assistant versions are not covered by the automated tests, and HACS installs the 1.4 line from 2025.1 on.

### HACS (recommended)

Add this repository as a **custom repository** in HACS: `https://github.com/Cook23/lowpass_dt`

1. HACS → ⋮ (top right) → Custom repositories
2. Repository: `https://github.com/Cook23/lowpass_dt`
3. Category: **Integration**
4. Install
5. Restart Home Assistant

### Manual install

1. Download this repository
2. Copy its `custom_components/lowpass_dt` folder into `config/custom_components/`
3. Restart Home Assistant

---

## ⚙ Configuration

### Explicit Configuration Example

```yaml
lowpass_dt:
  sensors:
    - source: sensor.temperature_raw
      tau: 120
      prefix: lp_
      suffix: "(Filtered)"
      deadband_k_sigma: 2.0
      min_rate_dt: 3600
      max_rate_dt: 10
```

Except for `source`, all parameters are optional. Default values are generally sufficient. Unknown keys — a typo, or `sensor:` instead of `sensors:` — are reported as warnings in the log instead of being silently ignored, and so are invalid values: the option then takes its default.

One source can have several filters, each with a `name` of its own:

```yaml
lowpass_dt:
  sensors:
    - source: sensor.power
      tau: 30
      name: Power (smooth)
    - source: sensor.power
      tau: 3600
      name: Power (hourly trend)
```

Two entries that would give the same filtered entity — the same source without a name of its own, or two sources of different domains with the same object id (`sensor.x` and `input_number.x`, both `sensor.lp_x`) — are reported in the log, and only the first one is created: give the other a `name` or a `unique_id`.

---

### Batch Configuration Example

```yaml
lowpass_dt:
  patterns:
    - match: "sensor.temperature_*"
```

No per-sensor tuning is required because parameters adapt automatically.

### Options for every entry

An option given directly under `lowpass_dt:` applies to every entry, of `sensors:` and of `patterns:`, that does not give its own:

```yaml
lowpass_dt:
  suffix: "(lissé)"
  tau: 300
  sensors:
    - source: sensor.power
      tau: 30                       # its own wins
    - source: sensor.temperature
  patterns:
    - match: "sensor.humidity_*"
```

All the options of an entry can be given there, except the ones that name one entity or one source (`source`, `match`, `attribute`, `name`, `unique_id`). An entry with a `name` takes no `prefix` nor `suffix` from there.

---

### Filtering an attribute

```yaml
lowpass_dt:
  sensors:
    - source: weather.home
      attribute: wind_speed         # sensor.lp_home_wind_speed
    - source: climate.salon.current_temperature   # the same as attribute: current_temperature
    - source: sensor.box
      attribute: level
      unit: "%"                     # when nothing gives it
      device_class: moisture        # instead of the one derived
  patterns:
    - match: "climate.*"
      attribute: current_temperature
```

With `attribute`, the filter reads that attribute of the source instead of its state, and only a new value of the attribute is a sample (a change of the state or of another attribute is not). The source can be of any domain (`weather`, `climate`, `sun`, `light`…); the filtered entity is an ordinary sensor, named `lp_<source>_<attribute>` and "*Source : Attribute (Filtered)*" — on the source's device, "*Device Source : Attribute (Filtered)*", or "*Device Attribute (Filtered)*" for the device's main entity. A source can have several filtered attributes, and its state filtered as well.

The value is read as [history-explorer-card](https://github.com/Cook23/history-explorer-card) reads it: a number, or a number followed by its unit (`12.5 °C`, `80 %`). Its unit is the one the value gives, else the one Home Assistant shows the attribute in: the `temperature_unit`, `wind_speed_unit`… of a weather entity, the temperature unit of Home Assistant for a thermostat's temperatures, `%` for a light's brightness (converted from 0–255) or a cover's position, and the `X_unit` attribute some integrations give (`temperature_unit` for `inside_temperature`). The device class is one that unit allows, chosen by the source's domain, then the unit alone, then the attribute's name (`W` is always `power`; `%` is `humidity`, `moisture`, `battery` or `power_factor` when the name says so, none otherwise; nothing for a light, a cover, a valve, a fan, a media player or the sun), and the state class from the device class (`measurement` in general). An attribute in `°` is circular only if its name says so (`bearing`, `direction`, `azimuth`, `heading`, `yaw`, `wind_dir`): a sun's elevation is not.

**Sub-attributes.** An attribute holding a dictionary or a list is read level by level, as history-explorer-card and mini-graph-card read it: the key in a dictionary, the index in a list — `attribute: rooms.salon.humidity`, `attribute: forecast.0.temperature`. The filtered entity is named "*Source : Rooms › Salon › Humidity (Filtered)*", `sensor.lp_<source>_rooms_salon_humidity`, and its unit, device class and whether it is an angle come from the last name that is not an index (`humidity`). An attribute whose own name holds a dot is taken as is. Only a new value at the end of the path is a sample.

The filtered entity's `source` attribute names what it filters, written so: `climate.salon.current_temperature`.

As in the card, the attribute can be written after the entity_id (`source: climate.salon.current_temperature`, `source: weather.home.forecast.0.temperature`), and `unit:` always wins. `device_class:` and `state_class:` set those too (`none`: none at all); with `unit:` alone, the device class is derived from it.

---

### Filtering a filtered entity

```yaml
lowpass_dt:
  sensors:
    - source: sensor.power
      tau: 30
    - source: sensor.lp_power       # sensor.power_hourly_trend: the filtered power, filtered again
      tau: 600
      name: Power (hourly trend)
```

A filtered entity can be the source of another filter, but only when it is named explicitly in `sensors:`. A pattern never filters an entity of this integration, even when its match string matches it (`sensor.*`): it would most likely be a mistake, and would chain filters endlessly (`lp_lp_lp_…`). The guard does not rely on the prefix: an entity is recognized as filtered by Home Assistant's entity registry, which records the integration that created it — with any `prefix`, an empty one included, and after its `entity_id` was renamed in Home Assistant.

---

## 🔧 Fine-Tuning

Set `tau` first — everything rests on it — then the deadband, then, if needed, the rate limits.

### 1. `tau`: the base of everything

`tau` is the time constant of the low-pass, in seconds. It does not depend on how often the source reports. It is:

- **the time constant of the physical system measured**, or
- **the time below which you consider an event not worth recording** — a kettle running for two minutes hardly matters for the month's bill.

**Estimating the time constant of a system** — an example, very approximate. You come back from holidays. It is night, there is no wind and no sun: nothing unusual disturbs the house, which is at 15 °C. You set the thermostat to 20 °C. The time constant of the house is the time it takes to reach 18 °C — 63 % of the 5 °C step asked for. No need to try it: everyone knows "we'll be cold for a few hours", so `tau` is a few hours. That is enough for a sensible `tau` — and it is the same whether the thermometer reports every second or every minute.

> A house's temperature is closer to an integrator of the heating power than to a first order: seeing it as a first order over a step of a few degrees is a rough approximation, but good enough to choose `tau`.

**The source's period** — the filter works properly when `tau` is at least about **10 times the source's usual reporting period**: it then has enough values to average. A source reporting every minute fits a `tau` of a few hours easily; with a `tau` of 30 s, a source should report every few seconds.

- **To tune it, look at the filtering alone.** Disable the deadband (`deadband: 0`), plot the source and the filtered output together over a day or two, and adjust `tau` until the filtered curve keeps the real variations and drops the noise. Then go on to the deadband.
- **If the source slows down** beyond `tau` for a while (or always reports less often than that), nothing breaks: the output stays within the source's range, without overshoot, and reaches the source's value. It just no longer filters anything useful.
- `tau` also sets the default of `deadband_tau_sigma` (100 × `tau`) and the time constant of the integral correction (below).

### 2. The deadband: what gets written

The deadband is there so as not to flood the Recorder: keep about one point in ten, or fewer, and keep what matters:

- a **change of state of the system** — a big consumer starting — is written at once;
- while the signal just **lives**, a point now and then;
- **no static error**: when the source holds still, the published value ends up equal to it (integral correction, below).

**Automatic (default)** — leave `deadband` unset. The deadband is `deadband_k_sigma × σ`, where σ is the variability of the filtered output over `deadband_tau_sigma` (100 × `tau` by default). That period covers the system's significant events, so the deadband follows the amplitude of what the system usually does.

- Measured on a simulated household power consumption (`tau: 30`, a value every 5 s): writes divided by 15 to 20; a point about every minute while the load lives; a consumer starting written within 10 to 30 s; its stop within about 2 × `tau`, since σ then includes the consumer's own step.
- **Stabilization.** The time constant of σ starts at 10 × `tau` and grows to `deadband_tau_sigma`; allow about 3 × `deadband_tau_sigma` — 300 × `tau` by default — for the estimate to settle: about 5 hours with `tau` = 1 minute, about 12 days with `tau` = 1 hour.
- **`deadband_k_sigma`** (default 2) mostly sets **how soon** a change is written; the number of writes changes little. At 1.5, the stop of a consumer is written up to several times sooner, for about 10 % more writes. Higher: fewer writes, later.
- **`deadband_tau_sigma`** sets **how long** the deadband remembers what the system does. Longer: it remembers rarer events, and stays wider for longer after them. Shorter: it follows a change of regime sooner, but narrows in quiet periods, so more writes once the signal lives again.

**Fixed** — `deadband` in the source's unit (`deadband: 50` on a power sensor), when you know the size of a significant change, such as the smallest appliance you want to see. `deadband_tau_sigma` and `deadband_k_sigma` are then ignored.

**Disabled** — `deadband: 0`: every filtered value is written, within the rate limits.

### 3. Rate limits

- `max_rate_dt` (10 s; 0: no limit): at most one write per this interval — except around a silence: the last value once the output reaches it, what `silence` shows then, the end-of-silence marker and the first real value after it.
- `min_rate_dt` (3600 s): at least every this interval, the value is published again, whatever the deadband. A value that has moved, even under the deadband, is written; one still the same once rounded is not recorded again by Home Assistant.

---

### ❗ Deadband Formula

The implementation uses an integral deadband formula:

```
e  = y − y_last_published          (deviation from the last written value)
Δt = time since the last written value
i  = e × Δt / tau
Publish if |e| ≥ D  or  |i| ≥ D
```

A deviation smaller than the deadband `D` is still written if it lasts: the longer it lasts, the larger `i`. Half the deadband is written after 2 × `tau`, a tenth after 10 × `tau`. So the published value ends up equal to the source when it holds still: no static error.

---

## 📘 Parameters

| Parameter | Type | Unit | Default | Description |
|-----------|------|------|---------|-------------|
| `source` | string | — | required | Entity to filter, of any domain (or one of its attributes: `climate.salon.current_temperature`) |
| `match` | string | — | required | Match string for the source sensors' entity_id, with wildcards (`sensor.temperature_*`; pattern mode). Entities of other domains only with `attribute` |
| `unit` | string | — | the source's | Unit of the filtered entity, instead of the source's or the one derived for an attribute |
| `device_class` | string | — | the source's | Device class of the filtered entity (one of Home Assistant's, or `none`), instead of the source's or the one derived |
| `state_class` | string | — | the source's | State class of the filtered entity (`measurement`, `total`…, or `none`), instead of the source's or the one derived |
| `attribute` | string | — | None | Filter this attribute of the source instead of its state, or a sub-attribute by its path (`forecast.0.temperature`) — see [Filtering an attribute](#filtering-an-attribute). With `match`, the pattern applies to entities of every domain that have this attribute. |
| `tau` | float | seconds | 60.0 | Low-pass time constant: the time constant of the system measured, or the time below which an event is not worth recording — ideally at least 10 times the source's usual reporting period (see [Fine-Tuning](#-fine-tuning)) |
| `prefix` | string | — | `lp_` | Prefix for generated entity_id |
| `suffix` | string | — | `(Filtered)` | Suffix added to the source's own name, as Home Assistant's entity registry gives it. A source on a device: the filtered entity is put on that device, as Home Assistant's own helpers do (derivative, utility_meter…), and named within it — Home Assistant puts the device's name in front: *Météo-France Pression atmosphérique (Filtered)*; *Météo-France (Filtered)* for the device's main entity. A source without a device: *Pressure (Filtered)* |
| `name` | string | — | None | Explicit name (disables prefix/suffix), which gives the entity_id too: `Power (smooth)` is `sensor.power_smooth`. Explicit sensors only. On a source's device, the device's name in front, as for any entity of a device |
| `unique_id` | string | — | auto | Optional unique_id seed (explicit sensors only) |
| `deadband` | float | same unit as the source sensor | None | Fixed deadband threshold, in the source's own unit (W, °C, %, …). If set, disables the automatic (adaptive) deadband entirely — see below. |
| `deadband_tau_sigma` | float | seconds | max(100×tau, 10) | Longest time constant of the moving average that estimates the variability (σ) of the filtered output; it starts at 10 × `tau` and grows to this value. Longer: the deadband remembers rarer events; shorter: it follows a change of regime sooner. Only relevant when `deadband` is not set. |
| `deadband_k_sigma` | float | dimensionless (multiplier) | 2.0 | Multiplies the estimated σ to get the adaptive deadband (`deadband = k × σ`). Mostly sets how soon a change is written: lower = sooner, a few more writes; higher = later, fewer writes. Only relevant when `deadband` is not set. |
| `min_rate_dt` | float | seconds | 3600 | Maximum interval between publishes (heartbeat) |
| `max_rate_dt` | float | seconds | 10 | Minimum interval between publishes (rate limiter) |
| `round` | int | number of decimal places | auto | Number of decimal digits to round the published value to (e.g. `round: 2` → `12.345` becomes `12.35`; a negative number rounds to tens, hundreds…). A whole number: any other value is reported and ignored. If omitted, decimals are chosen automatically and adjusted dynamically from the effective deadband (6 at most; 2 with `deadband: 0`). |
| `circular` | number, string or `false` | same unit as the source sensor (a period) | automatic | Period for circular sensors (angles): the filter averages across 0/360 (359 and 1 average to 0, not 180), as Home Assistant's statistics average an angle — the direction of the mean of unit vectors. Absent, `null` or `none`: automatic — a source with state class `measurement_angle` or a unit of exactly `°` (not `°C`/`°F`) is circular with a period of 360 — except a source in `°` whose name says it is no direction (`elevation`, `altitude`, `zenith`, `inclination`, `latitude`: a sun's elevation goes below 0). `false`: never. A number or numeric string (`360`, `6.28`): that period; `2pi` (any case, spaces ignored): 2π. Any other value, or a period ≤ 0, disables it with a warning. Never applies to a `total_increasing` source. Same values as the `circular` option of [history-explorer-card](https://github.com/Cook23/history-explorer-card). |
| `silence` | string | — | `last` | Value published after convergence: `last`, `zero` (also written `0`), `unknown`; `none` is `last` |
| `debug` | boolean | — | false | Enable verbose attributes |

A pattern never filters an entity of this integration, even if the match string matches it (see [Filtering a filtered entity](#filtering-a-filtered-entity)). Creation is limited to 100 entities per pattern, at startup and for sources appearing later alike. A pattern filters numeric sources only; a source not ready at startup (unknown) gets its filtered entity once it has a number. When a source matches several patterns, the first matching pattern in the list applies — for its state, and for each of its attributes.

When the source of a pattern disappears, or an entry leaves the configuration, the filtered entity is not removed at once: at the first start of Home Assistant without it, the entity is kept and shown *no longer provided by the integration* — a source that is only late to start (a YAML sensor without `unique_id`) gets it back as it was, renamed `entity_id` included. It is removed at the next restart if still without a source. Reloading the integration does not count as a restart. An explicit entry keeps its filtered entity, source or not; removing the whole `lowpass_dt:` section removes every filtered entity at once.

`min_rate_dt` and `max_rate_dt` name a *duration* (`dt`, an interval in seconds), not a *rate* — the "min"/"max" refers to the resulting publish rate they enforce, not to the duration itself. This is the same inversion as frequency vs. period: a *maximum* frequency corresponds to a *minimum* period, and vice versa. So `min_rate_dt` (the smallest allowed rate) is enforced by the *largest* interval — it's the heartbeat ceiling, firing at most this rarely. `max_rate_dt` (the largest allowed rate) is enforced by the *smallest* interval — it's the rate limiter floor, firing at most this often.

When only one of the two is set and it conflicts with the other's default, the other follows it: `min_rate_dt: 2` alone sets `max_rate_dt` to 1, `max_rate_dt: 7200` alone sets `min_rate_dt` to 14400.

`min_rate_dt` ensures the value is published again at least this often while the source is not silent, even when the signal remains stable; Home Assistant records it only if it has changed.
`max_rate_dt` is a last line of defense against flooding the Recorder and should almost never be reached with the adaptive deadband — a publish it blocks once σ has settled is logged (at debug level). With a fixed `deadband` (including `0`) it is the normal rate limiter, and blocked publishes are not logged.

A `total_increasing` source (a meter) is filtered as a meter: the output never goes down, except when the meter is reset — a value below the source's value before it, or the value published, by more than 10 % of it (of its size, for a negative value) plus 10 steps of the output's rounding (`round`, or the decimals derived from the deadband), at most 1 in the source's unit. The 10 % is Home Assistant's rule for its statistics; the value published too, so that a meter going down in several smaller steps is seen as well; the 10 steps, so that a value near zero written with more decimals than before — 0.2, then 0.17 — is not taken for a reset. The output then starts again from the new value. A smaller dip is held: the output stays where it is until the meter passes it again.

`silence` controls what value is published after the filter converges during silence. Use `zero` for sensors where silence means the device is off (power, current...) and the source failed to transmit that final zero: the filter then holds 0, and when the source resumes the output rises from 0. Use `unknown` when the value during silence is genuinely indeterminate: when the source resumes, the output starts again from the value it fell silent on. For `total` and `total_increasing` sensors this parameter has low effect: `zero` shows *unknown*, never 0 (Home Assistant's statistics would take a 0 for a reset of the counter), and the end-of-silence marker is omitted so HA interpolates diagonally, which correctly reflects ongoing accumulation.

### Deadband parameters in practice

There are two mutually exclusive ways to control the deadband:

- **Fixed** — set `deadband` to a number in the source's own unit. For example, `deadband: 5` on a power sensor (W) means the filtered output only republishes once it has moved by at least 5 W from the last published value (see the integral correction rule above for the slow-drift exception). Once `deadband` is set, `deadband_tau_sigma` and `deadband_k_sigma` are ignored.
- **Adaptive (default)** — leave `deadband` unset. The integration estimates the variability (σ) of the filtered output with a moving average whose time constant grows up to `deadband_tau_sigma` seconds, and sets the effective deadband to `deadband_k_sigma × σ`. This is what "self-tuning" means in practice: a sensor whose system varies a lot gets a wider deadband automatically, a quiet one a narrower one, without you measuring anything by hand.

#### Large steps

σ includes every real movement within `deadband_tau_sigma`, steps included — by design, since that is what sets what the system usually does. Right after a large step, the deadband is therefore wider for a while: the next change is written a little later (within about 2 × `tau` in the power tests), and the integral correction still lets a lasting deviation through. If a source switches between levels often and you want each switch written sooner, lower `deadband_k_sigma` (1.5), or set a fixed `deadband` in the source's unit.

```yaml
# Fixed deadband: republish only on a change of at least 5 W
lowpass_dt:
  sensors:
    - source: sensor.oven_power_raw
      tau: 30
      deadband: 5

# Adaptive deadband, tuned to follow sooner a change in what the system usually does
# (useful when the amplitude of its variations itself changes a lot over the day)
lowpass_dt:
  sensors:
    - source: sensor.wind_speed_raw
      tau: 20
      deadband_tau_sigma: 600     # estimate σ over 10 minutes
      deadband_k_sigma: 1.5       # more sensitive than the 2.0 default

# Frequent large steps (battery power), each one wanted at once:
# no deadband, tau alone smooths
lowpass_dt:
  sensors:
    - source: sensor.battery_power_raw
      tau: 5
      deadband: 0

# Fixed rounding to 1 decimal, regardless of the deadband
lowpass_dt:
  sensors:
    - source: sensor.room_temperature_raw
      tau: 300
      round: 1
```

---

## 🏗 Architecture

- **LowpassCore** → Pure math engine (Δt-aware, zero-order hold, adaptive sigma, deadband)
- **TauInjector** → Silence detection, injection, and the output followed between samples
- **Publisher** → What is written to Home Assistant, and when
- **HA-native restore** → Clean persistence

Event-driven, no polling. How the code is organized, and where a change goes: [ARCHITECTURE.md](ARCHITECTURE.md).

---

## 📈 Performance

- Event driven, no background loops
- Injection active only during silence; between samples, one timer, only while the output is still moving
- Fixed cost per update of a filtered source, regardless of sensor count
- With `patterns`, each state change in Home Assistant is matched against the patterns: a small cost, in proportion to the whole activity of Home Assistant

---

## ⚠ Known Limitations

- No ConfigFlow UI yet
- Not reviewed for HA Core inclusion
- Experimental default tuning
- Both the adaptive deadband and silence detection are learned from EMA statistics, and both have limits. On the value side, σ includes real movement by design, so a large step widens the deadband for a while — see [Large steps](#large-steps). On the timing side, a source publishing near Home Assistant's practical update ceiling with a short `tau` can make the silence threshold very tight — see the note under [Silence detection](#-silence-detection). There is currently no dedicated option to bypass silence detection the way `deadband: 0` bypasses the adaptive deadband.
- Other edge cases may exist

---

## 📜 License

MIT

---

## 👤 Author

Built to solve a real problem: filtering real-world asynchronous sensors without lying to the math.

If you have experienced incorrect frozen values at the output of a filter, or seen filtered values behave erratically when the sensor reporting rate changes, this integration is for you.

This is my first Home Assistant integration and my first software development project in Python. I come from the industrial automation and process control world, where C is king.

So yes, errors and mistakes are absolutely possible. Please be kind.

---

## References

### Zero-Order Hold and Correct Time Attribution

Applying `dt[n]` to `x[n-1]` instead of `x[n]` is a standard **zero-order hold (ZOH)** reconstruction: between two samples, the only value actually known to have been in effect is the previous one. This avoids attributing the full preceding interval's weight to a value that has only just arrived — a bias that is invisible on smooth, densely-sampled signals but significant on sparse or impulsive ones (short spikes, event-driven sensors, long gaps followed by a brief excursion).

This is closely related to:

- **Zero-Order Hold (ZOH) reconstruction**, as used in sampled-data and digital control systems
- **Causal filtering** — the filter output at time `t[n]` never depends on information only available after `t[n-1]`

### Adaptive Delta Encoding: writing what is significant

The deadband implements a form of **adaptive delta encoding** (also known as *send-on-delta* or *level-crossing sampling*): instead of writing every filtered value, the system

- applies a first-order low-pass filter (which removes the noise),
- estimates the amplitude (σ) of the filtered signal's own variations over `deadband_tau_sigma`,
- writes only when the filtered signal moves away from the last written value by more than `k·σ`.

The deadband has nothing to do with the measurement's uncertainty: it sorts what is **significant** from what is not. A variation within the amplitude of what the system does all the time is not significant — writing it would fill the Recorder for little — and is written only now and then; a change of state of the system, well beyond that amplitude, is written at once. With `k = 2`, a variation of the usual amplitude crosses the threshold rarely (about 5 % of the time if those variations were Gaussian), while a change of state crosses it at once.

This approach is closely related to:

- **Adaptive Delta Modulation (ADM)**
- **Level-Crossing Sampling**
- **Send-on-Delta transmission schemes**
- Statistical thresholding based on **Rice's level-crossing theory**

#### Bibliography

- Rice, S. O. (1944–1945). *Mathematical Analysis of Random Noise*. Bell System Technical Journal.
- Proakis, J. G., & Salehi, M. *Digital Communications*. McGraw-Hill.
- Gubner, J. A. *Probability and Random Processes for Electrical and Computer Engineers*. Cambridge University Press.
- Åström, K. J., & Wittenmark, B. *Computer-Controlled Systems: Theory and Design*. Prentice Hall. (Zero-order hold reconstruction)
