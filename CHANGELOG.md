# Changelog

All notable user-facing changes to this integration are documented here.

This changelog starts at **v1.3.14** — earlier versions were not tracked, except for one change of v1.3.10 documented afterwards.

---

## v1.4.12

### Added — the range of the source

- **`min_source`, `max_source`:** the lowest and highest values accepted from the source, one or both. Applied before the filter.
- **`over_range_source`:** what becomes of a value out of them — `limit` (default), replaced by the bound; `unknown`, ignored as when the source is *unknown*.

## v1.4.11

### Fixed

- **A meter's filtered value could go down once after a reset.** When the source jumped up and fell back before the output had followed, nothing lower was published for that reset, and the next small dip was let through instead of being held.
- **A pattern on another domain than `sensor`** (`input_number.*`) got its filtered entities only at the first change of each source after a start: they are now there from the start, as for sensors.
- **A wrong setting ignored without a word:** `max_rate_dt` must be smaller than `min_rate_dt`, otherwise both take their defaults. The log now says so too when one is given under `lowpass_dt:` and the other in an entry.

## v1.4.10

### Added — options for every entry

- **An option given directly under `lowpass_dt:`** (`suffix`, `prefix`, `tau`, `round`, `silence`…) applies to every entry of `sensors:` and `patterns:` that does not give its own. Not `source`, `match`, `attribute`, `name` nor `unique_id`, which name one entity or one source; an entry with a `name` takes no `prefix` nor `suffix` from there. An invalid value there is reported once.

### Fixed

- **A key unknown directly under `lowpass_dt:`** (a typo, `sensor:` for `sensors:`) was not reported in the log: it is now, as in an entry.

## v1.4.9

### Changed — the filtered entity on its source's device

- **Put on the device of its source**, as Home Assistant's own helpers do (derivative, integration, utility_meter, statistics): it shows on that device's page, in its area, and Home Assistant puts the device's name in front of its own — *Météo-France Pression atmosphérique (Filtered)*, *Sun Solar elevation (Filtered)*. Two filtered entities named alike on two devices are no longer the same name. An attribute's source: its entity's device. The device's main entity: *Météo-France (Filtered)*. A `name:` is the entity's own name within the device. A source without a device: unchanged. The `entity_id` and the `source` attribute do not change.

## v1.4.8

### Fixed — the `source` attribute of a filtered attribute

- **It gave the entity alone** (`climate.salon`). The filtered entity's `source` attribute now names what it filters, as written in the configuration: `climate.salon.current_temperature` — a value that can be copied as is into lowpass_dt's `source:` or history-explorer-card's `entity:`.

## v1.4.7

### Fixed — a sun's elevation filtered as an angle around a circle

- **A source in `°` was always taken for an angle around a circle.** A sun's elevation below the horizon, -67.68°, was filtered as 292.32°. A source in `°` whose name — its entity_id or its own name — says it is no direction (`elevation`, `altitude`, `zenith`, `inclination`, `latitude`) is now filtered as a plain number. `measurement_angle` is still always an angle; an attribute keeps its own rule (only a direction's name is an angle).

### Changed — the filtered entity's name without its device's

- **Named after the source's own name.** Home Assistant puts the device's name in front of an entity's in its friendly name (*Météo-France Pression atmosphérique*), and the filtered entity took all of it (*Météo-France Pression atmosphérique (Filtered)*). It now takes the source's own name from Home Assistant's entity registry — the name the user gave it, else the integration's without the device's (`entity_name`, Home Assistant 2026.11; before, the integration's own when it names its entities apart from their device): *Pression atmosphérique (Filtered)*. A source that is its device's main entity, and one without a registry entry, keep their friendly name. The `entity_id` does not change.

## v1.4.6

### Fixed — a meter's filtered value held above it for good

