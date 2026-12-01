(() => {
  "use strict";

  const STORAGE_KEY = "vocablyConfig";
  const LANGUAGES = [
    ["en", "English", "English"], ["es", "Español", "Spanish"],
    ["fr", "Français", "French"], ["de", "Deutsch", "German"],
    ["it", "Italiano", "Italian"], ["pt", "Português", "Portuguese"],
    ["ja", "日本語", "Japanese"], ["ko", "한국어", "Korean"],
    ["hi", "हिन्दी", "Hindi"], ["kn", "ಕನ್ನಡ", "Kannada"]
  ];
  const $ = (id) => document.getElementById(id);
  const form = $("options-form");
  const status = $("options-status");
  let existingConfig = null;

  function fillLanguages(select, selected) {
    select.replaceChildren(...LANGUAGES.map(([code, nativeName, name]) => {
      const option = document.createElement("option");
      option.value = code;
      option.textContent = `${nativeName} · ${name}`;
      option.selected = code === selected;
      return option;
    }));
  }

  function backendBaseUrl(raw) {
    let parsed;
    try { parsed = new URL(raw.trim()); } catch (_) { throw new Error("Enter a valid backend URL, including http:// or https://."); }
    if (!["http:", "https:"].includes(parsed.protocol) || parsed.username || parsed.password || parsed.search || parsed.hash) {
      throw new Error("Use a plain HTTP or HTTPS backend URL without credentials, query strings or fragments.");
    }
    const loopback = ["localhost", "127.0.0.1"].includes(parsed.hostname.toLowerCase());
    if (parsed.protocol === "http:" && !loopback) {
      throw new Error("Use HTTPS for remote backends. Unencrypted HTTP is allowed only for localhost development.");
    }
    if (loopback && parsed.port && parsed.port !== "8000") {
      throw new Error("For local development, use Vocably's default http://localhost:8000 backend address.");
    }
    if (parsed.pathname !== "/" && parsed.pathname !== "") {
      throw new Error("Enter the backend base URL only, without a path such as /api/v1.");
    }
    return parsed.origin.replace(/\/$/, "");
  }

  function backendHostPermission(rawUrl) {
    const parsed = new URL(rawUrl);
    return `${parsed.protocol}//${parsed.hostname}/*`;
  }

  function showStatus(message, isError = false) {
    status.textContent = message;
    status.classList.toggle("is-error", isError);
  }

  async function load() {
    fillLanguages($("target-language"), "es");
    fillLanguages($("native-language"), "en");
    try {
      const stored = await chrome.storage.local.get(STORAGE_KEY);
      existingConfig = stored[STORAGE_KEY] || null;
      if (existingConfig) {
        $("backend-url").value = existingConfig.backendUrl || "http://localhost:8000";
        fillLanguages($("target-language"), existingConfig.targetLanguage || "es");
        fillLanguages($("native-language"), existingConfig.nativeLanguage || "en");
        $("level").value = existingConfig.level || "A2";
        $("scenario").value = existingConfig.scenario || "free_chat";
        showStatus("Settings loaded. Leave the API key field blank to keep the saved key.");
      }
    } catch (_) {
      showStatus("Could not load extension settings. Try reloading this page.", true);
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    showStatus("");
    const submit = $("save-settings");
    const previousText = submit.textContent;
    submit.disabled = true;
    submit.textContent = "Requesting backend access…";
    try {
      const backendUrl = backendBaseUrl($("backend-url").value);
      const targetLanguage = $("target-language").value;
      const nativeLanguage = $("native-language").value;
      const level = $("level").value;
      const scenario = $("scenario").value;
      const enteredKey = $("api-key").value.trim();
      const apiKey = enteredKey || existingConfig?.apiKey || "";

      if (targetLanguage === nativeLanguage) throw new Error("Choose different target and native languages.");
      if (!apiKey.startsWith("vb_live_") || apiKey.length < 30) {
        throw new Error("Paste a valid Vocably API key with the chat:write scope. Gemini keys are not accepted.");
      }

      const originPattern = backendHostPermission(backendUrl);
      const granted = await chrome.permissions.request({ origins: [originPattern] });
      if (!granted) throw new Error(`Backend access was not granted for ${new URL(backendUrl).host}.`);

      const nextConfig = {
        backendUrl,
        targetLanguage,
        nativeLanguage,
        level,
        scenario,
        apiKey
      };
      await chrome.storage.local.set({ [STORAGE_KEY]: nextConfig });
      const oldUrl = existingConfig?.backendUrl;
      if (oldUrl && oldUrl !== backendUrl) {
        const oldPattern = backendHostPermission(oldUrl);
        if (oldPattern !== originPattern) await chrome.permissions.remove({ origins: [oldPattern] }).catch(() => false);
      }
      existingConfig = nextConfig;
      $("api-key").value = "";
      showStatus("Saved. The side panel is ready to chat with your tutor.");
    } catch (error) {
      showStatus(error.message || "Settings could not be saved.", true);
    } finally {
      submit.disabled = false;
      submit.textContent = previousText;
    }
  });

  $("clear-settings").addEventListener("click", async () => {
    const oldUrl = existingConfig?.backendUrl;
    await chrome.storage.local.remove([STORAGE_KEY, "vocablyPendingSelection"]);
    if (oldUrl) {
      try { await chrome.permissions.remove({ origins: [backendHostPermission(oldUrl)] }); } catch (_) {}
    }
    existingConfig = null;
    $("api-key").value = "";
    $("backend-url").value = "http://localhost:8000";
    $("level").value = "A2";
    $("scenario").value = "free_chat";
    fillLanguages($("target-language"), "es");
    fillLanguages($("native-language"), "en");
    showStatus("Saved settings and backend permission cleared.");
  });

  $("close-options").addEventListener("click", () => window.close());
  load();
})();
