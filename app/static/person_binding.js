(() => {
  const binding = document.querySelector("#person-binding");
  const profile = document.querySelector("#person-profile");
  const select = document.querySelector("#person-select");
  const save = document.querySelector("#person-save");
  const status = document.querySelector("#person-status");
  const translate = window.HealthEasyI18n.translate;

  async function requestJson(url, options) {
    const response = await fetch(url, options);
    const result = await response.json();
    if (!response.ok) {
      throw new Error(
        window.HealthEasyI18n.errorMessage(result.error || `HTTP ${response.status}`),
      );
    }
    return result;
  }

  function addAvatar(container, picture) {
    if (!picture) {
      return;
    }
    const avatar = document.createElement("img");
    avatar.className = "person-avatar";
    avatar.alt = "";
    avatar.src = picture;
    container.prepend(avatar);
  }

  async function loadAvatar() {
    try {
      const result = await requestJson(profile.dataset.peopleUrl);
      const person = result.people.find(
        (item) => item.entity_id === profile.dataset.personId,
      );
      if (person) {
        addAvatar(profile, person.picture);
      }
    } catch (error) {
      console.warn("Could not load Home Assistant person avatar:", error);
    }
  }

  if (profile) {
    loadAvatar();
  }
  if (!binding) {
    return;
  }

  async function loadPeople() {
    try {
      const result = await requestJson(binding.dataset.peopleUrl);
      select.replaceChildren(new Option(translate("person.chooseOption"), ""));
      for (const person of result.people) {
        select.add(new Option(`${person.name} (${person.entity_id})`, person.entity_id));
      }
      save.disabled = result.people.length === 0;
      if (result.people.length === 0) {
        status.textContent = translate("person.noPeople");
      }
    } catch (error) {
      select.replaceChildren(new Option(translate("person.loadingError"), ""));
      status.textContent = translate("person.loadError", {
        message: window.HealthEasyI18n.errorMessage(error.message),
      });
    }
  }

  select.addEventListener("change", () => {
    save.disabled = !select.value;
  });

  save.addEventListener("click", async () => {
    save.disabled = true;
    status.textContent = translate("person.saving");
    try {
      const result = await requestJson(binding.dataset.bindingUrl, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ person_entity_id: select.value }),
      });
      binding.replaceChildren();
      binding.classList.add("person-profile");
      addAvatar(binding, result.binding.picture);
      const details = document.createElement("div");
      details.className = "person-profile-details";
      const text = document.createElement("p");
      text.textContent = translate("person.saved", {
        externalId: result.binding.external_id,
        name: result.binding.name,
        entityId: result.binding.entity_id,
      });
      details.append(text);
      binding.append(details);
    } catch (error) {
      status.textContent = translate("person.saveError", {
        message: window.HealthEasyI18n.errorMessage(error.message),
      });
      save.disabled = !select.value;
    }
  });

  loadPeople();
})();
