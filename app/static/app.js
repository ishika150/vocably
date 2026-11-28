(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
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
    const response = await fetch(path, {
      ...options,
      headers,
      credentials: "same-origin"
    });
    let data = {};
    try { data = await response.json(); } catch (_) { data = {}; }
    if (!response.ok) {
      const message = data?.error?.message || "That did not work. Please try again.";
      throw new Error(message);
    }
    return data;
  }

  function setLoading(container, count = 2) {
    if (!container) return;
    container.innerHTML = `<div class="skeleton-grid">${Array.from({ length: count }, () => `
      <div class="skeleton-card" aria-hidden="true"><div class="skeleton-line short"></div><div class="skeleton-line mid"></div><div class="skeleton-line"></div><div class="skeleton-line mid"></div></div>`).join("")}</div>`;
  }

  function showError(container, message, retry) {
    if (!container) return;
    container.innerHTML = `<div class="inline-error" role="alert"><p>${escapeHtml(message)}</p><button class="retry-button" type="button">Try again</button></div>`;
    const button = $(".retry-button", container);
    if (button && retry) button.addEventListener("click", retry, { once: true });
    else if (button) button.hidden = true;
  }

  function applyLanguage(element, code) {
    if (element && code) element.dataset.language = code;
  }

  function displayLanguage(code) {
    const language = languageByCode[code];
    return language ? `${language.native_name} · ${language.name}` : code;
  }

  function speakWord(word, code) {
    if (!("speechSynthesis" in window) || !("SpeechSynthesisUtterance" in window)) {
      notify("Listen is not available in this browser. Try a recent version of Chrome, Edge or Safari.", "error");
      return;
    }
    const language = languageByCode[code];
    const utterance = new SpeechSynthesisUtterance(word);
    utterance.lang = language?.speech_code || "en-US";
    utterance.rate = 0.9;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
  }

  function setupPractice() {
    const targetSelect = $("#target-language");
    const nativeSelect = $("#native-language");
    if (!targetSelect || !nativeSelect) return;

    const safeStorage = {
      get(key) { try { return localStorage.getItem(key); } catch (_) { return null; } },
      set(key, value) { try { localStorage.setItem(key, value); } catch (_) {} }
    };
    const savedTarget = safeStorage.get("vocably.target_language");
    const savedNative = safeStorage.get("vocably.native_language");
    if (savedTarget && languageByCode[savedTarget]) targetSelect.value = savedTarget;
    if (savedNative && languageByCode[savedNative]) nativeSelect.value = savedNative;
    if (targetSelect.value === nativeSelect.value) {
      targetSelect.value = targetSelect.value === "en" ? "es" : "en";
    }

    const pairWarning = $("#pair-warning");
    function currentPair() {
      return { target_language: targetSelect.value, native_language: nativeSelect.value };
    }
    function refreshPairWarning() {
      const invalid = targetSelect.value === nativeSelect.value;
      pairWarning.hidden = !invalid;
      targetSelect.setAttribute("aria-invalid", invalid ? "true" : "false");
      nativeSelect.setAttribute("aria-invalid", invalid ? "true" : "false");
      safeStorage.set("vocably.target_language", targetSelect.value);
      safeStorage.set("vocably.native_language", nativeSelect.value);
    }
    function guardPair() {
      if (targetSelect.value === nativeSelect.value) {
        refreshPairWarning();
        notify("Choose different target and native languages to continue.", "error");
        targetSelect.focus();
        return false;
      }
      return true;
    }
    targetSelect.addEventListener("change", refreshPairWarning);
    nativeSelect.addEventListener("change", refreshPairWarning);
    refreshPairWarning();

    // Accessible tab controls: arrows, Home and End move focus and activate a tab.
    const tabs = $$("[role='tab'][data-tab]");
    function activateTab(tab, moveFocus = false) {
      tabs.forEach((item) => {
        const active = item === tab;
        item.classList.toggle("is-active", active);
        item.setAttribute("aria-selected", active ? "true" : "false");
        item.tabIndex = active ? 0 : -1;
        const panel = $(`#panel-${item.dataset.tab}`);
        if (panel) {
          panel.hidden = !active;
          panel.classList.toggle("is-visible", active);
        }
      });
      if (moveFocus) tab.focus();
    }
    tabs.forEach((tab, index) => {
      tab.addEventListener("click", () => activateTab(tab));
      tab.addEventListener("keydown", (event) => {
        let next = null;
        if (event.key === "ArrowRight") next = tabs[(index + 1) % tabs.length];
        if (event.key === "ArrowLeft") next = tabs[(index - 1 + tabs.length) % tabs.length];
        if (event.key === "Home") next = tabs[0];
        if (event.key === "End") next = tabs[tabs.length - 1];
        if (next) { event.preventDefault(); activateTab(next, true); }
      });
    });
    const hashTab = window.location.hash.replace(/^#/, "");
    const matchingTab = tabs.find((tab) => tab.dataset.tab === hashTab || `panel-${tab.dataset.tab}` === hashTab);
    if (matchingTab) activateTab(matchingTab);

    // Topic suggestions fill the vocabulary topic field.
    $$(".chip-button[data-topic]").forEach((button) => button.addEventListener("click", () => {
      const field = $("#vocab-topic");
      if (field) { field.value = button.dataset.topic; field.focus(); }
    }));

    let decks = [];
    let vocabItems = [];
    let vocabPair = null;
    let activeFlashDeck = null;
    let flashCards = [];
    let flashIndex = 0;
    let quizState = null;

    function fillDeckSelect(select, emptyText, preferredId = "") {
      if (!select) return;
      const current = preferredId || select.value;
      if (!decks.length) {
        select.innerHTML = `<option value="">${escapeHtml(emptyText)}</option>`;
        return;
      }
      select.innerHTML = decks.map((deck) => {
        const label = `${deck.name} · ${displayLanguage(deck.target_language)}`;
        return `<option value="${escapeHtml(deck.id)}">${escapeHtml(label)}</option>`;
      }).join("");
      if (decks.some((deck) => deck.id === current)) select.value = current;
    }

    async function loadDecks(preferredId = "") {
      try {
        decks = await requestJson("/ui/decks");
        fillDeckSelect($("#save-deck-select"), "Create a deck first", preferredId);
        fillDeckSelect($("#flash-deck-select"), "No decks yet", preferredId);
        const flashSelect = $("#flash-deck-select");
        if (flashSelect?.value) await loadFlashDeck(flashSelect.value);
        else {
          activeFlashDeck = null;
          flashCards = [];
          renderFlashcard();
        }
      } catch (error) {
        notify(error.message, "error");
      }
    }

    function renderFlashEmpty(message, detail) {
      const container = $("#flashcard-container");
      const controls = $("#flashcard-controls");
      if (controls) controls.hidden = true;
      if (container) container.innerHTML = `<div class="empty-state"><span class="empty-icon" aria-hidden="true">◈</span><h3>${escapeHtml(message)}</h3><p>${escapeHtml(detail)}</p></div>`;
    }

    function renderFlashcard() {
      const container = $("#flashcard-container");
      const controls = $("#flashcard-controls");
      if (!activeFlashDeck || flashCards.length === 0) {
        renderFlashEmpty("A deck is a great place to start", "Create one here or save a word list from Vocabulary.");
        return;
      }
      if (flashIndex >= flashCards.length) flashIndex = 0;
      const card = flashCards[flashIndex];
      if (controls) controls.hidden = false;
      container.innerHTML = `<button type="button" class="flashcard" id="flashcard-flip" aria-pressed="false" aria-label="Flip flashcard">
        <span class="flashcard-inner">
          <span class="flashcard-face flashcard-front" data-language="${escapeHtml(activeFlashDeck.target_language)}">
            <span class="flashcard-kicker">${escapeHtml(card.part_of_speech)} · tap to reveal</span>
            <span class="flashcard-word">${escapeHtml(card.word)}</span>
            <span class="flashcard-sub">${escapeHtml(card.pronunciation)}</span>
          </span>
          <span class="flashcard-face flashcard-back" data-language="${escapeHtml(activeFlashDeck.native_language)}">
            <span class="flashcard-kicker">Your translation</span>
            <span class="flashcard-translation">${escapeHtml(card.translation)}</span>
            <span class="flashcard-tip">${escapeHtml(card.memory_tip)}</span>
          </span>
        </span>
      </button>`;
      const flip = $("#flashcard-flip", container);
      flip?.addEventListener("click", () => {
        const flipped = flip.classList.toggle("is-flipped");
        flip.setAttribute("aria-pressed", flipped ? "true" : "false");
      });
      const knownCount = flashCards.filter((item) => item.status === "known").length;
      const pct = flashCards.length ? Math.round(knownCount * 100 / flashCards.length) : 0;
      $("#flash-progress-text").textContent = `${knownCount} of ${flashCards.length} known`;
      $("#flash-card-index").textContent = `Card ${flashIndex + 1} of ${flashCards.length}`;
      $("#flash-progress-fill").style.width = `${pct}%`;
      $("#flash-progress").setAttribute("aria-valuenow", String(pct));
    }

    async function loadFlashDeck(deckId) {
      if (!deckId) {
        activeFlashDeck = null;
        flashCards = [];
        renderFlashcard();
        return;
      }
      const container = $("#flashcard-container");
      if (container) container.innerHTML = `<div class="skeleton-card" aria-label="Loading deck"><div class="skeleton-line short"></div><div class="skeleton-line"></div><div class="skeleton-line mid"></div></div>`;
      try {
        activeFlashDeck = await requestJson(`/ui/decks/${encodeURIComponent(deckId)}`);
        flashCards = activeFlashDeck.cards || [];
        flashIndex = 0;
        renderFlashcard();
      } catch (error) {
        activeFlashDeck = null;
        flashCards = [];
        showError(container, error.message, () => loadFlashDeck(deckId));
      }
    }

    const flashDeckSelect = $("#flash-deck-select");
    flashDeckSelect?.addEventListener("change", () => loadFlashDeck(flashDeckSelect.value));
    $("#refresh-decks")?.addEventListener("click", () => loadDecks(flashDeckSelect?.value || ""));

    async function changeFlashStatus(status) {
      const card = flashCards[flashIndex];
      if (!card || !activeFlashDeck) return;
      try {
        await requestJson(`/ui/cards/${encodeURIComponent(card.id)}`, {
          method: "PATCH",
          body: JSON.stringify({
            target_language: activeFlashDeck.target_language,
            native_language: activeFlashDeck.native_language,
            status
          })
        });
        card.status = status;
        flashIndex = (flashIndex + 1) % flashCards.length;
        renderFlashcard();
      } catch (error) {
        notify(error.message, "error");
      }
    }
    $("#mark-known")?.addEventListener("click", () => changeFlashStatus("known"));
    $("#mark-learning")?.addEventListener("click", () => changeFlashStatus("learning"));

    $("#deck-form")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!guardPair()) return;
      const button = $("#deck-form button[type='submit']");
      const oldText = button.textContent;
      button.disabled = true;
      try {
        const pair = currentPair();
        const deck = await requestJson("/ui/decks", {
          method: "POST",
          body: JSON.stringify({ ...pair, name: $("#deck-name").value.trim() || "My vocabulary deck" })
        });
        await loadDecks(deck.id);
        notify("Your deck is ready.");
      } catch (error) {
        notify(error.message, "error");
      } finally {
        button.disabled = false;
        button.textContent = oldText;
      }
    });
    $("#shortcut-create-deck")?.addEventListener("click", () => {
      const tab = $("[data-tab='flashcards']");
      if (tab) activateTab(tab);
      $("#deck-name")?.focus();
    });

    function renderVocabulary(result) {
      vocabItems = result.items || [];
      vocabPair = { target_language: result.target_language, native_language: result.native_language };
      const output = $("#vocab-output");
      if (!vocabItems.length) {
        output.innerHTML = `<div class="empty-state wide-empty"><h3>No words came back</h3><p>Try the request again with another topic.</p></div>`;
        return;
      }
      output.innerHTML = vocabItems.map((item, index) => `
        <article class="word-card">
          <div class="word-card-header">
            <div><span class="word-pos">${escapeHtml(item.part_of_speech)}</span><h4 class="word-title" data-language="${escapeHtml(result.target_language)}">${escapeHtml(item.word)}</h4></div>
            <button class="listen-button" type="button" data-listen-index="${index}" aria-label="Listen to ${escapeHtml(item.word)}">◖ Listen</button>
          </div>
          <p class="word-translation" data-language="${escapeHtml(result.native_language)}">${escapeHtml(item.translation)}</p>
          <p class="word-pronunciation">${escapeHtml(item.pronunciation)}</p>
          <ul class="example-list">${(item.examples || []).map((example) => `<li><span class="example-target" data-language="${escapeHtml(result.target_language)}">${escapeHtml(example.target_sentence)}</span><span class="example-native" data-language="${escapeHtml(result.native_language)}">${escapeHtml(example.native_translation)}</span></li>`).join("")}</ul>
          <p class="memory-tip" data-language="${escapeHtml(result.native_language)}"><strong>Memory tip:</strong> ${escapeHtml(item.memory_tip)}</p>
          <div class="word-card-actions"><button type="button" class="save-word-button" data-save-index="${index}">Save to deck</button></div>
        </article>`).join("");
      $$("[data-listen-index]", output).forEach((button) => button.addEventListener("click", () => {
        const item = vocabItems[Number(button.dataset.listenIndex)];
        if (item) speakWord(item.word, result.target_language);
      }));
      $$("[data-save-index]", output).forEach((button) => button.addEventListener("click", () => saveVocabCard(Number(button.dataset.saveIndex), button)));
    }

    async function saveVocabCard(index, button) {
      const item = vocabItems[index];
      const deckId = $("#save-deck-select")?.value;
      if (!item || !deckId) {
        notify("Create a deck first, then save this word to it.", "error");
        const tab = $("[data-tab='flashcards']");
        if (tab) activateTab(tab);
        $("#deck-name")?.focus();
        return;
      }
      const deck = decks.find((candidate) => candidate.id === deckId);
      if (!deck || !vocabPair || deck.target_language !== vocabPair.target_language || deck.native_language !== vocabPair.native_language) {
        notify("This deck uses a different language pair. Create a deck for the current pair.", "error");
        return;
      }
      button.disabled = true;
      try {
        await requestJson(`/ui/decks/${encodeURIComponent(deckId)}/cards`, {
          method: "POST",
          body: JSON.stringify({ ...vocabPair, card: item })
        });
        button.textContent = "Saved ✓";
        notify(`Saved “${item.word}” to ${deck.name}.`);
        await loadDecks(deckId);
      } catch (error) {
        button.disabled = false;
        notify(error.message, "error");
      }
    }

    $("#vocab-form")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!guardPair()) return;
      const form = event.currentTarget;
      const output = $("#vocab-output");
      const body = {
        ...currentPair(),
        cefr_level: $("#vocab-level").value,
        topic: $("#vocab-topic").value.trim(),
        word_count: Number($("#vocab-count").value)
      };
      setLoading(output, 2);
      try {
        const result = await requestJson("/ui/vocabulary/generate", { method: "POST", body: JSON.stringify(body) });
        renderVocabulary(result);
      } catch (error) {
        showError(output, error.message, () => form.requestSubmit());
      }
    });

    function renderQuizQuestion() {
      const output = $("#quiz-output");
      if (!quizState) return;
      const total = quizState.questions.length;
      if (quizState.index >= total) {
        const score = quizState.results.reduce((sum, result) => sum + (result?.score || 0), 0);
        const average = Math.round(score / Math.max(1, quizState.results.length));
        const correct = quizState.results.filter((result) => result?.correct).length;
        output.innerHTML = `<div class="quiz-score-card"><div class="score-circle" aria-label="Final score ${average} percent">${average}%</div><div><p class="eyebrow">Quiz complete</p><h3>Nice work showing up.</h3><p>You answered ${correct} of ${total} correctly. Your average score was ${average}%.</p><button type="button" class="button button-secondary button-small" id="quiz-again">Try another quiz</button></div></div>`;
        $("#quiz-again")?.addEventListener("click", () => { quizState = null; $("#quiz-form").scrollIntoView({ behavior: "smooth", block: "center" }); });
        return;
      }
      const question = quizState.questions[quizState.index];
      const result = quizState.results[quizState.index];
      const savedAnswer = quizState.answers[quizState.index] || "";
      const typeLabels = { multiple_choice: "Multiple choice", fill_blank: "Fill in the blank", translation: "Translation" };
      let interaction = "";
      if (question.question_type === "multiple_choice") {
        interaction = `<div class="quiz-options">${(question.options || []).map((option) => `<button type="button" class="quiz-option" data-quiz-option="${escapeHtml(option)}" ${result ? "disabled" : ""}>${escapeHtml(option)}</button>`).join("")}</div>`;
      } else {
        interaction = `<form class="quiz-answer-form" id="quiz-answer-form"><input id="quiz-answer" type="text" maxlength="500" value="${escapeHtml(savedAnswer)}" placeholder="Type your answer…" autocomplete="off" ${result ? "disabled" : ""} required><button class="button button-primary button-small" type="submit" ${result ? "disabled" : ""}>Check answer</button></form>`;
      }
      let feedback = "";
      if (result) {
        feedback = `<div class="quiz-feedback ${result.correct ? "is-correct" : "is-incorrect"}" data-language="${escapeHtml(quizState.pair.native_language)}"><strong>${result.correct ? "That's right!" : "Keep going—you are learning."} <span>(${result.score}/100)</span></strong><p>${escapeHtml(result.explanation)}</p><p class="corrected-answer" data-language="${escapeHtml(quizState.pair.target_language)}">Answer: ${escapeHtml(result.corrected_answer)}</p></div><div class="quiz-next"><button type="button" class="button button-primary button-small" id="quiz-next">${quizState.index + 1 === total ? "See my score" : "Next question"} <span aria-hidden="true">→</span></button></div>`;
      }
      output.innerHTML = `<article class="quiz-card">
        <div class="quiz-topline"><span class="quiz-progress-copy">Question ${quizState.index + 1} of ${total}</span><span class="quiz-type-pill">${escapeHtml(typeLabels[question.question_type] || "Practice")}</span></div>
        <div class="progress-track" role="progressbar" aria-label="Quiz progress" aria-valuemin="0" aria-valuemax="${total}" aria-valuenow="${quizState.index + (result ? 1 : 0)}"><span style="width:${Math.round(quizState.index * 100 / total)}%"></span></div>
        <h3 class="quiz-question" data-language="${escapeHtml(quizState.pair.target_language)}">${escapeHtml(question.prompt)}</h3>
        ${interaction}
        <div id="quiz-feedback-area">${feedback}</div>
      </article>`;
      $$("[data-quiz-option]", output).forEach((button) => button.addEventListener("click", () => submitQuizAnswer(button.dataset.quizOption)));
      $("#quiz-answer-form", output)?.addEventListener("submit", (event) => {
        event.preventDefault();
        submitQuizAnswer($("#quiz-answer", output).value);
      });
      $("#quiz-next", output)?.addEventListener("click", () => {
        quizState.index += 1;
        renderQuizQuestion();
      });
    }

    async function submitQuizAnswer(answer) {
      if (!quizState || quizState.submitting || quizState.results[quizState.index]) return;
      const cleaned = String(answer || "").trim();
      if (!cleaned) { notify("Add an answer before checking it.", "error"); return; }
      quizState.submitting = true;
      quizState.answers[quizState.index] = cleaned;
      const buttons = $$(".quiz-option, #quiz-answer-form button", $("#quiz-output"));
      buttons.forEach((button) => { button.disabled = true; });
      const feedback = $("#quiz-feedback-area");
      if (feedback) feedback.innerHTML = `<div class="quiz-feedback"><div class="skeleton-line mid"></div><div class="skeleton-line"></div></div>`;
      const question = quizState.questions[quizState.index];
      try {
        const result = await requestJson("/ui/quiz/evaluate", {
          method: "POST",
          body: JSON.stringify({
            ...quizState.pair,
            quiz_id: quizState.quiz_id,
            question_id: question.id,
            user_answer: cleaned
          })
        });
        quizState.results[quizState.index] = result;
        quizState.submitting = false;
        renderQuizQuestion();
      } catch (error) {
        quizState.submitting = false;
        showError(feedback, error.message, () => submitQuizAnswer(cleaned));
      }
    }

    $("#quiz-form")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!guardPair()) return;
      const form = event.currentTarget;
      const output = $("#quiz-output");
      const pair = currentPair();
      const body = { ...pair, cefr_level: $("#quiz-level").value, topic: $("#quiz-topic").value.trim(), question_count: Number($("#quiz-count").value) };
      setLoading(output, 1);
      try {
        const quiz = await requestJson("/ui/quiz/generate", { method: "POST", body: JSON.stringify(body) });
        quizState = { ...quiz, pair, index: 0, results: Array(quiz.questions.length).fill(null), answers: Array(quiz.questions.length).fill(""), submitting: false };
        renderQuizQuestion();
      } catch (error) {
        showError(output, error.message, () => form.requestSubmit());
      }
    });

    function renderSentence(result) {
      const output = $("#sentence-output");
      const errors = result.errors?.length ? `<ul class="error-list">${result.errors.map((item) => `<li class="error-item"><strong>${escapeHtml(item.original)}</strong><span class="error-fix">→ ${escapeHtml(item.correction)}</span><p data-language="${escapeHtml(result.native_language)}">${escapeHtml(item.explanation)}</p></li>`).join("")}</ul>` : `<p class="overall-note">No specific errors spotted—nice work.</p>`;
      output.innerHTML = `<article class="sentence-result"><p class="eyebrow">Sentence feedback</p><span class="naturalness-score">Naturalness ${escapeHtml(result.naturalness_score)}/10</span><div class="corrected-box"><span class="label">Corrected sentence</span><p data-language="${escapeHtml(result.target_language)}">${escapeHtml(result.corrected_sentence)}</p></div><div class="result-label">What to improve</div>${errors}<p class="overall-note" data-language="${escapeHtml(result.native_language)}">${escapeHtml(result.overall_feedback)}</p></article>`;
    }

    $("#sentence-form")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!guardPair()) return;
      const form = event.currentTarget;
      const output = $("#sentence-output");
      const body = { ...currentPair(), sentence: $("#sentence-input").value.trim() };
      setLoading(output, 1);
      try {
        const result = await requestJson("/ui/sentence/check", { method: "POST", body: JSON.stringify(body) });
        renderSentence(result);
      } catch (error) {
        showError(output, error.message, () => form.requestSubmit());
      }
    });

    function renderWord(result) {
      const output = $("#word-output");
      output.innerHTML = `<article class="word-explainer-card">
        <div class="word-card-header"><div><p class="eyebrow">Word explained</p><h3 class="word-title" data-language="${escapeHtml(result.target_language)}">${escapeHtml(result.word)}</h3></div><button class="listen-button" type="button" id="word-listen">◖ Listen</button></div>
        <p class="word-pronunciation">${escapeHtml(result.pronunciation)}</p>
        <div class="corrected-box"><span class="label">Meaning</span><p data-language="${escapeHtml(result.native_language)}">${escapeHtml(result.meaning)}</p></div>
        <div class="explainer-grid">
          <section class="explainer-block"><h4>How it is used</h4><p data-language="${escapeHtml(result.native_language)}">${escapeHtml(result.usage)}</p></section>
          <section class="explainer-block"><h4>Register</h4><p data-language="${escapeHtml(result.native_language)}">${escapeHtml(result.register)}</p></section>
          <section class="explainer-block"><h4>Common mistakes</h4>${result.common_mistakes?.length ? `<ul>${result.common_mistakes.map((item) => `<li data-language="${escapeHtml(result.native_language)}">${escapeHtml(item)}</li>`).join("")}</ul>` : `<p>No common mistakes to flag.</p>`}</section>
          <section class="explainer-block"><h4>Similar words</h4>${result.similar_words?.length ? result.similar_words.map((item) => `<div class="similar-word" data-language="${escapeHtml(result.native_language)}"><strong data-language="${escapeHtml(result.target_language)}">${escapeHtml(item.word)}</strong> · ${escapeHtml(item.meaning)}<p>${escapeHtml(item.difference)}</p></div>`).join("") : `<p>No close alternatives found.</p>`}</section>
        </div>
      </article>`;
      $("#word-listen")?.addEventListener("click", () => speakWord(result.word, result.target_language));
    }

    $("#word-form")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!guardPair()) return;
      const form = event.currentTarget;
      const output = $("#word-output");
      const body = { ...currentPair(), word: $("#word-input").value.trim(), context: $("#word-context").value.trim() };
      setLoading(output, 1);
      try {
        const result = await requestJson("/ui/words/explain", { method: "POST", body: JSON.stringify(body) });
        renderWord(result);
      } catch (error) {
        showError(output, error.message, () => form.requestSubmit());
      }
    });

    loadDecks();
  }

  function setupDevelopers() {
    const keyForm = $("#key-form");
    const keyOutput = $("#key-output");
    if (!keyForm || !keyOutput) return;

    function showSecret(container, heading, description, secret) {
      container.innerHTML = `<div class="generated-secret"><h3>${escapeHtml(heading)}</h3><p>${escapeHtml(description)}</p><div class="secret-row"><code class="secret-value">${escapeHtml(secret)}</code><button type="button" class="copy-button">Copy</button></div></div>`;
      $(".copy-button", container)?.addEventListener("click", async (event) => {
        const button = event.currentTarget;
        try {
          await navigator.clipboard.writeText(secret);
          button.textContent = "Copied";
          notify("Copied to clipboard.");
          window.setTimeout(() => { button.textContent = "Copy"; }, 1800);
        } catch (_) {
          const range = document.createRange();
          range.selectNodeContents($(".secret-value", container));
          const selection = window.getSelection();
          selection.removeAllRanges();
          selection.addRange(range);
          notify("Select and copy the highlighted secret.", "error");
        }
      });
    }

    keyForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const scopes = $$("input[name='key-scope']:checked", keyForm).map((input) => input.value);
      const submit = $("button[type='submit']", keyForm);
      submit.disabled = true;
      submit.textContent = "Creating…";
      keyOutput.innerHTML = `<div class="skeleton-card"><div class="skeleton-line short"></div><div class="skeleton-line mid"></div></div>`;
      try {
        const result = await requestJson("/ui/keys", {
          method: "POST",
          body: JSON.stringify({ name: $("#key-name").value.trim(), scopes })
        });
        showSecret(keyOutput, "Your API key is ready", "Copy it now. Vocably cannot show this secret again after you leave this page.", result.api_key);
      } catch (error) {
        showError(keyOutput, error.message, () => keyForm.requestSubmit());
      } finally {
        submit.disabled = false;
        submit.innerHTML = "Create API key <span aria-hidden=\"true\">→</span>";
      }
    });

    const webhookForm = $("#webhook-form");
    const webhookOutput = $("#webhook-secret-output");
    const webhookList = $("#webhook-list");
    function renderWebhooks(records) {
      if (!records.length) {
        webhookList.innerHTML = `<p class="quiet-empty">No webhooks registered in this browser yet.</p>`;
        return;
      }
      webhookList.innerHTML = records.map((hook) => `<article class="webhook-item">
        <div class="webhook-item-top"><code>${escapeHtml(hook.url)}</code><span class="word-pos">Active</span></div>
        <p class="webhook-events">${(hook.events || []).map(escapeHtml).join(" · ")}</p>
        <div class="webhook-actions"><button type="button" data-deliveries="${escapeHtml(hook.id)}">Delivery attempts</button><button type="button" data-disable-hook="${escapeHtml(hook.id)}">Disable</button></div>
        <div class="delivery-list" data-delivery-box="${escapeHtml(hook.id)}" hidden></div>
      </article>`).join("");
      $$('[data-disable-hook]', webhookList).forEach((button) => button.addEventListener("click", async () => {
        button.disabled = true;
        try { await requestJson(`/ui/webhooks/${encodeURIComponent(button.dataset.disableHook)}`, { method: "DELETE" }); await loadWebhooks(); notify("Webhook disabled."); }
        catch (error) { button.disabled = false; notify(error.message, "error"); }
      }));
      $$('[data-deliveries]', webhookList).forEach((button) => button.addEventListener("click", async () => {
        const id = button.dataset.deliveries;
        const box = $(`[data-delivery-box="${CSS.escape(id)}"]`, webhookList);
        if (!box) return;
        box.hidden = false;
        box.innerHTML = `<p>Loading delivery attempts…</p>`;
        try {
          const deliveries = await requestJson(`/ui/webhooks/${encodeURIComponent(id)}/deliveries`);
          box.innerHTML = deliveries.length ? deliveries.map((item) => `<p>${escapeHtml(item.event_type)} · attempt ${escapeHtml(item.attempt)} · ${item.success ? "delivered" : "not delivered"}${item.http_status ? ` · HTTP ${escapeHtml(item.http_status)}` : ""}</p>`).join("") : `<p>No delivery attempts yet. New matching events will appear here.</p>`;
        } catch (error) { box.innerHTML = `<p>${escapeHtml(error.message)}</p>`; }
      }));
    }

    async function loadWebhooks() {
      try { renderWebhooks(await requestJson("/ui/webhooks")); }
      catch (error) { showError(webhookList, error.message, loadWebhooks); }
    }

    webhookForm?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const events = $$("input[name='webhook-event']:checked", webhookForm).map((input) => input.value);
      const submit = $("button[type='submit']", webhookForm);
      submit.disabled = true;
      submit.textContent = "Registering…";
      webhookOutput.innerHTML = "";
      try {
        const result = await requestJson("/ui/webhooks", {
          method: "POST",
          body: JSON.stringify({ url: $("#webhook-url").value.trim(), events })
        });
        showSecret(webhookOutput, "Webhook signing secret", "Shown once. Store it securely and use it to verify X-Vocably-Signature headers.", result.secret);
        await loadWebhooks();
        notify("Webhook registered.");
      } catch (error) {
        showError(webhookOutput, error.message, () => webhookForm.requestSubmit());
      } finally {
        submit.disabled = false;
        submit.innerHTML = "Register webhook <span aria-hidden=\"true\">→</span>";
      }
    });

    loadWebhooks();
  }

  document.addEventListener("DOMContentLoaded", () => {
    if (document.body.dataset.page === "practice") setupPractice();
    if (document.body.dataset.page === "developers") setupDevelopers();
  });
})();
