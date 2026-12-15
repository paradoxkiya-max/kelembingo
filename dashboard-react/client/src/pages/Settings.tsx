import { useEffect, useState } from "react";
import { ChevronDown, Moon, Volume2, VolumeX, Sun, BookOpen } from "lucide-react";

const languages = [
  ["en", "English", "🇬🇧"], ["am", "አማርኛ", "🇪🇹"], ["ti", "ትግርኛ", "🇪🇹"], ["om", "Afaan Oromoo", "🇪🇹"], ["so", "Soomaali", "🇪🇹"],
] as const;

const rules = [
  ["Card selection", "Choose up to two cartelas during the live selection window. Each card uses the selected stake from your wallet."],
  ["Gameplay", "Numbers from 1 to 75 are called live. Mark matching numbers on your cartela or use Auto mark on the game board."],
  ["Winning patterns", "Complete a horizontal row, vertical column, diagonal, or the four corners. Only the server can confirm a valid win."],
  ["Claiming the prize", "Press BINGO when your pattern is complete. The verified prize is shown in the winner announcement."],
  ["Fair play", "False claims are rejected for the round. Repeated invalid claims may restrict access."],
] as const;

export default function Settings() {
  const [dark, setDark] = useState(() => localStorage.getItem("aki-bingo:theme") !== "light");
  const [sound, setSound] = useState(() => localStorage.getItem("aki-bingo:sound") !== "off");
  const [language, setLanguage] = useState(() => localStorage.getItem("aki-bingo:language") || "en");
  const [openRule, setOpenRule] = useState<number | null>(null);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    document.documentElement.classList.toggle("light", !dark);
    localStorage.setItem("aki-bingo:theme", dark ? "dark" : "light");
  }, [dark]);

  function toggleSound() {
    const next = !sound;
    setSound(next);
    localStorage.setItem("aki-bingo:sound", next ? "on" : "off");
  }

  return <div className="min-h-[calc(100vh-56px)] bg-[linear-gradient(180deg,#0D1117_0%,#0A1628_42%,#111827_100%)] px-4 py-5 pb-24">
    <div className="mb-6"><h1 className="text-xl font-black uppercase tracking-wider text-white">Settings</h1><p className="mt-1 text-[11px] text-white/40">Customize your Aki Bingo experience</p></div>
    <SectionLabel>Preferences</SectionLabel>
    <div className="mb-5 overflow-hidden rounded-2xl border border-white/[0.08] bg-black/25">
      <SettingRow icon={sound ? <Volume2 className="h-4 w-4 text-emerald-300" /> : <VolumeX className="h-4 w-4 text-red-300" />} title="Sound" subtitle={sound ? "Enabled" : "Muted"} onClick={toggleSound} value={sound} />
      <SettingRow icon={dark ? <Moon className="h-4 w-4 text-blue-300" /> : <Sun className="h-4 w-4 text-orange-300" />} title="Night mode" subtitle={dark ? "Dark" : "Light"} onClick={() => setDark((value) => !value)} value={dark} last />
    </div>
    <SectionLabel>Language</SectionLabel>
    <div className="mb-5 overflow-hidden rounded-2xl border border-white/[0.08] bg-black/25">{languages.map(([code, label, flag], index) => <button key={code} onClick={() => { setLanguage(code); localStorage.setItem("aki-bingo:language", code); }} className={`flex w-full items-center gap-3 px-4 py-3.5 text-left ${index < languages.length - 1 ? "border-b border-white/[0.05]" : ""} ${language === code ? "bg-orange-500/[0.08]" : ""}`}><span className="w-7 text-center text-xl">{flag}</span><span className={`flex-1 text-sm font-bold ${language === code ? "text-orange-200" : "text-white/55"}`}>{label}</span>{language === code && <span className="h-2 w-2 rounded-full bg-orange-400 shadow-[0_0_10px_rgba(255,140,0,.8)]" />}</button>)}</div>
    <SectionLabel>Information</SectionLabel>
    <div className="overflow-hidden rounded-2xl border border-white/[0.08] bg-black/25"><div className="flex items-center gap-3 border-b border-white/[0.05] px-4 py-3.5"><div className="flex h-8 w-8 items-center justify-center rounded-xl bg-orange-500/10"><BookOpen className="h-4 w-4 text-orange-300" /></div><span className="text-sm font-black text-white">Game Rules</span></div>{rules.map(([title, description], index) => <div key={title} className={index < rules.length - 1 ? "border-b border-white/[0.05]" : ""}><button onClick={() => setOpenRule(openRule === index ? null : index)} className="flex w-full items-center justify-between px-4 py-3.5 text-left"><span className={`text-[11px] font-bold ${openRule === index ? "text-orange-200" : "text-white/55"}`}>{title}</span><ChevronDown className={`h-4 w-4 text-white/35 transition-transform ${openRule === index ? "rotate-180" : ""}`} /></button>{openRule === index && <p className="px-4 pb-4 text-xs leading-5 text-white/45">{description}</p>}</div>)}</div>
    <p className="mt-6 text-center text-[9px] font-bold uppercase tracking-widest text-white/20">Aki Bingo · player game</p>
  </div>;
}

function SectionLabel({ children }: { children: React.ReactNode }) { return <div className="mb-2 px-1 text-[9px] font-bold uppercase tracking-widest text-white/30">{children}</div>; }
function SettingRow({ icon, title, subtitle, onClick, value, last = false }: { icon: React.ReactNode; title: string; subtitle: string; onClick: () => void; value: boolean; last?: boolean }) { return <div className={`flex items-center justify-between px-4 py-3.5 ${last ? "" : "border-b border-white/[0.05]"}`}><div className="flex items-center gap-3"><div className="flex h-8 w-8 items-center justify-center rounded-xl bg-white/[0.05]">{icon}</div><div><div className="text-sm font-bold text-white">{title}</div><div className="text-[10px] text-white/35">{subtitle}</div></div></div><button onClick={onClick} aria-label={`Toggle ${title}`} className={`relative h-7 w-12 rounded-full transition-colors ${value ? "bg-gradient-to-r from-[#FF8C00] to-[#FFB000]" : "bg-white/10"}`}><span className={`absolute top-1/2 h-5 w-5 -translate-y-1/2 rounded-full bg-white shadow-md transition-all ${value ? "left-[calc(100%-1.5rem)]" : "left-1"}`} /></button></div>; }
