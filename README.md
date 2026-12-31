# Health Easy

![Health Easy icon](app/icon.png)

Health Easy is a local health-device manager for Home Assistant. It combines a lightweight Home Assistant integration with a full-featured Web App: the integration tracks whether registered devices are online, while the App handles Bluetooth discovery, device connections, measurement workflows, local history, and Person binding.

The App is designed for shared households. Administrators register supported devices, and every Home Assistant user can use them through dedicated scale and tape-measure pages. Measurements stay organized in Health Easy instead of creating a separate sensor for every value in Home Assistant.

## Why use the Health Easy App

- Discover and connect supported Bluetooth LE devices from one place.
- View live measurement progress and device-specific result pages.
- Save scale and tape-measure history without sending measurement data to an external service.
- Link scale user IDs to Home Assistant Persons for multi-user attribution.
- Keep Home Assistant's entity list focused by exposing an `Online` binary sensor per registered device and a `Confirm Button` sensor for tape measures.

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
4. Use the App's native **Configuration** page to choose the displayed length unit (`cm`, `in`, or `ft`) and weight unit (`kg`, Hong Kong catty, or mainland Chinese jin).
5. Open **Settings > Apps > Health Easy > Open Web UI**. Enable **Show in sidebar** on that page if you want a persistent entry.

Home Assistant creates a one-time persistent notification with these steps after the integration is set up. The sidebar choice remains a per-user setting and cannot be enabled by the App.

## Updating

Update both components in this order:

1. Update the Health Easy Integration in Marketplace.
2. Restart Home Assistant.
3. Update the Health Easy App under **Settings > Apps > Health Easy**.
4. Open the Health Easy Web UI once.

Keep the Integration and App on the same version. The App warns if the Integration must be updated first.

## Use

- An administrator can start a three-minute device scan, then add a discovered device.
- All users can use registered devices and view their measurement pages.
- Scale user IDs can be linked to Home Assistant Persons. Scale and tape measurements are managed in Health Easy, not as individual Home Assistant entities.
- Home Assistant creates an `Online` connectivity binary sensor for each registered device and a `Confirm Button` sensor for tape measures. The button exposes `pressed` and `long_pressed` states and emits `health_easy_confirm_button` automation events.

For development, tests, architecture, and data details, see the [developer guide](DEVELOPMENT.md).
