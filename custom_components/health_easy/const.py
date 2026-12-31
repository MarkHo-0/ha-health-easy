from homeassistant.const import Platform


DOMAIN = "health_easy"
CONF_WEBHOOK_ID = "webhook_id"
PLATFORMS = [Platform.BINARY_SENSOR]
SIGNAL_DEVICE_ADDED = f"{DOMAIN}_device_added"
SIGNAL_DEVICE_ONLINE = f"{DOMAIN}_device_online"
