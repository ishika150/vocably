(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const languages = window.VOCABLY_LANGUAGES || [];
  const languageByCode = Object.fromEntries(languages.map((item) => [item.code, item]));
  const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[char]);

  function notify(message, kind = "success") {
    const root = $("#toast-root");
    if (!root) return;
    const toast = document.createElement("div");
    toast.className = `toast ${kind === "error" ? "is-error" : "is-success"}`;
    toast.setAttribute("role", kind === "error" ? "alert" : "status");
    toast.textContent = message;
    root.appendChild(toast);
    window.setTimeout(() => toast.remove(), 4200);
  }

  async function requestJson(path, options = {}) {
    const headers = new Headers(options.headers || {});
    if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
    const response = await fetch(path, { ...options, headers, credentials: "same-origin" });
    let data = {};
    try { data = await response.json(); } catch (_) {}
    if (!response.ok) {
      const error = new Error(data?.error?.message || "That did not work. Please try again.");
      error.status = response.status;
      throw error;
    }
    return data;
  }

  function speak(text, code) {
    if (!("speechSynthesis" in window) || !("SpeechSynthesisUtterance" in window)) {
      notify("Listen is not available in this browser. Try a recent version of Chrome, Edge or Safari.", "error");
      return;
    }
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = languageByCode[code]?.speech_code || "en-US";
    utterance.rate = 0.9;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
  }

  function setupChat() {
    const targetSelect = $("#target-language");
    const nativeSelect = $("#native-language");
    const form = $("#chat-form");
    const messages = $("#chat-messages");
    if (!targetSelect || !nativeSelect || !form || !messages) return;

    const input = $("#chat-input");
    const levelSelect = $("#chat-level");
    const scenarioSelect = $("#chat-scenario");
    const typing = $("#chat-typing-indicator");
    const errorBox = $("#chat-error");
    const sendButton = $("#chat-send-button");
    const countLabel = $("#chat-session-mistake-count");
    const saveButton = $("#chat-save-mistakes");
    const characterCount = $("#chat-character-count");
    const notebookPanel = $("#chat-notebook-panel");
    const notebookList = $("#chat-notebook-list");
    const notebookToggle = $("#chat-notebook-toggle");
    let history = [];
    let sessionMistakes = [];
    let busy = false;
    let saving = false;
    let replyId = 0;
    let pairKey = `${targetSelect.value}|${nativeSelect.value}`;

    const welcomeMarkup = `<div class="chat-empty-state"><span class="empty-icon" aria-hidden="true">✦</span><h3>Start with a simple message</h3><p>Say hello, order a coffee, or tell your tutor what you did today.</p></div>`;

    function currentPair() {
      return { target_language: targetSelect.value, native_language: nativeSelect.value };
    }

    function guardPair() {
      const invalid = targetSelect.value === nativeSelect.value;
      const warning = $("#pair-warning");
      if (warning) warning.hidden = !invalid;
      targetSelect.setAttribute("aria-invalid", invalid ? "true" : "false");
      nativeSelect.setAttribute("aria-invalid", invalid ? "true" : "false");
      if (invalid) notify("Choose different target and native languages to continue.", "error");
      return !invalid;
    }

    function resetForPairChange() {
      const nextPair = `${targetSelect.value}|${nativeSelect.value}`;
      if (nextPair === pairKey) return;
      pairKey = nextPair;
      history = [];
      messages.innerHTML = welcomeMarkup;
      if (sessionMistakes.length) notify("A new language pair starts a fresh conversation. Your session mistakes are still available to save.");
      updateMistakeCount();
    }

    targetSelect.addEventListener("change", resetForPairChange);
    nativeSelect.addEventListener("change", resetForPairChange);

    function updateMistakeCount() {
      const count = sessionMistakes.length;
      countLabel.textContent = `${count} mistake${count === 1 ? "" : "s"} this session`;
      const hasUnsaved = sessionMistakes.some((item) => !item.saved);
      saveButton.disabled = busy || saving || !hasUnsaved;
      saveButton.textContent = saving
        ? "Saving…"
        : count > 0 && !hasUnsaved
          ? "Saved to notebook ✓"
          : "Save session mistakes";
    }

    function appendUser(message, language) {
      messages.querySelector(".chat-empty-state")?.remove();
      const bubble = document.createElement("article");
      bubble.className = "chat-message user-message";
      bubble.innerHTML = `<span class="chat-speaker">You</span><p data-language="${escapeHtml(language)}">${escapeHtml(message)}</p>`;
      messages.appendChild(bubble);
      messages.scrollTop = messages.scrollHeight;
      return bubble;
    }

    function tutorMarkup(result, latestMessage) {
      replyId += 1;
      const translationId = `chat-translation-${replyId}`;
      const mistakes = Array.isArray(result.mistakes) ? result.mistakes : [];
      const corrections = result.has_mistakes && mistakes.length
        ? `<section class="chat-correction-panel" aria-label="Corrections">
            <p class="chat-correction-title">A few gentle corrections</p>
            <div class="chat-full-correction" data-language="${escapeHtml(result.target_language)}">
              <span class="chat-correction-label">You wrote</span><del class="chat-original-text">${escapeHtml(latestMessage)}</del>
              <span class="chat-correction-arrow" aria-hidden="true">→</span><span class="chat-correction-label">A natural correction</span>
              <strong class="chat-corrected-text">${escapeHtml(result.corrected_message)}</strong>
            </div>
            <ul class="chat-mistake-list">${mistakes.map((mistake) => `<li class="chat-mistake-detail">
              <div class="chat-mistake-line" data-language="${escapeHtml(result.target_language)}"><del>${escapeHtml(mistake.original)}</del><span aria-hidden="true">→</span><strong>${escapeHtml(mistake.corrected)}</strong><span class="chat-category">${escapeHtml(String(mistake.category).replaceAll("_", " "))}</span></div>
              <details><summary>Why is this better?</summary><p data-language="${escapeHtml(result.native_language)}">${escapeHtml(mistake.explanation)}</p></details>
            </li>`).join("")}</ul>
          </section>`
        : `<p class="chat-no-corrections" data-language="${escapeHtml(result.native_language)}">No corrections needed this time—nice work!</p>`;
      const words = Array.isArray(result.new_words) && result.new_words.length
        ? `<div class="chat-new-words"><span class="chat-correction-label">Useful words</span><ul>${result.new_words.map((word) => `<li><strong data-language="${escapeHtml(result.target_language)}">${escapeHtml(word.word)}</strong><span> · </span><span data-language="${escapeHtml(result.native_language)}">${escapeHtml(word.translation)}</span></li>`).join("")}</ul></div>`
        : "";
      return `<article class="chat-message tutor-message">
        <div class="chat-tutor-heading"><span class="chat-speaker">Vocably tutor</span><div class="chat-reply-actions">
          <button class="listen-button chat-listen-button" type="button" aria-label="Listen to tutor reply">◖ Listen</button>
          <button class="chat-translation-toggle" type="button" aria-expanded="false" aria-controls="${translationId}">Show translation</button>
        </div></div>
        <p class="chat-reply-text" data-language="${escapeHtml(result.target_language)}">${escapeHtml(result.reply)}</p>
        <p class="chat-reply-translation" id="${translationId}" data-language="${escapeHtml(result.native_language)}" hidden>${escapeHtml(result.reply_translation)}</p>
        <p class="chat-encouragement" data-language="${escapeHtml(result.native_language)}">${escapeHtml(result.encouragement)}</p>
        ${corrections}${words}
      </article>`;
    }

    function appendTutor(result, latestMessage) {
      messages.querySelector(".chat-empty-state")?.remove();
      messages.insertAdjacentHTML("beforeend", tutorMarkup(result, latestMessage));
      const bubble = messages.lastElementChild;
      bubble.querySelector(".chat-listen-button")?.addEventListener("click", () => speak(result.reply, result.target_language));
      bubble.querySelector(".chat-translation-toggle")?.addEventListener("click", (event) => {
        const button = event.currentTarget;
        const translation = bubble.querySelector(`#${CSS.escape(button.getAttribute("aria-controls"))}`);
        const expanded = button.getAttribute("aria-expanded") === "true";
        button.setAttribute("aria-expanded", expanded ? "false" : "true");
        button.textContent = expanded ? "Show translation" : "Hide translation";
        if (translation) translation.hidden = expanded;
      });
      messages.scrollTop = messages.scrollHeight;
    }

    function friendlyError(error) {
      if (error.status === 429 || /rate.?limit|too many|limit/i.test(error.message)) {
        return "You're practicing at a quick pace. Please pause for a moment, then try again.";
      }
      if (error.status === 502 || /AI tutor|Gemini|unavailable/i.test(error.message)) {
        return "Your tutor is having a brief connection issue. Your message is still here—please try again shortly.";
      }
      if (/failed to fetch|network|load failed/i.test(error.message)) {
        return "We couldn't reach the tutor. Check your connection and try again.";
      }
      return error.message || "We couldn't send that message. Please try again.";
    }

    function showError(message) {
      errorBox.innerHTML = `<p>${escapeHtml(message)}</p><button class="retry-button" type="button">Try again</button>`;
      errorBox.hidden = false;
      $(".retry-button", errorBox)?.addEventListener("click", () => form.requestSubmit(), { once: true });
    }

    async function refreshNotebook() {
      notebookList.innerHTML = `<p class="quiet-empty">Loading your saved corrections…</p>`;
      try {
        const entries = await requestJson("/ui/mistakes");
        if (!entries.length) {
          notebookList.innerHTML = `<div class="empty-state notebook-empty"><span class="empty-icon" aria-hidden="true">✎</span><h3>No saved corrections yet</h3><p>Save mistakes from a chat session to review them later.</p></div>`;
          return;
        }
        notebookList.innerHTML = entries.map((entry) => {
          const when = entry.created_at ? new Date(entry.created_at).toLocaleDateString() : "";
          return `<article class="notebook-entry">
            <div class="notebook-entry-meta"><span>${escapeHtml(entry.language.toUpperCase())} · ${escapeHtml(entry.category.replaceAll("_", " "))} · ${escapeHtml(entry.severity)}</span><time>${escapeHtml(when)}</time></div>
            <p class="notebook-correction" data-language="${escapeHtml(entry.language)}"><del>${escapeHtml(entry.original)}</del><span aria-hidden="true">→</span><strong>${escapeHtml(entry.corrected)}</strong></p>
            <details><summary>Review explanation</summary><p data-language="${escapeHtml(entry.native_language)}">${escapeHtml(entry.explanation)}</p></details>
          </article>`;
        }).join("");
      } catch (error) {
        notebookList.innerHTML = `<div class="inline-error" role="alert"><p>${escapeHtml(error.message)}</p><button class="retry-button" type="button">Try again</button></div>`;
        $(".retry-button", notebookList)?.addEventListener("click", refreshNotebook, { once: true });
      }
    }

    notebookToggle.addEventListener("click", async () => {
      const open = notebookPanel.hidden;
      notebookPanel.hidden = !open;
      notebookToggle.setAttribute("aria-expanded", open ? "true" : "false");
      if (open) await refreshNotebook();
    });
    $("#chat-notebook-refresh")?.addEventListener("click", refreshNotebook);

    saveButton.addEventListener("click", async () => {
      const unsaved = sessionMistakes.filter((item) => !item.saved);
      if (!unsaved.length || busy || saving) return;
      saving = true;
      saveButton.textContent = "Saving…";
      updateMistakeCount();
      let saved = 0;
      try {
        const groups = new Map();
        unsaved.forEach((item) => {
          const key = `${item.target_language}|${item.native_language}`;
          if (!groups.has(key)) groups.set(key, []);
          groups.get(key).push(item);
        });
        for (const batchGroup of groups.values()) {
          for (let start = 0; start < batchGroup.length; start += 100) {
            const batch = batchGroup.slice(start, start + 100);
            const result = await requestJson("/ui/chat/save-mistakes", {
              method: "POST",
              body: JSON.stringify({
                target_language: batch[0].target_language,
                native_language: batch[0].native_language,
                mistakes: batch.map(({ target_language, native_language, saved: _saved, ...mistake }) => mistake)
              })
            });
            batch.forEach((item) => { item.saved = true; });
            saved += result.saved;
          }
        }
        notify(saved ? `Saved ${saved} correction${saved === 1 ? "" : "s"} to your mistake notebook.` : "These corrections are already in your notebook.");
        if (!notebookPanel.hidden) await refreshNotebook();
      } catch (error) {
        notify(`Some corrections could not be saved: ${error.message}`, "error");
      } finally {
        saving = false;
        updateMistakeCount();
      }
    });

    input.addEventListener("input", () => { characterCount.textContent = `${input.value.length} / 500`; });
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (busy || !guardPair()) return;
      const message = input.value.trim();
      if (!message) {
        notify("Write a short message before sending it.", "error");
        input.focus();
        return;
      }
      const pair = currentPair();
      const requestPairKey = `${pair.target_language}|${pair.native_language}`;
      const userBubble = appendUser(message, pair.target_language);
      errorBox.hidden = true;
      errorBox.innerHTML = "";
      typing.hidden = false;
      busy = true;
      targetSelect.disabled = true;
      nativeSelect.disabled = true;
      sendButton.disabled = true;
      sendButton.textContent = "Thinking…";
      updateMistakeCount();
      try {
        const result = await requestJson("/ui/chat", {
          method: "POST",
          body: JSON.stringify({
            ...pair,
            level: levelSelect.value,
            scenario: scenarioSelect.value,
            message,
            history: history.slice(-10)
          })
        });
        if (pairKey !== requestPairKey || `${targetSelect.value}|${nativeSelect.value}` !== requestPairKey) {
          userBubble.remove();
          showError("Your language pair changed while the tutor was replying. Your message is still here—send it again to continue in the new pair.");
          return;
        }
        appendTutor(result, message);
        history = [...history, { role: "user", content: message }, { role: "assistant", content: result.reply }].slice(-10);
        if (result.has_mistakes) {
          result.mistakes.forEach((mistake) => sessionMistakes.push({
            ...mistake,
            target_language: result.target_language,
            native_language: result.native_language,
            saved: false
          }));
        }
        input.value = "";
        characterCount.textContent = "0 / 500";
        updateMistakeCount();
      } catch (error) {
        userBubble.remove();
        if (!messages.children.length) messages.innerHTML = welcomeMarkup;
        showError(friendlyError(error));
      } finally {
        busy = false;
        targetSelect.disabled = false;
        nativeSelect.disabled = false;
        typing.hidden = true;
        sendButton.disabled = targetSelect.value === nativeSelect.value;
        sendButton.innerHTML = 'Send message <span aria-hidden="true">→</span>';
        updateMistakeCount();
      }
    });

    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        form.requestSubmit();
      }
    });
    updateMistakeCount();
  }

  function onReady() {
    // The existing practice script restores the user's saved language pair on DOMContentLoaded.
    window.requestAnimationFrame(setupChat);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", onReady, { once: true });
  else onReady();
})();
