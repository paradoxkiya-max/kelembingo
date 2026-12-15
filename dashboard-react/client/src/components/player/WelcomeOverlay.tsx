import { useEffect, useState } from "react";

const SHOWN_KEY = "aki-bingo:welcome-shown";

export default function WelcomeOverlay() {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    try {
      if (sessionStorage.getItem(SHOWN_KEY)) return;
      sessionStorage.setItem(SHOWN_KEY, "1");
      setVisible(true);
      const timer = window.setTimeout(() => setVisible(false), 3000);
      return () => window.clearTimeout(timer);
    } catch {
      return undefined;
    }
  }, []);

  if (!visible) return null;
  return (
    <div className="pointer-events-none fixed inset-0 z-[100] overflow-hidden bg-[#05070B] animate-[akiWelcomeFade_3s_forwards]">
      <div className="absolute inset-0 bg-[radial-gradient(circle_at_50%_58%,rgba(255,140,0,0.2),transparent_34%),radial-gradient(circle_at_20%_22%,rgba(59,130,246,0.14),transparent_28%),radial-gradient(circle_at_80%_22%,rgba(168,85,247,0.14),transparent_26%)]" />
      <div className="absolute inset-0 flex items-center justify-center">
        <div className="flex flex-col items-center">
          <div className="relative mb-8 flex h-32 w-32 items-center justify-center">
            <div className="absolute inset-0 rounded-full border border-orange-300/30 animate-[akiRing_1.4s_ease-out_forwards]" />
            <div className="absolute inset-3 rounded-full border border-blue-300/25 animate-[akiRing_1.4s_ease-out_80ms_forwards]" />
            <div className="relative flex h-20 w-20 items-center justify-center rounded-3xl border border-white/15 bg-white/[0.07] shadow-[0_0_55px_rgba(255,140,0,0.25)] animate-[akiCore_600ms_cubic-bezier(.34,1.56,.64,1)_both]">
              <div className="grid grid-cols-3 gap-1.5">
                {Array.from({ length: 9 }, (_, index) => <span key={index} className={`h-2.5 w-2.5 rounded-[4px] ${index % 3 === 0 ? "bg-orange-300" : index % 3 === 1 ? "bg-blue-300" : "bg-purple-300"}`} />)}
              </div>
            </div>
          </div>
          <div className="rounded-full border border-white/10 bg-white/[0.06] px-4 py-2 text-[10px] font-semibold uppercase tracking-[0.5em] text-white/75 animate-[akiText_500ms_ease-out_320ms_both]">Welcome Back</div>
          <div className="mt-4 text-center animate-[akiText_500ms_ease-out_400ms_both]"><div className="bg-gradient-to-r from-white via-orange-100 to-blue-100 bg-clip-text text-3xl font-black uppercase tracking-[0.28em] text-transparent">AKI</div><div className="mt-1 text-[11px] font-semibold uppercase tracking-[0.65em] text-orange-200/85">Bingo Started</div></div>
          <div className="mt-8 h-[3px] w-56 overflow-hidden rounded-full bg-white/10"><div className="h-full w-full bg-gradient-to-r from-transparent via-orange-300 to-transparent animate-[akiBeam_1.05s_ease-in-out_520ms_both]" /></div>
        </div>
      </div>
      <style>{`@keyframes akiWelcomeFade{0%,76%{opacity:1;visibility:visible}100%{opacity:0;visibility:hidden}}@keyframes akiRing{0%{transform:scale(.4);opacity:0}55%{opacity:1}100%{transform:scale(1.08);opacity:.8}}@keyframes akiCore{0%{transform:scale(.2) rotate(-16deg);opacity:0}100%{transform:scale(1) rotate(0);opacity:1}}@keyframes akiText{0%{transform:translateY(12px);opacity:0}100%{transform:translateY(0);opacity:1}}@keyframes akiBeam{0%{transform:translateX(-110%)}100%{transform:translateX(110%)}}`}</style>
    </div>
  );
}
