(() => {
  "use strict";

  const STORAGE_KEY = "vocablyConfig";
  const PENDING_KEY = "vocablyPendingSelection";
  const LANGUAGES = [
    ["en", "English", "English", "en-US"], ["es", "Español", "Spanish", "es-ES"],
    ["fr", "Français", "French", "fr-FR"], ["de", "Deutsch", "German", "de-DE"],
    ["it", "Italiano", "Italian", "it-IT"], ["pt", "Português", "Portuguese", "pt-BR"],
    ["ja", "日本語", "Japanese", "ja-JP"], ["ko", "한국어", "Korean", "ko-KR"],
    ["hi", "हिन्दी", "Hindi", "hi-IN"], ["kn", "ಕನ್ನಡ", "Kannada", "kn-IN"]
  ];
  const languageByCode = Object.fromEntries(LANGUAGES.map(([code, nativeName, name, speechCode]) => [code, { nativeName, name, speechCode }]));
  const $ = (id) => document.getElementById(id);
  const targetSelect = $("target-language");
  const nativeSelect = $("native-language");
  const levelSelect = $("level");
  const scenarioSelect = $("scenario");
  const input = $("message");
  const form = $("chat-form");
  const messages = $("messages");
  const statusBox = $("status");
  const sendButton = $("send-button");
  const pairWarning = $("pair-warning");
  const setupNotice = $("setup-notice");
  const characterCount = $("character-count");

  const state = {
    config: null,
    configReady: false,
    history: [],
    pairKey: null,
    busy: false,
    seenSelections: new Set(),
    queuedSelection: null
  };

  function fillLanguages(select, selected) {
    select.replaceChildren(...LANGUAGES.map(([code, nativeName, name]) => {
      const option = document.createElement("option");
      option.value = code;
      option.textContent = `${nativeName} · ${name}`;
      option.selected = code === selected;
      return option;
    }));
  }

  function emptyState() {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    const symbol = document.createElement("span");
    symbol.textContent = "✦";
    const title = document.createElement("h1");
    title.textContent = "Practice one message at a time";
    const detail = document.createElement("p");
    detail.textContent = "Type a message or use “Check with Vocably” on selected text.";
    empty.append(symbol, title, detail);
    return empty;
  }

  function removeEmptyState() {
    messages.querySelector(".empty-state")?.remove();
  }

  function syncPairState() {
    const nextPair = `${targetSelect.value}|${nativeSelect.value}`;
    if (state.pairKey !== null && state.pairKey !== nextPair) {
      state.history = [];
      messages.replaceChildren(emptyState());
      clearStatus();
      showStatus("Language pair changed. A fresh conversation has started.", { error: false });
    }
    state.pairKey = nextPair;
    return nextPair;
  }

  function updatePairWarning() {
    const invalid = targetSelect.value === nativeSelect.value;
    pairWarning.hidden = !invalid;
    targetSelect.setAttribute("aria-invalid", invalid ? "true" : "false");
    nativeSelect.setAttribute("aria-invalid", invalid ? "true" : "false");
    sendButton.disabled = state.busy || invalid;
    return !invalid;
  }

  function persistPreferences() {
    syncPairState();
    if (!state.config || !updatePairWarning()) return;
    state.config = {
      ...state.config,
      targetLanguage: targetSelect.value,
      nativeLanguage: nativeSelect.value,
      level: levelSelect.value,
      scenario: scenarioSelect.value
    };
    chrome.storage.local.set({ [STORAGE_KEY]: state.config }).catch(() => {});
  }

  function fillSettings(config) {
    const target = config?.targetLanguage || "es";
    let native = config?.nativeLanguage || "en";
    if (target === native) native = target === "en" ? "es" : "en";
    fillLanguages(targetSelect, target);
    fillLanguages(nativeSelect, native);
    levelSelect.value = config?.level || "A2";
    scenarioSelect.value = config?.scenario || "free_chat";
    updatePairWarning();
    syncPairState();
  }

  async function loadConfig() {
    const stored = await chrome.storage.local.get(STORAGE_KEY);
    state.config = stored[STORAGE_KEY] || null;
    fillSettings(state.config);
    setupNotice.hidden = Boolean(state.config?.backendUrl && state.config?.apiKey);
    state.configReady = true;
  }

  function showStatus(message, { error = true, retry = null, working = false } = {}) {
    statusBox.replaceChildren();
    statusBox.classList.toggle("is-working", working);
    statusBox.classList.toggle("is-error", error && !working);
    statusBox.hidden = false;
    const text = document.createElement("span");
    text.textContent = message;
    statusBox.appendChild(text);
    if (retry) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Retry";
      button.addEventListener("click", retry, { once: true });
      statusBox.appendChild(button);
    }
  }

  function clearStatus() {
    statusBox.hidden = true;
    statusBox.classList.remove("is-working", "is-error");
    statusBox.replaceChildren();
  }

  function appendUserMessage(text) {
    removeEmptyState();
    const bubble = document.createElement("article");
    bubble.className = "message message-user";
    const label = document.createElement("span");
    label.className = "message-label";
    label.textContent = "You";
    const body = document.createElement("p");
    body.textContent = text;
    bubble.append(label, body);
    messages.appendChild(bubble);
    messages.scrollTop = messages.scrollHeight;
    return bubble;
  }

  function makeCorrection(original, corrected, languageCode) {
    const box = document.createElement("div");
    box.className = "correction-box";
    box.dataset.language = languageCode;
    const labelOne = document.createElement("span");
    labelOne.className = "correction-label";
    labelOne.textContent = "You wrote";
    const oldText = document.createElement("del");
    oldText.className = "original";
    oldText.textContent = original;
    const labelTwo = document.createElement("span");
    labelTwo.className = "correction-label";
    labelTwo.textContent = "A natural correction";
    const newText = document.createElement("strong");
    newText.className = "corrected";
    newText.textContent = corrected;
    box.append(labelOne, oldText, labelTwo, newText);
    return box;
  }

  function appendTutorMessage(result) {
    removeEmptyState();
    const bubble = document.createElement("article");
    bubble.className = "message message-tutor";

    const top = document.createElement("div");
    const label = document.createElement("span");
    label.className = "message-label";
    label.textContent = "Vocably tutor";
    const actions = document.createElement("div");
    actions.className = "tutor-actions";
    const listen = document.createElement("button");
    listen.type = "button";
    listen.className = "small-action";
    listen.textContent = "Listen";
    listen.addEventListener("click", () => speak(result.reply, result.target_language));
    actions.appendChild(listen);
    top.append(label, actions);

    const reply = document.createElement("p");
    reply.className = "reply";
    reply.dataset.language = result.target_language;
    reply.textContent = result.reply;

    const translation = document.createElement("p");
    translation.className = "translation";
    translation.dataset.language = result.native_language;
    translation.textContent = result.reply_translation;
    translation.hidden = true;
    const translate = document.createElement("button");
    translate.type = "button";
    translate.className = "small-action";
    translate.textContent = "Show translation";
    translate.setAttribute("aria-expanded", "false");
    translate.addEventListener("click", () => {
      translation.hidden = !translation.hidden;
      translate.textContent = translation.hidden ? "Show translation" : "Hide translation";
      translate.setAttribute("aria-expanded", translation.hidden ? "false" : "true");
    });
    actions.appendChild(translate);

    const encouragement = document.createElement("p");
    encouragement.className = "encouragement";
    encouragement.dataset.language = result.native_language;
    encouragement.textContent = result.encouragement;
    bubble.append(top, reply, translation, encouragement);

    if (result.has_mistakes && Array.isArray(result.mistakes) && result.mistakes.length) {
      bubble.appendChild(makeCorrection(
        result.latest_message || "",
        result.corrected_message,
        result.target_language
      ));
      const list = document.createElement("ul");
      list.className = "mistake-list";
      for (const mistake of result.mistakes) {
        const item = document.createElement("li");
        const line = document.createElement("div");
        line.className = "mistake-line";
        line.dataset.language = result.target_language;
        const oldText = document.createElement("del");
        oldText.textContent = mistake.original;
        const arrow = document.createElement("span");
        arrow.textContent = "→";
        const newText = document.createElement("strong");
        newText.textContent = mistake.corrected;
        line.append(oldText, arrow, newText);
        const details = document.createElement("details");
        const summary = document.createElement("summary");
        summary.textContent = `Why? · ${String(mistake.category || "other").replaceAll("_", " ")}`;
        const explanation = document.createElement("p");
        explanation.dataset.language = result.native_language;
        explanation.textContent = mistake.explanation;
        details.append(summary, explanation);
        item.append(line, details);
        list.appendChild(item);
      }
      bubble.appendChild(list);
    } else {
      const noMistakes = document.createElement("p");
      noMistakes.className = "encouragement";
      noMistakes.textContent = "No corrections needed this time—nice work!";
      bubble.appendChild(noMistakes);
    }

    if (Array.isArray(result.new_words) && result.new_words.length) {
      const words = document.createElement("div");
      words.className = "new-words";
      words.append("Useful words: ");
      result.new_words.forEach((word, index) => {
        if (index) words.append(" · ");
        const targetWord = document.createElement("strong");
        targetWord.dataset.language = result.target_language;
        targetWord.textContent = word.word;
        words.append(targetWord, ` — ${word.translation}`);
      });
      bubble.appendChild(words);
    }

    messages.appendChild(bubble);
    messages.scrollTop = messages.scrollHeight;
  }

  function speak(text, languageCode) {
    if (!("speechSynthesis" in window) || !("SpeechSynthesisUtterance" in window)) {
      showStatus("Speech playback is not available in this browser.");
      return;
    }
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = languageByCode[languageCode]?.speechCode || "en-US";
    utterance.rate = 0.9;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
  }

  function friendlyError(response, payload) {
    const message = payload?.error?.message || "The tutor could not complete that request.";
    if (response.status === 401) return "This API key was not accepted. Check it in extension settings.";
    if (response.status === 403) return "This key needs the chat:write scope. Create a dedicated chat key in Vocably settings.";
    if (response.status === 429) return "You're practicing at a quick pace. Pause briefly, then try again.";
    if (response.status === 502) return "Your tutor is having a temporary connection issue. Please try again shortly.";
    return message;
  }

  async function sendMessage(messageOverride = null) {
    if (state.busy) return false;
    const message = String(messageOverride ?? input.value).trim();
    if (!message || message.length > 500) {
      showStatus("Write a message of 1 to 500 characters in your target language.");
      return false;
    }
    if (!updatePairWarning()) {
      showStatus("Choose different target and native languages.");
      return false;
    }
    if (!state.config?.backendUrl || !state.config?.apiKey) {
      setupNotice.hidden = false;
      showStatus("Add the backend URL and a chat:write-only key in extension settings.");
      return false;
    }

    const requestPairKey = syncPairState();
    const requestPair = { target_language: targetSelect.value, native_language: nativeSelect.value };
    const userBubble = appendUserMessage(message);
    state.busy = true;
    targetSelect.disabled = true;
    nativeSelect.disabled = true;
    sendButton.disabled = true;
    sendButton.textContent = "Thinking…";
    showStatus("Your tutor is thinking…", { error: false, working: true });
    try {
      const endpoint = `${state.config.backendUrl.replace(/\/$/, "")}/api/v1/chat`;
      const response = await fetch(endpoint, {
        method: "POST",
        credentials: "omit",
        headers: {
          "Content-Type": "application/json",
          "X-API-Key": state.config.apiKey
        },
        body: JSON.stringify({
          target_language: requestPair.target_language,
          native_language: requestPair.native_language,
          level: levelSelect.value,
          scenario: scenarioSelect.value,
          message,
          history: state.history.slice(-10)
        })
      });
      let payload = {};
      try { payload = await response.json(); } catch (_) {}
      if (!response.ok) throw new Error(friendlyError(response, payload));
      if (state.pairKey !== requestPairKey || `${targetSelect.value}|${nativeSelect.value}` !== requestPairKey) {
        userBubble.remove();
        if (!messages.children.length) messages.appendChild(emptyState());
        input.value = message;
        characterCount.textContent = `${message.length} / 500`;
        showStatus("Your language pair changed while the tutor was replying. Send the message again to continue in the new pair.", {
          retry: () => sendMessage(message)
        });
        return false;
      }
      payload.latest_message = message;
      appendTutorMessage(payload);
      state.history = [
        ...state.history,
        { role: "user", content: message },
        { role: "assistant", content: payload.reply }
      ].slice(-10);
      input.value = "";
      characterCount.textContent = "0 / 500";
      clearStatus();
      return true;
    } catch (error) {
      userBubble.remove();
      if (!messages.children.length) messages.appendChild(emptyState());
      showStatus(error.message || "The tutor could not be reached. Check the connection and try again.", {
        retry: () => sendMessage(message)
      });
      return false;
    } finally {
      state.busy = false;
      targetSelect.disabled = false;
      nativeSelect.disabled = false;
      sendButton.disabled = targetSelect.value === nativeSelect.value;
      sendButton.innerHTML = 'Send <span aria-hidden="true">→</span>';
    }
  }

  async function handleSelection(selection) {
    if (!selection || !selection.id) return;
    if (!state.configReady) {
      state.queuedSelection = selection;
      return;
    }
    if (state.seenSelections.has(selection.id)) return;
    state.seenSelections.add(selection.id);
    const selectedText = String(selection.text || "").trim().slice(0, 500);
    if (!selectedText) return;
    input.value = selectedText;
    characterCount.textContent = `${selectedText.length} / 500`;
    await sendMessage(selectedText);
    const stored = await chrome.storage.local.get(PENDING_KEY);
    if (stored[PENDING_KEY]?.id === selection.id) await chrome.storage.local.remove(PENDING_KEY);
  }

  fillLanguages(targetSelect, "es");
  fillLanguages(nativeSelect, "en");
  targetSelect.addEventListener("change", persistPreferences);
  nativeSelect.addEventListener("change", persistPreferences);
  levelSelect.addEventListener("change", persistPreferences);
  scenarioSelect.addEventListener("change", persistPreferences);
  input.addEventListener("input", () => { characterCount.textContent = `${input.value.length} / 500`; });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    clearStatus();
    sendMessage();
  });
  $("open-options").addEventListener("click", () => chrome.runtime.openOptionsPage());
  $("setup-button").addEventListener("click", () => chrome.runtime.openOptionsPage());

  chrome.runtime.onMessage.addListener((message) => {
    if (message?.type === "VOCABLY_SELECTED_TEXT") handleSelection(message.selection);
  });
  chrome.storage.onChanged.addListener((changes, areaName) => {
    if (areaName !== "local") return;
    if (changes[STORAGE_KEY]) {
      state.config = changes[STORAGE_KEY].newValue || null;
      fillSettings(state.config);
      setupNotice.hidden = Boolean(state.config?.backendUrl && state.config?.apiKey);
    }
    if (changes[PENDING_KEY]?.newValue) handleSelection(changes[PENDING_KEY].newValue);
  });

  loadConfig().then(async () => {
    const stored = await chrome.storage.local.get(PENDING_KEY);
    const pending = state.queuedSelection || stored[PENDING_KEY];
    if (pending) await handleSelection(pending);
  }).catch(() => {
    setupNotice.hidden = false;
    showStatus("Extension settings could not be read. Open settings and try again.");
  });
})();
