# Health Easy

Health Easy is a fully local, multi-user health-device manager for Home Assistant. Add multiple devices and use their dedicated measurement pages without flooding Home Assistant with measurement sensors.

## Supported devices

| Device | Model |
| --- | --- |
| iComon body composition scale | FG2415LB |
| Welland measuring tape | ER307UWB |

These are the two models currently supported, based on reverse-engineering the vendor APK and BLE packet captures. Contributions for additional devices are welcome.

## Install

The integration and App are installed separately:

1. Install Health Easy from the [HACS Marketplace](https://my.home-assistant.io/redirect/hacs_repository/?owner=MarkHo-0&repository=ha-health-easy&category=integration), then restart Home Assistant.
2. [Add the Health Easy App repository](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FMarkHo-0%2Fha-health-easy), then install and start **Health Easy** from **Settings > Apps**.
3. Confirm the one-time Health Easy integration setup when prompted.
4. Open **Settings > Apps > Health Easy > Open Web UI**. Enable **Show in sidebar** on that page if you want a persistent entry.

Home Assistant creates a one-time persistent notification with these steps after the integration is set up. The sidebar choice remains a per-user setting and cannot be enabled by the App.

## Use

- An administrator can start a three-minute device scan, then add a discovered device.
- All users can use registered devices and view their measurement pages.
- Scale user IDs can be linked to Home Assistant Persons. Scale and tape measurements are managed in Health Easy, not as individual Home Assistant entities.
- Home Assistant creates one `Online` connectivity binary sensor for each registered device.

## Local data and languages

Health Easy processes BLE data locally and stores its database in the App's persistent storage. The interface follows Home Assistant's language and supports English and Traditional Chinese.

For development, tests, architecture, and data details, see the [developer guide](DEVELOPMENT.md).
