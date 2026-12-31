from homeassistant.const import Platform


DOMAIN = "health_easy"
CONF_WEBHOOK_ID = "webhook_id"
OPTION_SIDEBAR_NOTICE_SHOWN = "sidebar_notice_shown"
PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]
SIGNAL_DEVICE_ADDED = f"{DOMAIN}_device_added"
SIGNAL_DEVICE_ONLINE = f"{DOMAIN}_device_online"
SIGNAL_CONFIRM_BUTTON = f"{DOMAIN}_confirm_button"
EVENT_CONFIRM_BUTTON = f"{DOMAIN}_confirm_button"
EVENT_DEVICE_NAME_UPDATED = f"{DOMAIN}_device_name_updated"
EVENT_REFERENCE_UPDATED = f"{DOMAIN}_reference_updated"
