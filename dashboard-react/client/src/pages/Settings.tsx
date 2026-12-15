import { useEffect, useState } from "react";
import { ChevronDown, Moon, Volume2, VolumeX, Sun, BookOpen } from "lucide-react";
import { PLAYER_LANGUAGES, getPlayerLanguage, getPlayerSoundEnabled, playerCopy, setPlayerPreference, type PlayerLanguage } from "@/lib/playerPreferences";
import { usePlayer } from "@/contexts/PlayerContext";
import { playerApi } from "@/lib/gateway";
import { toast } from "sonner";

const rules = [
  ["cardSelection", "cardSelectionDesc"], ["gameplay", "gameplayDesc"], ["winningPatterns", "winningPatternsDesc"], ["claiming", "claimingDesc"], ["fairPlay", "fairPlayDesc"],
] as const;

export default function Settings() {
  const { player } = usePlayer();
  const [dark, setDark] = useState(() => localStorage.getItem("aki-bingo:theme") !== "light");
  const [sound, setSound] = useState(getPlayerSoundEnabled);
  const [language, setLanguage] = useState<PlayerLanguage>(getPlayerLanguage);
  const [openRule, setOpenRule] = useState<number | null>(null);
  const t = playerCopy(language);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    document.documentElement.classList.toggle("light", !dark);
    localStorage.setItem("aki-bingo:theme", dark ? "dark" : "light");
  }, [dark]);

  useEffect(() => {
    const sync = () => { setLanguage(getPlayerLanguage()); setSound(getPlayerSoundEnabled()); };
    window.addEventListener("aki-bingo:preferences", sync);
    return () => window.removeEventListener("aki-bingo:preferences", sync);
  }, []);

  function toggleSound() {
    const next = !sound;
    setSound(next);
    setPlayerPreference("aki-bingo:sound", next ? "on" : "off");
  }

  function chooseLanguage(code: PlayerLanguage) {
    setLanguage(code);
    setPlayerPreference("aki-bingo:language", code);
    if (player) void playerApi.setLanguage(code).catch(() => toast.error("Language saved on this device, but could not sync to your account."));
  }

  return <div className="min-h-[calc(100vh-56px)] bg-[linear-gradient(180deg,#0D1117_0%,#0A1628_42%,#111827_100%)] px-4 py-5 pb-24">
    <div className="mb-6"><h1 className="text-xl font-black uppercase tracking-wider text-white">{t("settings")}</h1><p className="mt-1 text-[11px] text-white/40">{t("settingsSubtitle")}</p></div>
    <SectionLabel>{t("preferences")}</SectionLabel>
    <div className="mb-5 overflow-hidden rounded-2xl border border-white/[0.08] bg-black/25">
      <SettingRow icon={sound ? <Volume2 className="h-4 w-4 text-emerald-300" /> : <VolumeX className="h-4 w-4 text-red-300" />} title={t("sound")} subtitle={sound ? t("enabled") : t("muted")} onClick={toggleSound} value={sound} />
      <SettingRow icon={dark ? <Moon className="h-4 w-4 text-blue-300" /> : <Sun className="h-4 w-4 text-orange-300" />} title={t("nightMode")} subtitle={dark ? t("dark") : t("light")} onClick={() => setDark((value) => !value)} value={dark} last />
    </div>
    <SectionLabel>{t("language")}</SectionLabel>
    <div className="mb-5 overflow-hidden rounded-2xl border border-white/[0.08] bg-black/25">{PLAYER_LANGUAGES.map(([code, label, flag], index) => <button key={code} onClick={() => chooseLanguage(code)} className={`flex w-full items-center gap-3 px-4 py-3.5 text-left ${index < PLAYER_LANGUAGES.length - 1 ? "border-b border-white/[0.05]" : ""} ${language === code ? "bg-cyan-500/[0.08]" : ""}`}><span className="w-7 text-center text-xl">{flag}</span><span className={`flex-1 text-sm font-bold ${language === code ? "text-cyan-200" : "text-white/55"}`}>{label}</span>{language === code && <span className="flex h-5 w-5 items-center justify-center rounded-full border border-cyan-300/40 bg-cyan-300/15 text-[11px] text-cyan-200">✓</span>}</button>)}</div>
    <SectionLabel>{t("information")}</SectionLabel>
    <div className="overflow-hidden rounded-2xl border border-white/[0.08] bg-black/25"><div className="flex items-center gap-3 border-b border-white/[0.05] px-4 py-3.5"><div className="flex h-8 w-8 items-center justify-center rounded-xl bg-cyan-500/10"><BookOpen className="h-4 w-4 text-cyan-300" /></div><span className="text-sm font-black text-white">{t("gameRules")}</span></div>{rules.map(([title, description], index) => <div key={title} className={index < rules.length - 1 ? "border-b border-white/[0.05]" : ""}><button onClick={() => setOpenRule(openRule === index ? null : index)} className="flex w-full items-center justify-between px-4 py-3.5 text-left"><span className={`text-[11px] font-bold ${openRule === index ? "text-cyan-200" : "text-white/55"}`}>{t(title)}</span><ChevronDown className={`h-4 w-4 text-white/35 transition-transform ${openRule === index ? "rotate-180" : ""}`} /></button>{openRule === index && <p className="px-4 pb-4 text-xs leading-5 text-white/45">{t(description)}</p>}</div>)}</div>
    <p className="mt-6 text-center text-[9px] font-bold uppercase tracking-widest text-white/20">Aki Bingo · player game</p>
  </div>;
}

function SectionLabel({ children }: { children: React.ReactNode }) { return <div className="mb-2 px-1 text-[9px] font-bold uppercase tracking-widest text-white/30">{children}</div>; }
function SettingRow({ icon, title, subtitle, onClick, value, last = false }: { icon: React.ReactNode; title: string; subtitle: string; onClick: () => void; value: boolean; last?: boolean }) { return <div className={`flex items-center justify-between px-4 py-3.5 ${last ? "" : "border-b border-white/[0.05]"}`}><div className="flex items-center gap-3"><div className="flex h-8 w-8 items-center justify-center rounded-xl bg-white/[0.05]">{icon}</div><div><div className="text-sm font-bold text-white">{title}</div><div className="text-[10px] text-white/35">{subtitle}</div></div></div><button onClick={onClick} aria-label={`Toggle ${title}`} className={`relative h-7 w-12 rounded-full transition-colors ${value ? "bg-gradient-to-r from-[#FF8C00] to-[#FFB000]" : "bg-white/10"}`}><span className={`absolute top-1/2 h-5 w-5 -translate-y-1/2 rounded-full bg-white shadow-md transition-all ${value ? "left-[calc(100%-1.5rem)]" : "left-1"}`} /></button></div>; }
