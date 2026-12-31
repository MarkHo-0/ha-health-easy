(() => {
  const currentLanguage =
    document.documentElement.lang === "zh-Hant" ? "zh-Hant" : "en";
  const translation = window.HealthEasyMessages;
  if (!translation || translation.language !== currentLanguage) {
    throw new Error(`Translation file for ${currentLanguage} was not loaded.`);
  }
  const messages = translation.messages;
  const errorKeys = {
    candidate_not_found: "error.candidate_not_found",
    device_already_registered: "error.device_already_registered",
    guest_user_cannot_be_bound: "error.guest_user_cannot_be_bound",
    home_assistant_people_unavailable: "error.home_assistant_people_unavailable",
    invalid_device_name: "error.invalid_device_name",
    invalid_person_reference: "error.invalid_person_reference",
    invalid_mac_address: "error.invalid_mac_address",
    invalid_person_entity_id: "error.invalid_person_entity_id",
    no_pending_measurements: "error.no_pending_measurements",
    person_entity_not_found: "error.person_entity_not_found",
    scale_measurement_save_failed: "error.scale_measurement_save_failed",
    scale_measurement_not_complete: "error.scale_measurement_not_complete",
  };

  function translate(key, values = {}) {
    const message = messages[key] || key;
    return message.replace(/\{(\w+)\}/g, (match, name) =>
      Object.prototype.hasOwnProperty.call(values, name) ? values[name] : match
    );
  }

  function errorMessage(message) {
    if (errorKeys[message]) {
      return translate(errorKeys[message]);
    }
    const httpStatus = /^HTTP (\d+)$/.exec(message);
    if (httpStatus) {
      return translate("common.httpError", { status: httpStatus[1] });
    }
    if (message === "Failed to fetch") {
      return translate("common.networkError");
    }
    return message;
  }

  for (const element of document.querySelectorAll("[data-i18n]")) {
    const values = element.dataset.count === undefined
      ? {}
      : { count: element.dataset.count };
    const key = element.dataset.i18n === "ruler.result.count"
      ? Number(element.dataset.count) === 1
        ? "ruler.result.countOne"
        : "ruler.result.countMany"
      : element.dataset.i18n;
    element.textContent = translate(key, values);
  }
  for (const element of document.querySelectorAll("[data-i18n-aria-label]")) {
    element.setAttribute("aria-label", translate(element.dataset.i18nAriaLabel));
  }

  window.HealthEasyI18n = {
    errorMessage,
    language: currentLanguage,
    translate,
  };
})();