- **A `total_increasing` source going down in steps left its filtered value behind.** A reset of the meter was a value below half of the source's value before it; any smaller drop was held back, as a dip. A source going down in several steps, each less than half, was never seen as reset: the filtered value stayed at the old total until the meter passed it again. A reset is now a drop of more than 10 % — Home Assistant's rule for its statistics; of the value's size, for a negative one — plus 10 steps of the output's rounding (at most 1 in the source's unit), against the source's value before and against the value published, so that a meter going down in steps is seen as well. The 10 steps: a value near zero written with more decimals than before (0.2 for 0.16, then 0.17) is not a reset. A filtered value held above its source this way is freed at the source's next value.

## v1.4.5

### Changed — an angle averaged as Home Assistant does

- **The mean of an angle is the direction of the mean of unit vectors**, as Home Assistant's statistics average a `measurement_angle` and as history-explorer-card does: each value a unit vector, the filter's exponential mean taken on those vectors, the output their direction. It used to be the mean along the circle, by the shortest-way differences. The two agree when the values are close together; they differ when they are spread (a veering wind): 0° then 120° for a quarter of the weight gives 19.1°, no longer 30°. The mean the adaptive deadband's σ is measured around follows the same rule; the vectors are kept across a restart.

## v1.4.4

The 1.4 line is no longer a beta: it is the current version. The 1.3 line stays on the branch `v1.3-legacy`, for fixes only.

Fixes from an independent review of the 1.4 code.

### Added — several filters on one source

- **Two `sensors:` entries on the same source, each with a `name` of its own, give two filters** (two time constants, for instance). Only the last entry used to be created, with no message.

### Fixed — writes during a silence

- **`max_rate_dt` held during the whole convergence.** During a silence, each injected value was written, at the source's rhythm, until the output reached the last value: about 25 writes in two minutes after a step, whatever `max_rate_dt`. They now follow `max_rate_dt`; only the first real value after a silence passes it, as documented.
- **`silence: zero` / `unknown`: the silence value written when the source resumes.** The plateau published, 0 or *unknown* comes at the next injection; a source resuming in between wrote it at the resume, though it had never been shown. It now closes the plateau with the usual marker.
- **`silence: zero`: the output rises from 0 when the source resumes.** Silence meant the device was off, but the filter stayed at the value the source fell silent on: at the resume the output went back to it first, then toward the new value. The filter now holds 0, across a restart too. (`unknown` still starts again from the value the source fell silent on.)
- **The end-of-silence marker could go past the source's range.** Nudged up by 10^-(decimals+1), it went past the maximum when the silence fell on it. It is now nudged toward the new value.

### Fixed — configuration

- **Invalid values taken quietly.** Text, a boolean, `nan` or `inf` for a number (`tau: abc`) gave the default with no message, or was kept (`tau: .inf`); `round: 2.7` became 2. They now give the default with a warning; `round` must be a whole number. `unique_id` in a pattern is reported as ignored, like `name`.
- **Two entries giving the same filtered entity** — the same source without a name of its own, or `sensor.x` and `input_number.x` (both `sensor.lp_x`) — are reported, and the first one is kept: give the other a `name` or a `unique_id`. The last one used to win, with no message from lowpass_dt.

### Fixed — patterns

- **A text sensor not ready at the start got a filtered entity for ever.** A source still *unknown* at the startup scan was filtered; once it showed text, its filtered entity stayed, unavailable. It now waits for a number, unless its filtered entity exists already (a source late at a restart).
- **The limit of 100 filtered entities per pattern** was counted per pattern at the start but for all patterns together afterwards, and past it the startup scan stopped, so that existing filtered entities of the sources after it could be removed. It is now one limit per pattern on both paths, and the scan goes on.

### Changed

- The debug attribute `silent` shows whether the source is silent (it showed whether the output had just resumed).
- HACS installs the 1.4 line from Home Assistant 2025.1 on, the oldest version it is tested with.

### Documentation

- What counts as a sample: for a state, every change Home Assistant reports, even to the same value; for an attribute, only a new value.
- When the end-of-silence marker is written; `min_rate_dt` publishes the value again whatever the deadband, and Home Assistant records it only if it changed; `silence: zero` on a counter shows *unknown*; the automatic deadband never goes under 0.001; the `silence` and `circular` values in the table of parameters; the cost of `patterns`.

## v1.4.3 (beta)

### Changed — a filtered entity without a source is removed at the second restart

- **It was removed at the first start without its source.** A source only late to start (a YAML sensor without `unique_id`, its integration still loading) lost its filtered entity, with what was set on it (renamed `entity_id`, area, name). Now, as Home Assistant does for some entities, the first start without its source keeps it, shown *no longer provided by the integration*; it is removed at the next restart if still without a source. Reloading the integration does not count as a restart. A source back in between keeps its entity as it was.

### Added — sub-attributes

- **A path as the attribute:** an attribute holding a dictionary or a list is read level by level — the key in a dictionary, the index in a list: `attribute: rooms.salon.humidity`, `attribute: forecast.0.temperature`, or written after the entity_id (`source: weather.home.forecast.0.temperature`). As history-explorer-card (1.2) and mini-graph-card read them. The unit, the device and state classes and whether it is an angle come from the last name that is not an index; the name shows each level ("*Home : Forecast › 0 › Temperature (Filtered)*"). An attribute whose own name holds a dot is taken as is.

## v1.4.2 (beta)

### Fixed — `deadband: 0` and silences

- **The injection never stopped, and `silence: zero` / `unknown` never applied.** During a silence the output is driven to the last value, and once it has reached it the injection stops and the `silence` option applies. "Reached" meant "within the deadband" — never true with a deadband of 0: the injection ran for the whole silence, the plateau was never replaced by 0 or *unknown*, and no end-of-silence marker was written. The output has now reached the source once equal to it at the displayed precision (or within the deadband, when there is one).

### Fixed — a new entity's silence detection started late

- **The first interval was taken as tau.** The first value of a new filtered entity was counted as a resumption after a silence, whose length is the silence limit — still `tau`, with no statistics yet. The source's usual interval started at `tau`: with `tau` = 1 hour and a value every 5 s, the silence limit stayed at an hour for about ninety values. The statistics now start from the first real interval.

### Fixed — a meter reset while Home Assistant was stopped

- **The output stayed at the old total.** A `total_increasing` source reset during the downtime (a daily energy meter at midnight) was never recognized as a reset: every lower value was held back until the meter passed the old total again. The value read at startup is now checked like any other.

### Fixed — restarts during a silence

- **A source unavailable at startup was never converged to.** With no value from the source when Home Assistant started (unavailable, or not created yet), the output stayed where it was until the source spoke again — while running, the same source is held at its last value as a silence. It now is at startup too.
- **`silence: zero` / `unknown`: the plateau's value written again at each restart.** Restarted during a silence, the entity wrote the source's last value once more before 0 or *unknown*. That the silence value is shown is now kept across a restart.
- **The last value written twice when a silence starts already converged.** The periodic injection started even when the first injected value had already reached the source, and wrote it again.

### Fixed — an attribute source unavailable lost its unit and device class

- **They went to none during the silence.** An unavailable source has no attributes: the filtered attribute's unit and device class were derived again from nothing at each injected value, and came back with the source. They are now kept.

### Fixed — an invalid value in a pattern filled the log

- **Reported again at each change of each source.** A pattern was built again, with its warnings, at every state change of every source it matched: an invalid `tau`, or a `name` in a pattern (where it does not apply), wrote two warnings per value of each sensor. Each pattern is now checked once, when the integration loads, and a source already filtered is skipped at once. The limit of 100 entities per pattern is reported once too.

## v1.4.1 (beta)

### Added — an attribute as the source

- **`attribute:`** (in `sensors:` and `patterns:`): the filter reads that attribute of the source instead of its state — a weather's `wind_speed`, a thermostat's `current_temperature`, the sun's `azimuth`. The filtered entity is an ordinary sensor, `sensor.lp_<source>_<attribute>`, named "*Source : Attribute (Filtered)*". Only a new value of the attribute is a sample. A pattern with `attribute` applies to entities of every domain that have it.
- **Unit** as in [history-explorer-card](https://github.com/Cook23/history-explorer-card): the one the value gives (`12.5 °C`), else the one Home Assistant shows the attribute in (a weather's `*_unit` attributes, Home Assistant's temperature unit, `%` for a brightness or a position, an `X_unit` attribute).
- **Device class and state class** derived from the unit, the source's domain, then the attribute's name; `measurement` unless the device class requires otherwise. An attribute in `°` is circular only when its name says it is an angle around a circle (`bearing`, `azimuth`…), not a sun's elevation.
- **Written after the entity_id**, as in the card: `source: climate.salon.current_temperature` is the same as `attribute: current_temperature`.

### Added — `unit`, `device_class` and `state_class`

- Set on any filtered entity — a state or an attribute — they win over the source's or the derived ones (`none` for no device class or state class). With `unit:` alone on an attribute, the device class is derived from that unit. An invalid value is ignored with a warning.

### Fixed — `min_rate_dt` or `max_rate_dt` alone

- `min_rate_dt` set below 10 s without `max_rate_dt` (`min_rate_dt: 2`, to write at least every 2 s) conflicted with the default `max_rate_dt` of 10 s: both were set back to their defaults, with a warning, and the heartbeat was an hour. The other one now follows: `max_rate_dt` becomes half of `min_rate_dt` (and `min_rate_dt` twice a `max_rate_dt` set alone above an hour). Both set and in conflict: still the defaults, with a warning. (Reported in [discussion #6](https://github.com/Cook23/lowpass_dt/discussions/6) by [@ahemwe](https://github.com/ahemwe).)

### Fixed — timers started right after each sample

- After each sample, the silence timer and the tracking between samples were started on the next turn of Home Assistant's event loop instead of at once — a leftover of the time the injection ran in a worker thread. They are now started at once, so the timing no longer depends on how busy the loop is. No visible change in normal use; it makes the behavior reproducible on every Home Assistant version tested.

## v1.4.0 (beta)

### Fixed — a new filtered entity had no silence detection until the next restart

- **No silence detection on a new entity.** A new filtered entity was first registered under an id taken from its name (`sensor.temperature_filtered`), then renamed to its real id (`sensor.lp_temperature`). Home Assistant removes and re-adds an entity to rename it, and the removal stopped the silence detection for good: until the next restart, a silent source left the filtered value where it was. The entity is now registered directly under its real id.
- **An entity_id renamed in Home Assistant is kept.** It used to be set back at once to `lp_…`, and the rename also stopped the silence detection. The silence detection now starts again whenever the entity is re-added.
- **A broad pattern filtered the filtered entities.** With a pattern such as `sensor.*`, the temporary id of a new filtered entity was not recognized as one of the integration's own: it was filtered again, and so on (`lp_lp_lp_…`), up to 100 entities or an error. Every entity of the integration is now recognized, even renamed.

### Fixed — the silence injection ran outside Home Assistant's event loop

- **Filter state changed from a worker thread.** The timers that detect a silence and inject the last value ran in a worker thread of Home Assistant, which changed the filter state while the event loop used it: the result of a silence could depend on how the two interleaved (seen in the tests: the same silence ended differently from one run to the next). Python 3.14, on which Home Assistant now runs, also reports it as an error in debug mode. They now run in the event loop.

### Fixed — `deadband_tau_sigma` had no effect on entities created since March 2026

- **The time constant of the σ estimate stayed at its minimum.** The adaptive deadband estimates σ with an EMA whose time constant starts at 10 × `tau` and grows with time up to `deadband_tau_sigma`. Its starting time was only recorded when the filter had no value yet — but since March 2026 the filter gets its value (last state, or the source's) before any sample. On every entity created since, the time constant stayed at 10 × `tau`, and `deadband_tau_sigma` changed nothing; the "Publish blocked by max_rate_dt" message never appeared. Entities created before kept their starting time across restarts and were not affected. The starting time is now recorded at the first sample, including on entities saved without it.

### Fixed — patterns

- **A source without `unique_id` lost its filtered entity at each start.** A sensor that is not in the entity registry (a YAML sensor without `unique_id`) was filtered as soon as it changed, but the startup scan only looked at the registry: its filtered entity was then removed as an orphan at each start — with the name, icon or area set in the UI — and created again at the next change. The startup scan now also looks at the sensors that have a state.
- **Nothing was scanned after a reload.** Patterns were scanned, and orphans cleaned up, only when Home Assistant finished starting: after a reload of the integration, a matching source got its filtered entity back only at its next change. The scan now runs at once when Home Assistant is already running.
- **Dates and text sensors were filtered as numbers.** A pattern also matched sensors whose state is not a measurement, and `2026-10-10` was read as 2026 with `-10-10` as its unit. A state is now a number, optionally followed by a unit that does not start with a digit or a separator: dates, times, version numbers and decimal commas are not measurements. Patterns only create filtered entities for numeric sources.

### Fixed — the name of the filtered entity follows a renamed source

- **A source renamed in Home Assistant kept its old name on the filtered entity until the next restart.** The friendly name was taken from the source once, at its first change. It now follows every rename of the source, and the state is written only when the name changes — never at each value of the source.

### Fixed — decimals

- **The first value had one decimal more than the next ones.** With the dynamic rounding (no `round` set), the number of decimals is derived from the deadband, with a hysteresis so that it does not flicker. The first value used a different formula, which gave one decimal more than every following value with the same deadband. Both now agree.

### Changed — the exact first-order low-pass

- **`alpha = 1 − exp(−dt / tau)`** instead of `dt / (tau + dt)`. The former is the exact solution of a first-order low-pass whose input is held over `dt` (zero-order hold); the latter was only close to it for `dt` small compared to `tau`. The output no longer depends on how often it is computed: one step of 5 minutes or sixty steps of 5 seconds give the same value, whatever the source's rhythm and the injections during a silence. In the normal regime (`tau` about 10 times the source's period) the change is barely visible; it matters when a source slows down beyond `tau` — a step on a source reporting every 10 minutes with `tau` = 2 minutes used to reach 83 % of the new value where the first order reaches 99 % — and for the curve right after a silence.

### Changed — no more delay of one sample on slow sources

- **The output follows its course between samples.** With the zero-order hold, a new value is in effect from the moment it arrives, but the filter used to be computed only at the next sample (or once a silence was detected): on a slow source, the output stayed where it was for a whole period before moving — about 10 minutes on a weather sensor updated every 10 minutes. The output is now computed along its known course between samples (every `max_rate_dt`, or `tau` / 100 if longer) and published whenever it moves by the deadband, as usual. On sources reporting faster than that, nothing changes; on slow sources, the curve starts moving at once and gets a few more points along its way (in the tests: a weather sensor written 46 times instead of 24 over 8 hours, three times closer to the first-order curve).

### Changed — fewer warnings in the log

- Normal events are no longer logged as warnings: a new filtered entity, the removal of an orphan, a broad pattern skipping the integration's own entities (debug), a publish held back by `max_rate_dt` (debug), a `total_increasing` value held back (debug) or accepted after a reset. Warnings are kept for configuration errors.

---

## v1.3.17

### New — angles detected automatically (`circular`)

- **A wind direction filtered without `circular` was averaged as a plain number.** Around the north, 359 and 1 averaged to 180 — the filtered value swung to the south each time the wind crossed 0/360. Angles are now detected automatically: a source with state class `measurement_angle`, or a unit of exactly `°` (not `°C` or `°F`), is filtered as circular with a period of 360, without any configuration. The detection is logged.
- **Values of `circular`** — the same as the `circular` option of [history-explorer-card](https://github.com/Cook23/history-explorer-card) (v1.1.46), which draws angles without jumps at 0/360:
  - absent, `null` or `none`: automatic (new — see above);
  - `false`: never circular (new — it used to be read as a period of 0, with a warning);
  - a number, quoted or not (`360`, `"360"`, `6.28`): that period (unchanged);
  - `2pi`: a period of 2π — upper or lower case, spaces now ignored (`2 PI`);
  - anything else, or a period of 0 or less: circular mode off, with a warning in the log (unchanged).
- **Switching to circular keeps a sane deadband.** A filter state saved in the other mode — a wind direction averaged as a plain number before this version, whose σ reaches ~150° — would have held the adaptive deadband wide open for hours. When the period changes (circular detected after the upgrade, or turned on or off in the configuration), the filter restarts from the source's current value with fresh deadband statistics. The period is now saved with the filter state.
- A circular value is always published within [0, period): 359.9996 rounded to 2 decimals is published as 0, not 360.

---

## v1.3.16

### Fixed — better entity management

- **Filtered entity never created when its source was unavailable at startup.** A pattern-matched source that was `unavailable` when Home Assistant finished starting was skipped by the startup scan, and its later creation was then blocked because the filtered entity already existed in the entity registry from a previous session. The filtered entity stayed an inactive Home Assistant placeholder until the next restart, with no unit of measurement — so any value written to it (by an automation, for instance) reached the Recorder without a unit. The filtered entity is now created as soon as its source reports a valid value.
- **Orphaned filtered entities left behind when no pattern is configured.** Filtered entities whose explicit entry has been removed from the configuration are cleaned up at startup, but that cleanup only ran when at least one pattern was configured. With explicit entries only, a removed entry left its filtered entity behind as an unavailable leftover to delete by hand. The cleanup now always runs.

### Fixed — filtering

- **End-of-silence marker skipped after a real silence (regression in v1.3.15).** The marker decision reused the regular publish test, which compares the filter output with the last published value. Since the v1.3.15 zero-order hold, the output only starts moving toward a newly arrived value at the next sample, so at the moment the source resumed the output was still on the plateau and the marker was skipped — Home Assistant drew a diagonal across the whole silence again. The marker is now decided on the newly arrived value itself: it is published when the output converged during the silence and the new value departs from the published plateau by at least the deadband.
- **Jump of the filtered value after a Home Assistant restart.** At startup, the source's current value was used for the first injection with the whole downtime as its time step, as if that value had been in effect during the entire shutdown. With a downtime comparable to `tau`, the output could jump a large fraction of the way toward that startup value (for example from 400 to about 200 with `tau: 60`, a one-minute restart and a source reading 0 at startup), then come back. The startup value is now handled as a regular sample under the same zero-order hold rule: the downtime is weighted on the last value known before shutdown, and the startup value only takes effect from startup onward.
- The filter state restored at startup is no longer overwritten by the last published (rounded) value, which could introduce a small step.
- Non-finite source values (`nan`, `inf`) are now ignored instead of permanently corrupting the filter state.

### Fixed — configuration and logging

- **Log flooded with `Publish blocked by max_rate_dt` warnings with a fixed deadband.** The warning is meant to flag an adaptive deadband that keeps hitting the rate limiter once σ has settled. With a fixed deadband — `deadband: 0` in particular, which every sample exceeds — reaching `max_rate_dt` is the normal behavior, and a 1 Hz source logged a warning for nearly every blocked sample (several hundred in 20 minutes). The warning is now only issued in adaptive mode.
- **Inconsistent settings for a source matching several patterns.** At startup the last matching pattern applied, while a source appearing later took the first one, so the same source could be filtered with a different `tau` depending on when its filtered entity was created. The first matching pattern in the list now applies in both cases.
- **Unknown configuration keys silently ignored.** A typo — `sensor:` instead of `sensors:`, or a misspelled parameter — disabled the affected entries or parameters without any message. Unknown keys are now reported as warnings in the log.

### Documentation

- The README now describes the adaptive deadband accurately: σ measures the variability of the filtered output — noise, plus any real movement within the `deadband_tau_sigma` window — not noise alone.

---

## v1.3.15

### Fixed

- **End-of-silence marker firing without a real silence.** The marker introduced in v1.3.14 was gated only on the silence timer having expired, not on whether the output had actually had time to converge to the frozen source value. With a short `tau` relative to the source's real update rate, the timer could expire and the source resume again before a single injection had meaningfully moved the filtered output — the marker still fired, publishing the raw source value even though the output was nowhere near it. This showed up as a brief, incorrect spike/dip in the filtered curve (reported as [#3](https://github.com/Cook23/lowpass_dt/issues/3) by [@capeleiro](https://github.com/capeleiro)). The marker now also requires the output to have converged to the last known source value (using the same convergence check already used for injected updates) before firing — if the source resumes before convergence, there was never a real flat plateau to mark, so none is published.

### Changed

- **Zero-order hold (ZOH) time-aware integration.** The low-pass filter now applies `dt[n]` to the *previous* known value (`x[n-1]`) instead of the newly arrived one (`x[n]`):

  ```
  y[n] = y[n-1] + alpha[n] * (x[n-1] - y[n-1])
  ```

  Previously, `dt[n]` was applied to `x[n]`, which implicitly assumed the new value had been in effect for the entire preceding interval. For sparse or impulsive signals (short spikes on an otherwise infrequently-updating source), this overweighted the spike relative to its actual duration. The ZOH formulation fixes this by only ever weighting a value by the time it was actually known to be in effect.

  This introduces a one-sample delay and is the new default behavior — no configuration option is provided to revert to the previous formulation. The effect is negligible on continuous, regularly-sampled signals and only becomes noticeable on sparse, spiky sources — exactly the case this change addresses.

  Suggested by [@capeleiro](https://github.com/capeleiro) in [#4](https://github.com/Cook23/lowpass_dt/issues/4).

---

## v1.3.14

### Fixed

- **End-of-silence marker to avoid misleading diagonal interpolation.** When a source resumes after a silence period, Home Assistant's `line` graph mode only has two recorded points to work with — the last value before silence and the first value after resume — and draws a straight diagonal between them. This visually suggests the value was progressively changing throughout the silence, when in reality the source simply stopped reporting and the true value stayed flat the whole time. The graph should show a horizontal plateau, not a slope.

  A marker point is now published just before the source resumes, carrying a value almost identical to the one recorded right before silence — deliberately *not* strictly identical, since the Recorder would otherwise consider it insignificant and discard it. This forces Home Assistant to render a flat plateau followed by a sharp step, correctly reflecting that the value was frozen during the silence rather than drifting.

### Changed

- `should_publish()` now compares against the sensor's actual published state (`sensor._attr_native_value`) instead of a separate internal copy (`core.last_published`), removing a possible desync between what the filter believes was last published and what Home Assistant actually shows. `core.last_published`, along with the now-unused `finalize_publish()` / `export_state()` / `import_state()` helpers built around it, has been removed; `core.time_last_pub` is set directly.
- `should_publish()` accepts a new `marker` parameter, allowing a check to be performed without triggering a real publish — used internally to decide when the end-of-silence marker should fire.

## v1.3.10

*(documented afterwards, in v1.4.1)*

### Changed — a margin of 0.1 s in the silence detection

- The silence threshold became `mean + 3σ + 0.1 s` (it was `mean + 3σ`) — the mean and σ being those of the intervals between the source's values. On a very regular source, σ is close to 0, and it is exactly 0 at first (the statistics start from the first interval alone): the threshold was then the usual interval itself, and a value arriving a few milliseconds late — Home Assistant's own latency — was taken for a silence, at almost every value. The margin absorbs that jitter. Below 1 s, the threshold's floor of 1 s already does. It does not cover a skipped value (an interval twice the usual one), which is a silence by this rule.
