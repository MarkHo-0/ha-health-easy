const translateDeviceStatus = window.HealthEasyI18n.translate;
const page = document.querySelector("#measurement-page");
const connectionState = document.querySelector("#device-connection-state");
const deviceStateLabels = [
  "scanning",
  "connecting",
  "connected",
  "disconnected",
  "unsupported_gatt",
  "unavailable",
  "disabled",
  "stopped",
];

let statusRequestPending = false;

async function updateDeviceConnectionState() {
  if (statusRequestPending) {
    return;
  }
  statusRequestPending = true;
  try {
    const response = await fetch(page.dataset.statusUrl, { cache: "no-store" });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    const status = await response.json();
    const device = status.devices.find(
      (item) => item.address === page.dataset.address,
    );
    const state = device ? device.status : "unavailable";
    const label = deviceStateLabels.includes(state)
      ? translateDeviceStatus(`device.state.${state}`)
      : state;
    connectionState.textContent = translateDeviceStatus(
      "device.connectionStatus",
      { state: label },
    );
    connectionState.title = device?.error || "";
    connectionState.classList.toggle("connected", state === "connected");
    connectionState.classList.toggle(
      "error",
      ["disconnected", "unsupported_gatt", "unavailable"].includes(state),
    );
  } catch (error) {
    connectionState.textContent = translateDeviceStatus(
      "device.connectionError",
      { message: window.HealthEasyI18n.errorMessage(error.message) },
    );
    connectionState.classList.remove("connected");
    connectionState.classList.add("error");
  } finally {
    statusRequestPending = false;
  }
}

updateDeviceConnectionState();
window.setInterval(updateDeviceConnectionState, 2000);
