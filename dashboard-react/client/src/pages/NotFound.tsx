// Style reminder: keep fallback states quiet, dark, and easy to escape back to the player shell.

import { Link } from "wouter";
import { useEffect, useState } from "react";
import { getPlayerLanguage, playerCopy, type PlayerLanguage } from "@/lib/playerPreferences";

export default function NotFound() {
  const [language, setLanguage] = useState<PlayerLanguage>(getPlayerLanguage);
  const t = playerCopy(language);
  useEffect(() => {
    const sync = () => setLanguage(getPlayerLanguage());
    window.addEventListener("aki-bingo:preferences", sync);
    return () => window.removeEventListener("aki-bingo:preferences", sync);
  }, []);
  return <div className="px-4 py-20 text-center"><p className="text-4xl font-black text-[#FF8C00]">404</p><h1 className="mt-3 text-xl font-black">{t("notFoundTitle")}</h1><p className="mt-2 text-xs text-white/40">{t("notFoundBody")}</p><Link href="/" className="mt-6 inline-flex rounded-xl bg-[#FF8C00] px-4 py-3 text-xs font-black text-white">{t("backHome")}</Link></div>;
}
