DOMAIN = "lowpass_dt"                             # integration domain name

# an entity's options in the entity registry: the run of Home Assistant that found its source
# gone (removed at the next restart if still so)
ABSENT_SINCE_RUN = "absent_since_run"

CONF_SENSORS = "sensors"                          # list of explicit sensor configs
CONF_SOURCE = "source"                            # source entity_id for filtering
CONF_PATTERNS = "patterns"                        # list of pattern-based configs
CONF_MATCH = "match"                              # fnmatch pattern for auto-matching sensors
CONF_ATTRIBUTE = "attribute"                      # filter this attribute of the source, not its state
CONF_UNIT = "unit"                                # unit_of_measurement, overriding the source's / the derived one
CONF_DEVICE_CLASS = "device_class"                # device_class override ('none': no device_class)
CONF_STATE_CLASS = "state_class"                  # state_class override ('none': no state_class)

CONF_MIN_SOURCE = "min_source"                    # lowest value accepted from the source
CONF_MAX_SOURCE = "max_source"                    # highest value accepted from the source
CONF_OVER_RANGE_SOURCE = "over_range_source"      # a value out of them: limit (to the bound) / unknown (ignored)

CONF_NAME = "name"                                # explicit friendly name override
CONF_PREFIX = "prefix"                            # prefix for generated entity_id
CONF_SUFFIX = "suffix"                            # suffix for generated friendly_name

CONF_UNIQUE_ID = "unique_id"                      # force unique_id (explicit sensors only)
CONF_CIRCULAR = "circular"                        # circular sensor like 0-360
CONF_SILENCE = "silence"                          # none / last (last value) / zero or 0 / unknown

CONF_TAU = "tau"                                  # low-pass time constant (seconds)
CONF_ROUND = "round"                              # rounding precision for output

CONF_DEADBAND = "deadband"                        # fixed deadband threshold (optional)
CONF_DEADBAND_TAU_SIGMA = "deadband_tau_sigma"    # tau for sigma estimator (default max(100*tau, 10s))
CONF_DEADBAND_K_SIGMA = "deadband_k_sigma"        # adaptive deadband multiplier (default 2.0)

CONF_MIN_RATE_DT = "min_rate_dt"                  # max interval between outputs (seconds)
CONF_MAX_RATE_DT = "max_rate_dt"                  # min interval between outputs (rate limiter)

CONF_DEBUG = "debug"                              # enable verbose attributes and logging