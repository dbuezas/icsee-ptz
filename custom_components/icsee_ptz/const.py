"""Constants for the ICSee integration."""

from datetime import timedelta

DOMAIN = "icsee_ptz"

CONF_CHANNEL = "channel"
CONF_STEP = "step"
CONF_PRESET = "preset"
CONF_ADD_PTZ_BUTTONS_ALL_CHANNELS = "add_ptz_buttons_all_channels"
CONF_CHANNEL_COUNT = "channel_count"
# The password was entered as its Sofia hash: send it as it is
CONF_PASSWORD_IS_HASH = "password_is_hash"
# Motion debounce: a raw alarm must last min_ms to count, and the sensor stays
# on for stick_ms after the last raw stop. Some cameras send many ~100 ms blips.
CONF_MOTION_MIN_MS = "motion_min_ms"
CONF_MOTION_STICK_MS = "motion_stick_ms"
DEFAULT_MOTION_MIN_MS = 150
DEFAULT_MOTION_STICK_MS = 0

# Wake the (battery) camera from Home Assistant; needs a redirect in the router
CONF_LOCAL_WAKEUP = "local_wakeup"

DEFAULT_PORT = 34567
DEFAULT_USERNAME = "admin"

SCAN_INTERVAL = timedelta(minutes=5)
DISCOVERY_INTERVAL = timedelta(minutes=5)

# DVRIP return codes
RET_NEEDS_REBOOT = 603
