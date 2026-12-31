(() => {
  const page = document.querySelector("#measurement-page");
  const live = document.querySelector("#ruler-live");
  const count = document.querySelector("#ruler-count");
  const list = document.querySelector("#ruler-measurements");
  const confirm = document.querySelector("#ruler-confirm");
  const translate = window.HealthEasyI18n.translate;
  const lengthUnit = page.dataset.lengthUnit;

  function formatLength(measurement) {
    if (lengthUnit === "in") {
      return `${measurement.length_inch.toFixed(2)} in`;
    }
    if (lengthUnit === "ft") {
      return `${measurement.length_ft} ft ${measurement.length_ft_in.toFixed(2)} in`;
    }
    return `${measurement.length_cm.toFixed(1)} cm`;
  }

  window.HealthEasyMeasurementView = ({ pending, live: liveReading }) => {
    if (liveReading) {
      live.textContent = translate(
        liveReading.button_pressed ? "ruler.liveLocked" : "ruler.liveMeasuring",
        { value: formatLength(liveReading) },
      );
    } else {
      live.textContent = translate("ruler.liveWaiting");
    }
    count.textContent = pending.length
      ? translate(
          pending.length === 1 ? "ruler.countOne" : "ruler.countMany",
          { count: pending.length },
        )
      : translate("ruler.waiting");
    confirm.disabled = pending.length === 0;
    list.replaceChildren();
    for (const measurement of pending) {
      const item = document.createElement("li");
      item.textContent =
        `${formatLength(measurement)} · ${measurement.measured_at}`;
      list.append(item);
    }
  };

  confirm.addEventListener("click", async () => {
    confirm.disabled = true;
    try {
      const result = await window.HealthEasyPage.post(page.dataset.confirmUrl);
      window.location.assign(result.result_url);
    } catch (error) {
      window.HealthEasyPage.setStatus(
        translate("ruler.confirmError", {
          message: window.HealthEasyI18n.errorMessage(error.message),
        }),
      );
      confirm.disabled = false;
    }
  });
})();
