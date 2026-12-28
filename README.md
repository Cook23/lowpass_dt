[![Marketplace](https://img.shields.io/badge/Marketplace-Custom-orange.svg?style=for-the-badge)](https://www.home-assistant.io/integrations/marketplace/)
[![GitHub release](https://img.shields.io/github/v/release/Cook23/lowpass_dt?style=for-the-badge)](https://github.com/Cook23/lowpass_dt/releases)
[![GitHub stars](https://img.shields.io/github/stars/Cook23/lowpass_dt?style=for-the-badge)](https://github.com/Cook23/lowpass_dt/stargazers)
![Math Driven](https://img.shields.io/badge/design-math%20driven-black?style=for-the-badge)

<a href="https://buymeacoffee.com/thierry_couquillou" target="_blank"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me A Coffee" height="50"></a>

# Lowpass DT – Deterministic Time-Aware Filter for Home Assistant

> ⚠️ **Back up Home Assistant before installing.**

*Developed with Claude Code.*

---

## 🎯 Why This Exists

Home Assistant's low-pass filter assumes regular sampling. Real sensors publish whenever they want, and sometimes go silent, so it cannot work.

Typically, a power drops to 0 and its sensor goes silent: the output of Home Assistant's filter stays stuck well above 0.

Lowpass DT's output reaches the real value, even during a silence.

Lowpass DT is also designed to avoid flooding the Recorder, by keeping only what is significant and discarding the rest.

---

## 📋 Version highlights

See [CHANGELOG.md](https://github.com/Cook23/lowpass_dt/blob/v1.4-dev/CHANGELOG.md) for the detail, version by version.

- **v1.4.12** — A range for the source's values (`min_source`, `max_source`): a wrong reading no longer disturbs the filter.
- **v1.4.10** — Options given once for every entry (`suffix`, `tau`…).
- **v1.4.9** — The filtered entity shown on its source's device, with its area.
- **v1.4.4** — Several filters on one source, each with its own `name`.
- **v1.4.1** — An attribute as the source: a thermostat's temperature, a weather's wind speed.

---

## 📑 Table of contents

- [Why This Exists](#-why-this-exists)
- [Version highlights](#-version-highlights)
- [Install](#-install)
- [Configuration](#-configuration)
- [Fine-Tuning](#-fine-tuning)
- [Parameters](#-parameters)
- [What Makes It Different](#-what-makes-it-different)
- [Architecture](#-architecture)
- [Performance](#-performance)
- [Known Limitations](#-known-limitations)
- [License](#-license)
- [Author](#-author)
- [References](#references)

---

## 📦 Install

### Home Assistant versions

Home Assistant 2025.1 or later. The integration is tested automatically on 2025.1, 2025.6, 2025.10, 2026.2 and 2026.10.

### Marketplace (recommended)

1. *Settings › Marketplace*; the first time, accept its warning
2. **Add from link** (top right): `https://github.com/Cook23/lowpass_dt`. The first time, Home Assistant asks to connect GitHub
3. Select *Lowpass DT* in the list, then **Install**
4. Add `lowpass_dt:` to `configuration.yaml` — see [Configuration](#-configuration)
5. Restart Home Assistant

Before Home Assistant 2026.11, the Marketplace is HACS: *HACS › ⋮ › Custom repositories*, the same link, type *Integration*.

### Manual install

1. Download this repository
2. Copy its `custom_components/lowpass_dt` folder into `config/custom_components/`
3. Add `lowpass_dt:` to `configuration.yaml` — see [Configuration](#-configuration)
4. Restart Home Assistant

---

## ⚙ Configuration

### One sensor

```yaml
lowpass_dt:
  sensors:
    - source: sensor.temperature
```

This creates `sensor.lp_temperature`, the filtered temperature. Restart Home Assistant after each change of the configuration.

Only `source` is required. The option you are most likely to set is `tau`, how strongly the measurement is smoothed, in seconds (60 by default) — see [Fine-Tuning](#-fine-tuning):

```yaml
lowpass_dt:
  sensors:
    - source: sensor.temperature
      tau: 600
```

A typo in an option's name or an invalid value is reported as a warning in the log, and the option takes its default.

### Several filters on one sensor

Give each one a `name`:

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

### Many sensors at once

```yaml
lowpass_dt:
  patterns:
    - match: "sensor.temperature_*"
```

Every entity that matches and whose value is a number gets its filtered entity, and each filter adapts to its source by itself. See [Patterns](#patterns) for the details.

### Which entry applies

**Only one entry applies to an entity.** When several match it, the order is:

1. **`sensors:` first:** if the entity is named there, that entry applies, whatever the patterns.
2. **Then `patterns:`, from top to bottom:** the first one that matches applies, the following ones are ignored. So write the most precise patterns first, the widest last.

```yaml
lowpass_dt:
  suffix: "*"
  sensors:
    - source: sensor.ecowitt_wind_direction
      tau: 300
  patterns:
    - match: "sensor.ecowitt_*_temperature"
      tau: 1200
      min_source: -30
    - match: "sensor.ecowitt_*"
      tau: 600
      round: 1
```

| Entity | Entry that applies | Its settings |
|---|---|---|
| `sensor.ecowitt_wind_direction` | the one in `sensors:` | `tau: 300` |
| `sensor.ecowitt_outdoor_temperature` | the first pattern | `tau: 1200`, `min_source: -30` |
| `sensor.ecowitt_humidity` | the second pattern | `tau: 600`, `round: 1` |

**The settings of several entries never add up:** the temperature does not get `round: 1` from the second pattern. Only the options given directly under `lowpass_dt:` complete every entry, here `suffix` — see [Options for every entry](#options-for-every-entry).

If the two patterns were in the reverse order, `sensor.ecowitt_*` would take the temperatures too, and the other pattern would never be used.

The only way to get several filters on one entity is to name it several times in `sensors:` — see [Several filters on one sensor](#several-filters-on-one-sensor).

An entity's state and each of its attributes count separately: an entry for the state does not prevent another one from filtering an attribute.

### Options for every entry

An option given directly under `lowpass_dt:` applies to all the entries, of `sensors:` and of `patterns:`. An entry that gives its own keeps it:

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

This works for every option except those that belong to a single entry: `source`, `match`, `attribute`, `name` and `unique_id`. An entry with a `name` does not take the common `prefix` and `suffix`.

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
      device_class: moisture        # to choose it yourself
  patterns:
    - match: "climate.*"
      attribute: current_temperature
```

Many useful measurements are not the state of an entity but one of its attributes: the temperature of a thermostat, the wind speed of a weather entity. With `attribute`, the filter reads that attribute instead of the state. The source can be of any domain (`weather`, `climate`, `sun`, `light`…), and the result is an ordinary sensor. You can filter several attributes of one source, and its state as well.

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

The defaults suit most sensors. To go further, set `tau` first, as everything rests on it, then the deadband if needed.

### 1. `tau`: how strongly it smooths

`tau` is a duration, in seconds. Variations much shorter than `tau` are erased, those much longer are kept. After a sudden change, the filtered value has covered about two thirds of the way after one `tau`, and nearly all of it after three.

It does not depend on how often the sensor sends its values. Choose it from what you measure:

- **the time below which an event is not worth recording to you** — a kettle running for two minutes hardly matters for the month's bill —, or
- **the time what you measure takes to react.**

**An example, very approximate: a house's temperature.** You come back from holidays, the house is at 15 °C and you set the thermostat to 20 °C. How long until it reaches 18 °C, about two thirds of the way? No need to try it: everyone knows "we'll be cold for a few hours", so `tau` is a few hours. That is precise enough, whether the thermometer sends a value every second or every minute.

**It needs enough values to smooth:** `tau` should be at least about **10 times the usual interval between two values** of the sensor. With a value every minute, a `tau` of 10 minutes or more; with a `tau` of 30 s, a value every few seconds.

**To adjust it,** set `deadband: 0` for a day or two and plot the sensor and its filtered value together. Change `tau` until the filtered curve keeps the real variations and drops the noise. Then remove `deadband: 0`.

**If the sensor slows down,** nothing breaks: the filtered value stays right and reaches the sensor's value. There is just nothing left to smooth.

### 2. The deadband: what gets written

The deadband is the smallest change worth writing. It is there so as not to flood the Recorder, Home Assistant's database, while keeping what matters:

- a **real change**, such as a big appliance starting, is written at once;
- while the measurement just **lives**, a point now and then;
- a **small difference that lasts** is written in the end, so when the sensor holds still, the filtered value ends up equal to it.

**Automatic (default).** The filter watches how much the measurement usually varies, and takes twice that as the deadband. On a simulated household power consumption, this divides the writes by 15 to 20, and an appliance starting is written within 10 to 30 s.

- **It needs time to learn:** about 300 × `tau`, so 5 hours with `tau: 60`, 12 days with `tau: 3600`.
- **`deadband_k_sigma`** (2 by default) sets how soon a change is written. Lower, 1.5 for example: sooner, for about 10 % more writes. Higher: later, with fewer writes.
- **`deadband_tau_sigma`** (100 × `tau` by default) sets how far back it looks to know what is usual. Longer: it remembers rarer events. Shorter: it adapts faster, but writes more after a quiet period.

**Fixed.** Set `deadband` in the sensor's unit when you know the smallest change you want to see: `deadband: 50` for the smallest appliance on a power sensor.

**None.** With `deadband: 0`, every filtered value is written, within the limit of `max_rate_dt`.

#### Large steps

A large step makes the automatic deadband wider for a while, so the next change is written a little later. If a sensor often jumps from one level to another and you want each jump sooner, lower `deadband_k_sigma` to 1.5, or set a fixed `deadband`.

#### Very small values

The automatic deadband is never below 0.001 in the sensor's unit. If all the variations are smaller than that, set `deadband` and `round` yourself, or use a smaller unit.

#### Examples

```yaml
lowpass_dt:
  sensors:
    # Fixed deadband: a change of 5 W is published at once, a smaller one only if it lasts
    - source: sensor.oven_power
      tau: 30
      deadband: 5

    # Automatic deadband, quicker to adapt to a wind that rises or falls
    - source: sensor.wind_speed
      tau: 20
      deadband_tau_sigma: 600     # looks back over 10 minutes
      deadband_k_sigma: 1.5       # writes sooner than the default (2)

    # A battery's power, often jumping, each jump wanted at once: no deadband
    - source: sensor.battery_power
      tau: 5
      deadband: 0

    # One decimal, whatever the deadband
    - source: sensor.room_temperature
      tau: 300
      round: 1
```

### 3. How often it writes

`max_rate_dt` and `min_rate_dt` rarely need to be changed:

- **`max_rate_dt: 10`** — not more than one write every 10 seconds. It protects the Recorder; the automatic deadband almost never reaches it. Around a [silence](#-silence-detection), a few writes may come closer together, so that the curve is right.
- **`min_rate_dt: 3600`** — at least one publish every hour while the sensor is sending, even if the value is stable. Home Assistant records it only if the value has changed.

#### Why `max_rate_dt` is smaller than `min_rate_dt`

Both are durations in seconds, but they are named after the *rate* they give, and a high rate is a short interval. The highest rate, one write every 10 s, is therefore a smaller number than the lowest rate, one every 3600 s.

So `max_rate_dt` must be smaller than `min_rate_dt`. If it is not, both take their defaults, with a warning. If you set only one, the other follows when needed: `min_rate_dt: 2` alone sets `max_rate_dt` to 1, `max_rate_dt: 7200` alone sets `min_rate_dt` to 14400.

---

## 📘 Parameters

| Parameter | Type | Unit | Default | Description |
|-----------|------|------|---------|-------------|
| `source` | string | — | required in `sensors:` | Entity to filter, of any domain, or one of its attributes (`climate.salon.current_temperature`) |
| `match` | string | — | required in `patterns:` | Entities to filter, of any domain, with wildcards (`sensor.temperature_*`, `input_number.*`) — see [Patterns](#patterns) |
| `unit` | string | — | the source's | Unit of the filtered entity, to choose it yourself |
| `device_class` | string | — | the source's | Device class of the filtered entity: one of Home Assistant's, or `none` |
| `state_class` | string | — | the source's | State class of the filtered entity: `measurement`, `total`…, or `none` |
| `attribute` | string | — | None | Filter this attribute instead of the state, or a sub-attribute by its path (`forecast.0.temperature`) — see [Filtering an attribute](#filtering-an-attribute) |
| `min_source` | float | the source's | none | Lowest value accepted from the source — see [Range of the source](#range-of-the-source) |
| `max_source` | float | the source's | none | Highest value accepted from the source |
| `over_range_source` | string | — | `limit` | What becomes of a value out of that range: `limit` or `unknown` |
| `tau` | float | seconds | 60 | How strongly it smooths — see [Fine-Tuning](#1-tau-how-strongly-it-smooths) |
| `prefix` | string | — | `lp_` | Start of the entity_id: `sensor.power` gives `sensor.lp_power` |
| `suffix` | string | — | `(Filtered)` | Suffix of the name: *Pressure (Filtered)* — see [Names and devices](#names-and-devices) |
| `name` | string | — | None | Name of the filtered entity, instead of the source's with `prefix` and `suffix`. It gives the entity_id too: `Power (smooth)` is `sensor.power_smooth`. In `sensors:` only |
| `unique_id` | string | — | auto | Identifier of the filtered entity, when two entries would otherwise give the same one. In `sensors:` only |
| `deadband` | float | the source's | automatic | Smallest change worth writing; `0`: none — see [The deadband](#2-the-deadband-what-gets-written) |
| `deadband_tau_sigma` | float | seconds | 100 × `tau`, at least 10 | Automatic deadband: how far back it looks to know what is usual |
| `deadband_k_sigma` | float | — | 2 | Automatic deadband: how many times the usual variation. Lower: a change is written sooner |
| `min_rate_dt` | float | seconds | 3600 | Longest interval between two publishes |
| `max_rate_dt` | float | seconds | 10 | Shortest interval between two writes (0: no limit). Must be smaller than `min_rate_dt` — see [How often it writes](#3-how-often-it-writes) |
| `round` | int | decimals | automatic | Decimals of the filtered value: `2` gives 12.35 for 12.3456; `-1` rounds to tens. Automatic: chosen from the deadband (6 at most; 2 with `deadband: 0`) |
| `circular` | number, string or `false` | the source's | automatic | For angles: the value of a full turn (`360`, `2pi`), or `false` for never — see [Angles](#angles) |
| `silence` | string | — | `last` | What is shown while the sensor is silent: `last`, `zero` or `unknown` — see [During a silence](#during-a-silence) |
| `debug` | boolean | — | false | Add the filter's internal values to the entity's attributes |

### Names and devices

- **A source on a device:** the filtered entity is put on that device, as Home Assistant's own helpers do (derivative, utility_meter…). Home Assistant shows the device's name first: *Météo-France Pression atmosphérique (Filtered)*, or *Météo-France (Filtered)* for the device's main entity. A `name` is shown after the device's name too.
- **A source without a device:** its name and the suffix, *Pressure (Filtered)*.
- **An `entity_id` you rename in Home Assistant is kept.**

### Patterns

- A pattern filters the entities, of any domain, whose value is a number. One without a value at startup gets its filtered entity once it has a number. With `attribute`, it filters the entities that have this attribute.
- When several entries match the same entity, only one applies — see [Which entry applies](#which-entry-applies).
- Each pattern creates 100 filtered entities at most.

### When a source disappears

- **Found by a pattern:** its filtered entity is kept at the first start of Home Assistant without the source, shown *no longer provided by the integration*, and removed at the next restart if the source is still missing. A source that is only late gets its filtered entity back as it was.
- **Named in `sensors:`:** its filtered entity stays as long as the entry does. Once you remove the entry, it goes the same way, at the second restart.
- **The whole `lowpass_dt:` section removed:** all the filtered entities are removed at once.

### Range of the source

Some sensors give a wrong value now and then: 85 °C or -127 °C from a faulty probe, -2 W from a meter at rest. Set the lowest and the highest value you accept, or only one of them:

```yaml
lowpass_dt:
  sensors:
    - source: sensor.power
      min_source: 0                 # -2 W counts as 0 W
  patterns:
    - match: "sensor.*_temperature"
      min_source: -30
      max_source: 60
      over_range_source: unknown    # 85 °C is ignored
```

`over_range_source` chooses what becomes of a value below `min_source` or above `max_source`:

- **`limit` (default):** it is replaced by the bound. For a value that goes slightly over.
- **`unknown`:** it is ignored, as when the sensor itself is *unknown*: the filter goes on with the last good value. For a value that makes no sense. If it lasts, the sensor is considered silent — see [During a silence](#during-a-silence).

The range is in the unit of the filtered entity: for a light's brightness, in `%`.

### Angles

359° and 1° average to 0°, not 180°: an angle is averaged around the circle, as in Home Assistant's statistics.

- **Automatic (default):** a source in `°`, or with the state class `measurement_angle`, is an angle, a full turn being 360. Not one in `°` whose name says it is no direction (`elevation`, `altitude`, `zenith`, `inclination`, `latitude`).
- **`circular: false`:** never an angle.
- **`circular: 360`, `circular: 2pi`…:** an angle whose full turn has that value.

A `total_increasing` source is never an angle. The values are the same as those of the `circular` option of [history-explorer-card](https://github.com/Cook23/history-explorer-card).

### Meters

The filtered value of a meter (state class `total_increasing`) never goes down, except when the meter is reset; it then starts again from the new value. A small dip is held: the filtered value waits until the meter passes it again.

A reset is a drop of more than 10 %, Home Assistant's own rule, plus a small margin so that a mere change of rounding (0.2 then 0.17) is not taken for one. A meter that goes down in several small steps is recognized too.

### During a silence

Once the source stops publishing and the output has reached its last value, `silence` chooses what is shown:

- **`last` (default; `none` is the same):** the last value.
- **`zero` (or `0`):** 0, for a source that says nothing once its device is off (power, current…). When it resumes, the output rises from 0.
- **`unknown`:** *unknown*, when nothing can be said of the value. When the source resumes, the output starts again from the last value.

On a meter (`total`, `total_increasing`), `zero` shows *unknown*: Home Assistant's statistics would take a 0 for a reset.

---

## 🧠 What Makes It Different

### ✔ It counts time, not values

When a Home Assistant sensor sends nothing, its last value still holds. The filter works the same way: each value counts for as long as it lasted. A peak of 2 seconds counts for 2 seconds, even if it comes after an hour without any news.

- The smoothing is the same whether the sensor sends every 5 seconds or every 5 minutes.
- The filtered value never goes beyond the sensor's own values, and does not jump after a long gap.
- Between two values, the filtered value goes on moving toward the last one. On a slow sensor, such as a weather updated every 10 minutes, it follows a new value at once.

### ✔ Silence detection

The filter learns how often the sensor usually sends. When nothing has come for clearly longer than that, or for one `tau`, it considers the sensor silent. It does not freeze:

- it goes on, by itself, to the sensor's last value, and stops there;
- it then shows that value, or what [`silence`](#during-a-silence) asks for;
- when the sensor resumes, it adds a point at the end of the silence, so that a graph shows a flat line and not a slope between the two ends. This point differs from the last value by one more decimal, as Home Assistant would not record it otherwise. Meters have none.

**A sensor repeating exactly the same value** may be taken for silent, since Home Assistant does not report a value that does not change. It makes no difference: the filtered value goes to that same value.

**A sensor sending about every second, with a short `tau`,** may be taken for silent after an ordinary delay. It does no harm: no wrong value is published.

### ✔ Adaptive deadband

The filter learns how much each measurement usually varies, and writes only what stands out. Nothing to set by hand, whether it is a power of thousands of watts or a temperature of a few tenths of a degree. Typically, 10 times fewer writes or better, and the real changes are all there. See [The deadband](#2-the-deadband-what-gets-written).

---

## 🏗 Architecture

How the code is organized, and where a change goes: [ARCHITECTURE.md](ARCHITECTURE.md).

---

## 📈 Performance

- It works only when a sensor sends a value, during a silence, or while a filtered value is still moving.
- The cost of a filter does not depend on how many there are.
- With `patterns`, each change of any entity is compared with the patterns: a small cost.

---

## ⚠ Known Limitations

- Configured in YAML only, not in Home Assistant's interface
- After a large step, changes are written a little later for a while — see [Large steps](#large-steps)
- Silence detection cannot be turned off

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

For those who want the calculation. None of it is needed to use the integration.

### The filter

```
dt[n]    = t[n] - t[n-1]
alpha[n] = 1 - exp(-dt[n] / tau)
y[n]     = y[n-1] + alpha[n] * (x[n-1] - y[n-1])
```

This is the exact first-order low-pass of a value held between two samples (**zero-order hold**): `dt[n]`, the time just elapsed, weighs `x[n-1]`, the value in effect during that time, and not `x[n]`, which has only just arrived. The result does not depend on how the time is split: one step of 5 minutes or sixty steps of 5 seconds give the same output.

### The silence

```
dt_silence = min(mean(dt) + 3σ + 0.1 s, tau)      (never less than 1 s)
```

The mean and σ are those of the intervals between the source's values, over a moving average. During a silence, the last value is injected at the mean interval (at most `tau`, at least 1 s) until the output reaches it.

What counts as a value: for a state, every change Home Assistant reports, even to the same value (another attribute changed, or `force_update`); for an attribute, only a new value of it.

### The deadband

```
D  = k × σ(y)                      (or the fixed deadband)
e  = y − y_last_published
Δt = time since the last written value
i  = e × Δt / tau
Publish if |e| ≥ D  or  |i| ≥ D
```

σ is the variability of the filtered output, over a moving average whose time constant starts at 10 × `tau` and grows to `deadband_tau_sigma`. The integral term `i` writes a small deviation that lasts: half the deadband after 2 × `tau`, a tenth after 10 × `tau`.

The deadband has nothing to do with the measurement's uncertainty: it sorts what is **significant** from what is not. This is a form of **adaptive delta encoding**, also known as *send-on-delta* or *level-crossing sampling*, close to adaptive delta modulation and to Rice's level-crossing theory.

### Bibliography

- Rice, S. O. (1944–1945). *Mathematical Analysis of Random Noise*. Bell System Technical Journal.
- Proakis, J. G., & Salehi, M. *Digital Communications*. McGraw-Hill.
- Gubner, J. A. *Probability and Random Processes for Electrical and Computer Engineers*. Cambridge University Press.
- Åström, K. J., & Wittenmark, B. *Computer-Controlled Systems: Theory and Design*. Prentice Hall. (Zero-order hold reconstruction)
