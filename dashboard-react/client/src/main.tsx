import { createRoot } from "react-dom/client";
import App from "./App";
import "./index.css";

const CLIENT_SESSION_VERSION = "2026-12-13-gameboard-audio-reset-1";

function startFreshClientSession() {
  try {
    if (window.localStorage.getItem("aki-bingo:client-session") === CLIENT_SESSION_VERSION) return;
    [
      "kelembingo.playerToken",
      "kelembingo.playerSession",
      "kelembingo.adminToken",
      "aki-bingo:chunk-retry",
    ].forEach((key) => window.localStorage.removeItem(key));
    window.sessionStorage.clear();
    window.localStorage.setItem("aki-bingo:client-session", CLIENT_SESSION_VERSION);
  } catch {
    // Storage can be unavailable in restricted Telegram WebView modes.
  }
}

startFreshClientSession();
createRoot(document.getElementById("root")!).render(<App />);
