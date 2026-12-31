const translate = window.HealthEasyI18n.translate;
let discoveryRequestPending = false;
let selectedDeviceAddress = null;
const devicesByAddress = new Map();
const detailsDialog = document.querySelector("#device-details-dialog");
document.querySelector("#edit-device-name").title =
  translate("device.rename");
document.querySelector("#close-device-details").title =
  translate("common.close");

function setHomeStatus(message, kind = "error") {
  const status = document.querySelector("#home-status");
  status.hidden = !message;
  status.className = `database-state ${kind}`;
  status.textContent = message || "";
}

function formatTimestamp(value) {
  if (!value) {
    return "—";
  }
  const timestamp = new Date(value);
  if (Number.isNaN(timestamp.getTime())) {
    return value;
  }
  return timestamp.toLocaleString(window.HealthEasyMessages.language);
}

function updateDeviceDetails(device) {
  if (!device || !detailsDialog) {
    return;
  }
  document.querySelector("#device-details-title").textContent = device.name;
  document.querySelector("#device-detail-model").textContent = device.model;
  document.querySelector("#device-detail-address").textContent = device.address;
  document.querySelector("#device-detail-rssi").textContent =
    device.rssi === null ? "—" : `${device.rssi} dBm`;
  document.querySelector("#device-detail-added").textContent =
    formatTimestamp(device.added_at);
  document.querySelector("#device-detail-seen").textContent =
    formatTimestamp(device.last_seen);
  const renameInput = document.querySelector("#device-name-input");
  if (!document.querySelector("#rename-device-form").hidden) {
    return;
  }
  renameInput.value = device.name;
}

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
  const warningStates = new Set(["setup_required", "update_required"]);
  notice.classList.add(
    warningStates.has(integration.state) ? "warning" : "error",
  );
  const messages = {
    setup_required: "home.integrationSetupRequired",
    update_required: "home.integrationUpdateRequired",
  };
  notice.textContent = translate(
    messages[integration.state] || "home.integrationUnavailable",
  );
}

function updateDevices(devices) {
  const container = document.querySelector("#registered-devices");
  devicesByAddress.clear();
  for (const device of devices) {
    devicesByAddress.set(device.address, device);
  }
  if (selectedDeviceAddress && detailsDialog.open) {
    updateDeviceDetails(devicesByAddress.get(selectedDeviceAddress));
  }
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
    const name = document.createElement("a");
    name.className = "device-name-link";
    name.href = `devices/${device.address}/measure`;
    name.textContent = device.name;
    const info = document.createElement("button");
    info.type = "button";
    info.className = "icon-button device-info-button";
    info.dataset.address = device.address;
    info.setAttribute("aria-label", translate("device.showDetails", { name: device.name }));
    info.innerHTML = "<span aria-hidden=\"true\">i</span>";
    heading.append(name, info);
    card.append(heading);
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
    setHomeStatus("");
    updateIntegrationStatus(status.integration);
    updateDevices(status.devices);
    updateDiscovery(status.discovery);
  } catch (error) {
    setHomeStatus(translate(
      "home.statusLoadError",
      { message: window.HealthEasyI18n.errorMessage(error.message) },
    ));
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
      setHomeStatus(translate(
        "home.discoveryError",
        { message: window.HealthEasyI18n.errorMessage(error.message) },
      ));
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
        setHomeStatus(
          result.home_assistant_registered
            ? translate("home.deviceAdded")
            : translate("home.devicePending"),
          "success",
        );
      }
    } catch (error) {
      setHomeStatus(translate(
        "home.deviceActionError",
        { message: window.HealthEasyI18n.errorMessage(error.message) },
      ));
    } finally {
      discoveryRequestPending = false;
      await loadStatus();
    }
  });
}

document.querySelector("#registered-devices").addEventListener("click", (event) => {
  const info = event.target.closest(".device-info-button");
  if (!info) {
    return;
  }
  selectedDeviceAddress = info.dataset.address;
  updateDeviceDetails(devicesByAddress.get(selectedDeviceAddress));
  detailsDialog.showModal();
});

document.querySelector("#close-device-details").addEventListener("click", () => {
  detailsDialog.close();
});

detailsDialog.addEventListener("click", (event) => {
  if (event.target === detailsDialog) {
    detailsDialog.close();
  }
});

const renameForm = document.querySelector("#rename-device-form");
document.querySelector("#edit-device-name").addEventListener("click", () => {
  renameForm.hidden = false;
  document.querySelector("#device-name-input").focus();
});

document.querySelector("#cancel-device-rename").addEventListener("click", () => {
  renameForm.hidden = true;
  renameForm.reset();
  updateDeviceDetails(devicesByAddress.get(selectedDeviceAddress));
});

renameForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = renameForm.querySelector('button[type="submit"]');
  submit.disabled = true;
  try {
    const name = document.querySelector("#device-name-input").value.trim();
    const response = await fetch(
      `api/devices/${selectedDeviceAddress}/name`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      },
    );
    const result = await response.json();
    if (!response.ok) {
      throw new Error(
        window.HealthEasyI18n.errorMessage(
          result.error || `HTTP ${response.status}`,
        ),
      );
    }
    renameForm.hidden = true;
    await loadStatus();
  } catch (error) {
    setHomeStatus(translate("device.renameError", { message: error.message }));
  } finally {
    submit.disabled = false;
  }
});

async function initialize() {
  await loadStatus();
  try {
    const result = await postJson("api/home-assistant/sync");
    if (result.synced) {
      await loadStatus();
    }
  } catch (error) {
    setHomeStatus(
      translate("home.deviceSyncError", { message: error.message }),
    );
  }
}

initialize();
window.setInterval(loadStatus, 2000);
