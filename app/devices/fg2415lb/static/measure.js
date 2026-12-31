(() => {
  const weight = document.querySelector("#scale-live-weight");
  const phase = document.querySelector("#scale-phase");
  const user = document.querySelector("#scale-user");
  const electrodes = document.querySelector("#scale-electrodes");
  const confirm = document.querySelector("#scale-confirm");
  const page = document.querySelector("#measurement-page");
  const translate = window.HealthEasyI18n.translate;
  const weightUnit = page.dataset.weightUnit;
  const kilogramsPerUnit = {
    kg: 1,
    香港斤: 0.60478982,
    中國斤: 0.5,
  };

  window.HealthEasyMeasurementView = ({ measurement }) => {
    if (!measurement) {
      weight.textContent = translate("scale.waitingWeight");
      phase.textContent = translate("scale.waitingInstruction");
      user.textContent = "";
      electrodes.textContent = "";
      confirm.disabled = true;
      return;
    }

    weight.textContent = measurement.live_weight_kg === null
      ? translate("scale.waitingWeight")
      : `${(
          measurement.live_weight_kg / kilogramsPerUnit[weightUnit]
        ).toFixed(2)} ${weightUnit}`;
    let phaseKey = `scale.phase.${measurement.stage}`;
    if (measurement.stage === "complete") {
      phaseKey = measurement.weight_only
        ? "scale.phase.weightOnlyComplete"
        : measurement.result_id
          ? "scale.phase.complete"
          : measurement.body_composition && measurement.body_composition.persistence_error
            ? "scale.phase.saveFailed"
            : "scale.phase.saving";
    }
    phase.textContent = translate(phaseKey) === phaseKey
      ? translate("scale.phase.inProgress")
      : translate(phaseKey);
    user.textContent = measurement.body_composition
      ? translate("scale.detectedUser", { userId: measurement.body_composition.user_id })
      : "";
    electrodes.textContent = measurement.body_composition
      ? translate("scale.electrodes", {
          values: measurement.body_composition.electrodes_ohm
            .map((value) => value.toFixed(1))
            .join(" / "),
        })
      : "";
    const bodyCompositionSaving =
      measurement.stage === "complete" &&
      measurement.body_composition &&
      !measurement.body_composition.persistence_error &&
      !measurement.result_id;
    const canSaveWeightOnly =
      measurement.stable_kg !== null && !bodyCompositionSaving;
    confirm.disabled = !canSaveWeightOnly && !measurement.result_id;
    confirm.textContent = measurement.result_id
      ? translate("scale.confirmResult")
      : translate("scale.confirmWeightOnly");
  };

  confirm.addEventListener("click", async () => {
    confirm.disabled = true;
    try {
      const result = await window.HealthEasyPage.post(page.dataset.confirmUrl);
      window.location.assign(result.result_url);
    } catch (error) {
      await window.HealthEasyPage.refresh();
      window.HealthEasyPage.setStatus(
        translate("scale.confirmError", {
          message: window.HealthEasyI18n.errorMessage(error.message),
        }),
      );
    }
  });
})();
