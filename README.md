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

See [CHANGELOG.md](https://github.com/Cook23/lowpass_dt/blob/v1.4-dev/CHANGELOG.md) for the detail, version by version.

- **v1.4.10** — Options given once for every entry (`suffix`, `tau`…).
- **v1.4.9** — The filtered entity shown on its source's device, with its area.
- **v1.4.4** — Several filters on one source, each with its own `name`.
- **v1.4.1** — An attribute as the source: a thermostat's temperature, a weather's wind speed.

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

If a source publishes about every second with a short `tau`, an ordinary delay may be taken for a silence. It does no harm: the filter only starts driving the output to the last value, and no wrong value is published.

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

Home Assistant 2025.1 or later. The integration is tested automatically on 2025.1, 2025.6, 2025.10, 2026.2 and 2026.10.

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

Only `source` is required: the defaults are generally sufficient. A typo in an option's name or an invalid value is reported as a warning in the log, and the option takes its default.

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

When two entries would give the same filtered entity, only the first is created, and a warning in the log says so. Give the other a `name` or a `unique_id`. It happens with:

- the same source twice, without a `name`;
- two sources of different domains named alike: `sensor.x` and `input_number.x` both give `sensor.lp_x`.

---

### Batch Configuration Example

```yaml
lowpass_dt:
  patterns:
    - match: "sensor.temperature_*"
```

Every matching entity with a numeric value gets its filtered entity, and each filter adapts to its source by itself. See [Patterns](#patterns) for the details.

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

With `attribute`, the filter reads that attribute of the source instead of its state. The source can be of any domain (`weather`, `climate`, `sun`, `light`…), and the result is an ordinary sensor. You can filter several attributes of one source, and its state as well.

**Two ways to write it.** `attribute: current_temperature`, or after the entity_id: `source: climate.salon.current_temperature`. The filtered entity's own `source` attribute is written the second way.

**The name.** `sensor.lp_<source>_<attribute>`, shown as "*Source : Attribute (Filtered)*". On a device, the device's name comes first: "*Device Source : Attribute (Filtered)*", or "*Device Attribute (Filtered)*" for the device's main entity.

**Sub-attributes.** In an attribute holding a dictionary or a list, give the path, with the key in a dictionary and the index in a list: `attribute: rooms.salon.humidity`, `attribute: forecast.0.temperature`. The filtered entity is `sensor.lp_<source>_rooms_salon_humidity`, "*Source : Rooms › Salon › Humidity (Filtered)*".

**The value** is a number, or a number followed by its unit (`12.5 °C`, `80 %`).

**The unit** is found automatically: the one written in the value, else the one Home Assistant shows the attribute in. A light's brightness is converted from 0–255 to `%`. When nothing gives it, set `unit:`, which always wins.

**The device class and the state class** are deduced from the unit, the source's domain and the attribute's name: `W` gives `power`, a `%` named `humidity` gives `humidity`. The attributes of a light, a cover, a valve, a fan, a media player or the sun get no device class. To choose them yourself, set `device_class:` and `state_class:` (`none` for none at all).

**Angles.** An attribute in `°` is averaged as an angle only if its name says it is a direction (`bearing`, `direction`, `azimuth`, `heading`, `yaw`, `wind_dir`): a sun's elevation is not.

Attributes are read as [history-explorer-card](https://github.com/Cook23/history-explorer-card) reads them.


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

A filtered entity can be the source of another filter, but only when you name it in `sensors:`. A pattern never filters an entity of this integration, even if it matches (`sensor.*`), whatever its `prefix` and even once renamed: the filters would otherwise chain endlessly (`lp_lp_lp_…`).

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
| `source` | string | — | required in `sensors:` | Entity to filter, of any domain, or one of its attributes (`climate.salon.current_temperature`) |
| `match` | string | — | required in `patterns:` | Entities to filter, of any domain, with wildcards (`sensor.temperature_*`, `input_number.*`) — see [Patterns](#patterns) |
| `unit` | string | — | the source's | Unit of the filtered entity, instead of the source's or the one derived for an attribute |
| `device_class` | string | — | the source's | Device class of the filtered entity (one of Home Assistant's, or `none`), instead of the source's or the one derived |
| `state_class` | string | — | the source's | State class of the filtered entity (`measurement`, `total`…, or `none`), instead of the source's or the one derived |
| `attribute` | string | — | None | Filter this attribute instead of the state, or a sub-attribute by its path (`forecast.0.temperature`) — see [Filtering an attribute](#filtering-an-attribute) |
| `tau` | float | seconds | 60.0 | Low-pass time constant: the time constant of the system measured, or the time below which an event is not worth recording — ideally at least 10 times the source's usual reporting period (see [Fine-Tuning](#-fine-tuning)) |
| `prefix` | string | — | `lp_` | Prefix for generated entity_id |
| `suffix` | string | — | `(Filtered)` | Suffix of the name: *Pressure (Filtered)* — see [Names and devices](#names-and-devices) |
| `name` | string | — | None | Name of the filtered entity, instead of the source's with `prefix` and `suffix`. It gives the entity_id too: `Power (smooth)` is `sensor.power_smooth`. In `sensors:` only |
| `unique_id` | string | — | auto | Identifier of the filtered entity, when two entries would otherwise give the same one. In `sensors:` only |
| `deadband` | float | same unit as the source sensor | None | Fixed deadband threshold, in the source's own unit (W, °C, %, …). If set, disables the automatic (adaptive) deadband entirely — see below. |
| `deadband_tau_sigma` | float | seconds | max(100×tau, 10) | Longest time constant of the moving average that estimates the variability (σ) of the filtered output; it starts at 10 × `tau` and grows to this value. Longer: the deadband remembers rarer events; shorter: it follows a change of regime sooner. Only relevant when `deadband` is not set. |
| `deadband_k_sigma` | float | dimensionless (multiplier) | 2.0 | Multiplies the estimated σ to get the adaptive deadband (`deadband = k × σ`). Mostly sets how soon a change is written: lower = sooner, a few more writes; higher = later, fewer writes. Only relevant when `deadband` is not set. |
| `min_rate_dt` | float | seconds | 3600 | Longest interval between two publishes (heartbeat) — see [Rate limits](#why-max_rate_dt-is-smaller-than-min_rate_dt) |
| `max_rate_dt` | float | seconds | 10 | Shortest interval between two publishes (rate limiter; 0: no limit). Must be smaller than `min_rate_dt` |
| `round` | int | number of decimal places | auto | Decimals of the published value: `2` publishes 12.35 for 12.3456; a negative number rounds to tens, hundreds… Automatic: chosen from the deadband (6 at most; 2 with `deadband: 0`) |
| `circular` | number, string or `false` | same unit as the source (a period) | automatic | For angles: the period (`360`, `2pi`), or `false` for never — see [Angles](#angles) |
| `silence` | string | — | `last` | What is shown while the source is silent: `last`, `zero` or `unknown` — see [During a silence](#during-a-silence) |
| `debug` | boolean | — | false | Add the filter's internal values to the entity's attributes |

### Names and devices

- **A source on a device:** the filtered entity is put on that device, as Home Assistant's own helpers do (derivative, utility_meter…). Home Assistant shows the device's name first: *Météo-France Pression atmosphérique (Filtered)*, or *Météo-France (Filtered)* for the device's main entity. A `name` is shown after the device's name too.
- **A source without a device:** its name and the suffix, *Pressure (Filtered)*.
- **An `entity_id` you rename in Home Assistant is kept.**

### Patterns

- A pattern filters the entities, of any domain, whose value is a number. One without a value at startup gets its filtered entity once it has a number. With `attribute`, it filters the entities that have this attribute.
- When an entity matches several patterns, the first in the list applies, for its state and for each attribute.
- Each pattern creates 100 filtered entities at most.

### When a source disappears

- **Found by a pattern:** its filtered entity is kept at the first start of Home Assistant without the source, shown *no longer provided by the integration*, and removed at the next restart if the source is still missing. A source that is only late gets its filtered entity back as it was.
- **Named in `sensors:`:** its filtered entity stays as long as the entry does. Once you remove the entry, it goes the same way, at the second restart.
- **The whole `lowpass_dt:` section removed:** all the filtered entities are removed at once.

### Why `max_rate_dt` is smaller than `min_rate_dt`

Both are durations in seconds, named after the *rate* they enforce, and a high rate is a short interval:

- `max_rate_dt`, the highest rate: at least 10 s between two publishes, except [around a silence](#3-rate-limits). It protects the Recorder, and the adaptive deadband almost never reaches it.
- `min_rate_dt`, the lowest rate: a publish at least every hour while the source is not silent, even if the value is stable. Home Assistant records it only if it has changed.

So `max_rate_dt` must be smaller than `min_rate_dt`. If it is not, both take their defaults, with a warning. If you set only one, the other follows when needed: `min_rate_dt: 2` alone sets `max_rate_dt` to 1, `max_rate_dt: 7200` alone sets `min_rate_dt` to 14400.

### Angles

359° and 1° average to 0°, not 180°: an angle is averaged around the circle, as in Home Assistant's statistics.

- **Automatic (default):** a source in `°`, or with the state class `measurement_angle`, is an angle with a period of 360. Not one in `°` whose name says it is no direction (`elevation`, `altitude`, `zenith`, `inclination`, `latitude`).
- **`circular: false`:** never an angle.
- **`circular: 360`, `circular: 2pi`…:** an angle with that period.

A `total_increasing` source is never an angle. The values are the same as those of the `circular` option of [history-explorer-card](https://github.com/Cook23/history-explorer-card).

### Meters

The filtered value of a meter (state class `total_increasing`) never goes down, except when the meter is reset; it then starts again from the new value. A small dip is held: the filtered value waits until the meter passes it again.

A reset is a drop of more than 10 % — Home Assistant's rule for its statistics — plus 10 steps of the rounding, at most 1 in the source's unit: 0.2 then 0.17 is not a reset. The drop is measured from the source's previous value and from the published one, so a meter going down in several small steps is seen as reset too.

### During a silence

Once the source stops publishing and the output has reached its last value, `silence` chooses what is shown:

- **`last` (default; `none` is the same):** the last value.
- **`zero` (or `0`):** 0, for a source that says nothing once its device is off (power, current…). When it resumes, the output rises from 0.
- **`unknown`:** *unknown*, when nothing can be said of the value. When the source resumes, the output starts again from the last value.

On a meter (`total`, `total_increasing`), `zero` shows *unknown*: Home Assistant's statistics would take a 0 for a reset.

### Deadband parameters in practice

Set `deadband` (fixed), or leave it unset (adaptive) and adjust `deadband_tau_sigma` and `deadband_k_sigma` if needed — see [Fine-Tuning](#2-the-deadband-what-gets-written).

#### Large steps

σ includes every real movement within `deadband_tau_sigma`, steps included — by design, since that is what sets what the system usually does. Right after a large step, the deadband is therefore wider for a while: the next change is written a little later (within about 2 × `tau` in the power tests), and the integral correction still lets a lasting deviation through. If a source switches between levels often and you want each switch written sooner, lower `deadband_k_sigma` (1.5), or set a fixed `deadband` in the source's unit.

```yaml
lowpass_dt:
  sensors:
    # Fixed deadband: a change of 5 W is published at once, a smaller one only if it lasts
    - source: sensor.oven_power_raw
      tau: 30
      deadband: 5

    # Adaptive deadband, quicker to follow a change in what the system usually does
    - source: sensor.wind_speed_raw
      tau: 20
      deadband_tau_sigma: 600     # estimate σ over 10 minutes
      deadband_k_sigma: 1.5       # more sensitive than the 2.0 default

    # Frequent large steps (battery power), each one wanted at once: no deadband
    - source: sensor.battery_power_raw
      tau: 5
      deadband: 0

    # One decimal, whatever the deadband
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
- After a large step, the adaptive deadband is wider for a while — see [Large steps](#large-steps)
- A source publishing about every second with a short `tau` can be taken for silent — see [Silence detection](#-silence-detection). No option turns this detection off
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
