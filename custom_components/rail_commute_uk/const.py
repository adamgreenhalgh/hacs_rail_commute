"""Constants for Rail Commute UK."""

from datetime import timedelta

DOMAIN = "rail_commute_uk"

BOARD_URL = (
    "https://api1.raildata.org.uk/1010-live-departure-board-dep1_2"
    "/LDBWS/api/20220120/GetDepBoardWithDetails/{crs}"
)
TFL_STATUS_URL = "https://api.tfl.gov.uk/Line/elizabeth/Status"

CONF_HOME = "home"
CONF_CHANGE = "change"
CONF_LONDON = "london"
CONF_SPLITS = "splits"
CONF_NAMES = "names"
CONF_ONWARD_NAME = "onward_name"

CONF_WALK = "walk_minutes"
CONF_MIN_CHANGE = "min_change_minutes"
CONF_ONWARD = "onward_minutes"
CONF_TICKET = "ticket"
CONF_OFF_PEAK = "off_peak_code"
CONF_RAILCARD = "network_railcard"

TICKET_ANY = "any"
OFF_PEAK_NONE = "none"

DEFAULT_WALK = 10
DEFAULT_MIN_CHANGE = 5
DEFAULT_ONWARD = 20

UPDATE_INTERVAL = timedelta(minutes=2)

# The API returns at most 10 trains with calling points per request.
PAGE_SIZE = 10
MAX_OFFSET = 119

# A delay of this many minutes counts as disruption.
DISRUPTION_DELAY = 5
