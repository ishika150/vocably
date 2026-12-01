"use strict";

const MENU_ID = "vocably-check-selection";
const PENDING_SELECTION_KEY = "vocablyPendingSelection";

async function registerContextMenu() {
  await chrome.contextMenus.removeAll();
  chrome.contextMenus.create({
    id: MENU_ID,
    title: "Check with Vocably",
    contexts: ["selection"]
  });
  await chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true });
}

chrome.runtime.onInstalled.addListener(() => {
  registerContextMenu().catch(() => {});
});

chrome.runtime.onStartup.addListener(() => {
  registerContextMenu().catch(() => {});
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId !== MENU_ID || !tab?.id) return;
  const text = String(info.selectionText || "").trim().slice(0, 500);
  if (!text) return;
  const selection = { id: crypto.randomUUID(), text };

  // Selection text stays in extension storage/messaging; no webpage script or network call.
  await chrome.storage.local.set({ [PENDING_SELECTION_KEY]: selection });
  try {
    await chrome.sidePanel.open({ tabId: tab.id });
  } catch (_) {
    // Keep the selection pending so it is picked up when the side panel is opened manually.
  }
  try {
    await chrome.runtime.sendMessage({ type: "VOCABLY_SELECTED_TEXT", selection });
  } catch (_) {
    // The panel may not have finished opening; it reads the pending selection from storage.
  }
});
