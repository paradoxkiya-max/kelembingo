// Style reminder: replicate the legacy Telegram Mini App chrome: compact centered title bar, close/overflow controls, and fixed four-item bottom nav.

import { Gamepad2, History as HistoryIcon, MoreVertical, Settings as SettingsIcon, UserRound, WalletCards, X } from "lucide-react";
import { Link, useLocation } from "wouter";
import { useEffect, useState } from "react";
import { callerVoice } from "@/lib/bingoVoice";
import { getPlayerLanguage, playerCopy, type PlayerLanguage } from "@/lib/playerPreferences";

const navItems = [
  { href: "/", key: "game", icon: Gamepad2 },
  { href: "/history", key: "history", icon: HistoryIcon },
  { href: "/wallet", key: "wallet", icon: WalletCards },
  { href: "/profile", key: "profile", icon: UserRound },
  { href: "/settings", key: "settings", icon: SettingsIcon },
] as const;

type TelegramApp = { close?: () => void; showPopup?: (options: { title: string; message: string }) => void };

function telegramApp() {
  return (window as Window & { Telegram?: { WebApp?: TelegramApp } }).Telegram?.WebApp;
}

export default function PlayerShell({ children }: { children: React.ReactNode }) {
  const [location] = useLocation();
  const [language, setLanguage] = useState<PlayerLanguage>(getPlayerLanguage);
  const t = playerCopy(language);
  useEffect(() => {
    const sync = () => setLanguage(getPlayerLanguage());
    window.addEventListener("aki-bingo:preferences", sync);
    return () => window.removeEventListener("aki-bingo:preferences", sync);
  }, []);
  // Start warming the caller clips as soon as the player enters the app, so
  // loading is already underway before they reach the selection screen.
  useEffect(() => {
    callerVoice.preloadAll();
    callerVoice.resume();
  }, []);
  // Browsers/WebViews suspend audio when the app is backgrounded or navigated
  // away. Resume as soon as the page becomes visible or focused again.
  useEffect(() => {
    const resume = () => {
      if (document.visibilityState !== "hidden") callerVoice.resume();
    };
    document.addEventListener("visibilitychange", resume);
    window.addEventListener("focus", resume);
    window.addEventListener("pageshow", resume);
    return () => {
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("focus", resume);
      window.removeEventListener("pageshow", resume);
    };
  }, []);
  // Unlock audio on the very first interaction anywhere in the player app so
  // the first call is never blocked waiting for a later gesture.
  useEffect(() => {
    const unlock = () => callerVoice.unlock();
    window.addEventListener("pointerdown", unlock, true);
    window.addEventListener("touchstart", unlock, true);
    window.addEventListener("keydown", unlock, true);
    return () => {
      window.removeEventListener("pointerdown", unlock, true);
      window.removeEventListener("touchstart", unlock, true);
      window.removeEventListener("keydown", unlock, true);
    };
  }, []);
  const immersive = location === "/select" || location === "/game";

  return <div className="player-app min-h-screen bg-[#0D1117] text-white"><div className="mx-auto flex min-h-screen w-full max-w-[420px] flex-col bg-[linear-gradient(180deg,#0D1117_0%,#0A1628_42%,#111827_100%)] shadow-[0_0_80px_rgba(0,0,0,0.35)]">
    <header className="telegram-header sticky top-0 z-40 flex h-14 shrink-0 items-center justify-between border-b border-white/10 bg-[#0D1117]/95 px-4 backdrop-blur-sm">
      <button onClick={() => telegramApp()?.close?.()} className="flex h-8 w-8 items-center justify-center rounded-full bg-white/10 text-white/70 transition-colors hover:text-white" aria-label="Close Aki Bingo"><X className="h-4 w-4" /></button>
      <span className="text-sm font-semibold text-white">Aki Bingo</span>
      <button onClick={() => telegramApp()?.showPopup?.({ title: "Aki Bingo", message: "A fun bingo game! Select stake and play." })} className="flex h-8 w-8 items-center justify-center rounded-full bg-white/10 text-white/70 transition-colors hover:text-white" aria-label="About Aki Bingo"><MoreVertical className="h-4 w-4" /></button>
    </header>
    <main className={`screen-transition flex-1 ${immersive ? "pb-0" : "pb-20"}`}>{children}</main>
    {!immersive && <nav className="fixed bottom-0 left-1/2 z-40 flex w-full max-w-[420px] -translate-x-1/2 items-center justify-around border-t border-white/10 bg-[#0D1117]/95 px-1 py-2 backdrop-blur-sm" aria-label="Player navigation">{navItems.map(({ href, key, icon: Icon }) => { const active = href === "/" ? location === "/" : location.startsWith(href); return <Link key={href} href={href} className={`nav-item flex min-w-0 flex-1 flex-col items-center gap-1 px-1 py-1 text-[9px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#FF8C00] ${active ? "text-[#FF8C00]" : "text-white/90 hover:text-white"}`} aria-current={active ? "page" : undefined}><Icon className="h-5 w-5" strokeWidth={active ? 2.5 : 2} />{t(key)}</Link>; })}</nav>}
  </div></div>;
}
