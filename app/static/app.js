const translate = window.HealthEasyI18n.translate;
const stateLabels = Object.fromEntries(
  [
    "scanning",
    "connecting",
    "connected",
    "disconnected",
    "unsupported_gatt",
    "unavailable",
    "disabled",
    "stopped",
  ].map((state) => [state, translate(`device.state.${state}`)]),
);
let discoveryRequestPending = false;

function updateIntegrationStatus(integration) {
  const notice = document.querySelector("#integration-status");
  if (!notice || !integration || integration.state === "unchecked") {
    return;
  }
  notice.hidden = integration.state === "ready";
  notice.className = "integration-status";
  if (integration.state === "ready") {
    notice.textContent = "";
    return;
  }
  notice.classList.add(
    integration.state === "setup_required" ? "warning" : "error",
  );
  notice.textContent = translate(
    integration.state === "setup_required"
      ? "home.integrationSetupRequired"
      : "home.integrationUnavailable",
  );
}

function updateDevices(devices) {
  const container = document.querySelector("#registered-devices");
  container.replaceChildren();
  if (!devices.length) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = translate(
      container.dataset.isAdmin === "true"
        ? "home.emptyDevices"
        : "home.emptyDevicesNonAdmin",
    );
    container.append(empty);
    return;
  }

  for (const device of devices) {
    const card = document.createElement("article");
    card.className = "device-card";
    const heading = document.createElement("div");
    heading.className = "device-heading";
    const name = document.createElement("h2");
    name.textContent = device.name;
    const state = document.createElement("span");
    state.className = "device-state";
    state.textContent = stateLabels[device.status] || device.status;
    state.classList.toggle("connected", device.status === "connected");
    state.classList.toggle(
      "error",
      ["disconnected", "unsupported_gatt", "unavailable"].includes(device.status),
    );
    state.title = device.error || "";
    heading.append(name, state);

    const details = document.createElement("p");
    details.className = "device-address";
    details.textContent = `${device.model} · ${device.address}`;
    const sync = document.createElement("p");
    sync.className = "device-sync-state";
    sync.textContent = device.home_assistant_registered
      ? translate("device.syncRegistered")
      : translate("device.syncPending");
    const measure = document.createElement("a");
    measure.className = "action-button measure-link";
    measure.href = `devices/${device.address}/measure`;
    measure.textContent = translate("device.measure");
    card.append(heading, details, sync, measure);
    container.append(card);
  }
}

function updateDiscovery(discovery) {
  const toggle = document.querySelector("#discovery-toggle");
  const state = document.querySelector("#discovery-state");
  const list = document.querySelector("#discovery-candidates");
  if (!toggle || !state || !list) {
    return;
  }
  toggle.textContent = discovery.active
    ? translate("home.stopDiscovery")
    : translate("home.startDiscovery");
  toggle.disabled = discoveryRequestPending;
  state.textContent = discovery.active
    ? translate("home.discoveryCountdown", { seconds: discovery.remaining_seconds })
    : translate("home.discoveryStopped");
  list.replaceChildren();

  if (!discovery.candidates.length) {
    return;
  }
  for (const candidate of discovery.candidates) {
    const card = document.createElement("article");
    card.className = "candidate-card";
    const details = document.createElement("div");
    const name = document.createElement("strong");
    name.textContent = candidate.name;
    const info = document.createElement("p");
    info.textContent =
      `${candidate.model} · ${candidate.address}` +
      (candidate.rssi === null ? "" : ` · RSSI ${candidate.rssi} dBm`);
    details.append(name, info);

    const actions = document.createElement("div");
    actions.className = "candidate-actions";
    for (const [action, label, className] of [
      ["confirm", translate("discovery.add"), "action-button"],
      ["dismiss", translate("discovery.skip"), "secondary-button"],
    ]) {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.action = action;
      button.dataset.address = candidate.address;
      button.className = className;
      button.textContent = label;
      button.disabled = discoveryRequestPending;
      actions.append(button);
    }
    card.append(details, actions);
    list.append(card);
  }
}

async function loadStatus() {
  try {
    const statusResponse = await fetch("api/status");
    if (!statusResponse.ok) {
      throw new Error(`HTTP ${statusResponse.status}`);
    }
    const status = await statusResponse.json();
    document.querySelector("#database-state").textContent =
      translate("home.databaseConnected", { path: status.database_path });
    updateIntegrationStatus(status.integration);
    updateDevices(status.devices);
    updateDiscovery(status.discovery);
  } catch (error) {
    document.querySelector("#database-state").textContent = translate(
      "home.statusLoadError",
      { message: window.HealthEasyI18n.errorMessage(error.message) },
    );
  }
}

async function postJson(path, payload) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: payload ? JSON.stringify(payload) : undefined,
  });
  const result = await response.json();
  if (!response.ok) {
    throw new Error(
      window.HealthEasyI18n.errorMessage(result.error || `HTTP ${response.status}`),
    );
  }
  return result;
}

const discoveryToggle = document.querySelector("#discovery-toggle");
if (discoveryToggle) {
  discoveryToggle.addEventListener("click", async () => {
    discoveryRequestPending = true;
    try {
      const response = await fetch("api/status");
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      const status = await response.json();
      await postJson(status.discovery.active ? "api/discovery/stop" : "api/discovery/start");
    } catch (error) {
      document.querySelector("#database-state").textContent = translate(
        "home.discoveryError",
        { message: window.HealthEasyI18n.errorMessage(error.message) },
      );
    } finally {
      discoveryRequestPending = false;
      await loadStatus();
    }
  });
}

const discoveryCandidates = document.querySelector("#discovery-candidates");
if (discoveryCandidates) {
  discoveryCandidates.addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-action]");
    if (!button) {
      return;
    }
    const { action, address } = button.dataset;
    discoveryRequestPending = true;
    try {
      const result = await postJson(
        action === "confirm" ? "api/discovery/confirm" : "api/discovery/dismiss",
        { address },
      );
      if (action === "confirm") {
        document.querySelector("#database-state").textContent =
          result.home_assistant_registered
            ? translate("home.deviceAdded")
            : translate("home.devicePending");
      }
    } catch (error) {
      document.querySelector("#database-state").textContent = translate(
        "home.deviceActionError",
        { message: window.HealthEasyI18n.errorMessage(error.message) },
      );
    } finally {
      discoveryRequestPending = false;
      await loadStatus();
    }
  });
}

loadStatus();
window.setInterval(loadStatus, 2000);
