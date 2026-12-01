# Vocably Chrome side panel

A plain Manifest V3 extension (no build step) for sending language-practice messages to a Vocably backend.

## Load unpacked

1. Start the Vocably FastAPI server (or use its HTTPS deployment URL).
2. Open `chrome://extensions` in Chrome 116 or later and enable **Developer mode**.
3. Choose **Load unpacked** and select this `extension/` directory.
4. Open the extension's **Options** page. Set the backend base URL, target and native languages, CEFR level, scenario and a Vocably API key with only the `chat:write` scope.
5. Save settings. Chrome prompts for host access to the configured backend host only. Open the Vocably side panel from the toolbar.
6. Select text on a page, right-click, and choose **Check with Vocably**. The extension opens the side panel, puts the selection in the message field and submits it for tutor analysis.

For a local server, the default URL is `http://localhost:8000`. For a deployed server, enter its `https://...` base URL. The server enables CORS for Chrome extension origins used by the API.

## Permissions and data flow

The manifest requests only `sidePanel`, `storage` and `contextMenus`. It has no pre-granted website host permission. Optional HTTPS host patterns and loopback-only HTTP patterns are declared so the Options page can request a precise host permission for the backend the user configures; unencrypted HTTP is blocked for remote hosts. Permission for an old host is removed when the backend changes. The extension does not inject a content script and does not make network requests from a webpage.

The context-menu selection is obtained by the extension service worker via the Chrome context-menu event, passed to the side panel through extension messaging/storage, and sent to `POST /api/v1/chat` with `X-API-Key`. The side panel sends the last ten role/content history entries. It keeps the conversation history only in side-panel memory; it does not persist chat transcripts.

The backend URL, target/native languages, level, scenario and API key are stored in `chrome.storage.local`. The API key is therefore extractable by a user with access to the browser profile or extension debugging tools. Use a dedicated key with only `chat:write`, keep Vocably's API rate limit in mind, and revoke/rotate the key if exposed. Never put a Gemini API key in this extension: Gemini credentials belong on the server only.
