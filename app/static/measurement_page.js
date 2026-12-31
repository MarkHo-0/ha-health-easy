(() => {
  const page = document.querySelector("#measurement-page");
  const status = document.querySelector("#page-status");

  async function requestJson(url, options) {
    const response = await fetch(url, options);
    const result = await response.json();
    if (!response.ok) {
      throw new Error(result.error || `HTTP ${response.status}`);
    }
    return result;
  }

  async function refresh() {
    try {
      const result = await requestJson(page.dataset.measurementUrl);
      if (typeof window.HealthEasyMeasurementView === "function") {
        window.HealthEasyMeasurementView(result);
      }
      status.textContent = "";
    } catch (error) {
      status.textContent = window.HealthEasyI18n.translate(
        "measurement.readError",
        { message: window.HealthEasyI18n.errorMessage(error.message) },
      );
    }
  }

  window.HealthEasyPage = {
    post(url, payload) {
      return requestJson(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: payload ? JSON.stringify(payload) : undefined,
      });
    },
    refresh,
    setStatus(message) {
      status.textContent = message;
    },
  };

  refresh();
  window.setInterval(refresh, 750);
})();
