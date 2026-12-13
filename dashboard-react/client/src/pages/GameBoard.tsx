// Style reminder: keep the legacy compact dark-glass game board, but make live state authoritative, stable, and immediately legible on Telegram WebView.

import { Check, Eye, Loader2, Music, Volume2, VolumeX, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useSearch } from "wouter";
import { usePlayer } from "@/contexts/PlayerContext";
import { playerApi, prewarmSelectionRound, type Cartela, type Round } from "@/lib/gateway";
import { observeRealtimeConnection, observeRound } from "@/lib/realtime";
import { etb } from "@/lib/format";
import { cardValues, fallbackCartela, isValidCartela } from "@/lib/cartelaFallback";
import { Switch } from "@/components/ui/switch";
import { WinnerAnnouncement, type WinnerAnnouncementData } from "@/components/player/WinnerAnnouncement";

const letters = ["B", "I", "N", "G", "O"];
const colors = ["#3B82F6", "#8B5CF6", "#D946EF", "#10B981", "#F97316"];
const numbers = Array.from({ length: 75 }, (_, index) => index + 1);
const EMPTY_MARKED = new Set<number>();
let nextAudioSessionId = 0;
let activeAudioSessionId = 0;
let activeVoiceAudio: HTMLAudioElement | null = null;
function statusRank(status?: string) { return status === "completed" ? 3 : status === "playing" ? 2 : status === "selecting" ? 1 : 0; }

export default function GameBoard() {
  const [, navigate] = useLocation();
  const search = useSearch();
  const roundId = new URLSearchParams(search).get("round") || "";
  const { player } = usePlayer();
  const playerId = String(player?.user_id || "");
  const [round, setRound] = useState<Round | null>(null);
  const selectionPath = `/select?stake=${encodeURIComponent(String(Number(round?.stake) || 10))}`;
  const [loadError, setLoadError] = useState("");
  const [cartelas, setCartelas] = useState<Cartela[]>([]);
  const [cardsLoading, setCardsLoading] = useState(false);
  const [cardError, setCardError] = useState("");
  const [marked, setMarked] = useState<Record<number, Set<number>>>({});
  const [autoMark, setAutoMark] = useState(true);
  const [voice, setVoice] = useState(true);
  const [music, setMusic] = useState(false);
  const [current, setCurrent] = useState<number | null>(null);

  // WinnerAnnouncement renders the authoritative server payout as PRIZE PER WINNER.
  const [winnerAnnouncement, setWinnerAnnouncement] = useState<(WinnerAnnouncementData & { key: string }) | null>(null);
  const [winnerCartela, setWinnerCartela] = useState<Cartela | null>(null);
  const [returnCountdown, setReturnCountdown] = useState(10);
  const previousCalled = useRef<number[] | null>(null);
  const lastPlayedCall = useRef("");
  const audioSessionId = useRef(0);
  const callAudio = useRef<HTMLAudioElement | null>(null);
  const cartelaAudio = useRef<HTMLAudioElement | null>(null);
  const numberAudioCache = useRef<Map<number, HTMLAudioElement>>(new Map());
  const announcedWinner = useRef("");

  if (audioSessionId.current === 0) audioSessionId.current = ++nextAudioSessionId;

  useEffect(() => {
    activeAudioSessionId = audioSessionId.current;
    return () => {
      if (activeAudioSessionId === audioSessionId.current) activeAudioSessionId = 0;
      if (activeVoiceAudio) { activeVoiceAudio.pause(); activeVoiceAudio = null; }
      callAudio.current?.pause();
      cartelaAudio.current?.pause();
      numberAudioCache.current.forEach((audio) => { audio.pause(); audio.removeAttribute("src"); audio.load(); });
      numberAudioCache.current.clear();
      callAudio.current = null;
      cartelaAudio.current = null;
      previousCalled.current = null;
      lastPlayedCall.current = "";
    };
  }, []);

  useEffect(() => {
    const preloadId = window.setTimeout(() => {
      for (let number = 1; number <= 75; number += 1) {
        if (numberAudioCache.current.has(number)) continue;
        const letter = letters[Math.floor((number - 1) / 15)];
        const audio = new Audio(`/audio/${letter}${number}.mp3`);
        audio.preload = "auto";
        audio.load();
        numberAudioCache.current.set(number, audio);
      }
    }, 0);
    return () => window.clearTimeout(preloadId);
  }, []);

  useEffect(() => {
    previousCalled.current = null;
    lastPlayedCall.current = "";
  }, [roundId]);

  const applyRound = useCallback((next: Round | null) => {
    if (!next) { setRound(null); return; }
    setRound((previous) => {
      if (!previous) return next;
      const previousCalls = previous.called_numbers?.length || 0;
      const nextCalls = next.called_numbers?.length || 0;
      if (nextCalls < previousCalls || statusRank(next.status) < statusRank(previous.status)) return previous;

      // Socket.IO and the durable event bridge can deliver two snapshots out
      // of order. For the same call count, never let an older deadline replace
      // the newer one, otherwise the visible clock can jump back to "Go".
      if (nextCalls === previousCalls) {
        const previousDeadline = previous.next_number_at ? new Date(previous.next_number_at).getTime() : 0;
        const nextDeadline = next.next_number_at ? new Date(next.next_number_at).getTime() : 0;
        if (previousDeadline > 0 && nextDeadline > 0 && nextDeadline < previousDeadline) return previous;
      }

      // A completed snapshot without winner fields can be an older fanout
      // payload. Preserve a winner already known by the client so the result
      // dialog cannot be skipped by an out-of-order event.
      if (previous.status === "completed" && previous.winners?.length && next.status === "completed" && !next.winners?.length) return previous;
      if (previous.status === "completed" && previous.winning_cartela && next.status === "completed" && !next.winning_cartela) return previous;

      // The handoff primes GameBoard with the selected cartelas before the
      // background join finishes. A delayed pre-join snapshot must not erase
      // that player entry and briefly render Spectating mode.
      if (playerId) {
        const previousPlayer = previous.players?.[playerId];
        const nextPlayer = next.players?.[playerId];
        const previousCartelas = previousPlayer?.cartelas || [];
        const nextCartelas = nextPlayer?.cartelas || [];
        if (previousCartelas.length > 0 && nextCartelas.length === 0) {
          return {
            ...next,
            players: {
              ...(next.players || {}),
              [playerId]: {
                ...(nextPlayer || {}),
                ...previousPlayer,
                cartelas: previousCartelas,
              },
            },
          };
        }
      }

      return next;
    });
  }, [playerId]);

  useEffect(() => {
    if (!roundId) { navigate("/", { replace: true }); return; }
    setRound(null);
    setLoadError("");
    const unsubscribe = observeRound(roundId, applyRound, { onError: () => setLoadError("This round is no longer available. Please choose a new stake.") });
    return unsubscribe;
  }, [applyRound, navigate, roundId]);

  const playerCartelaKey = (round?.players?.[playerId]?.cartelas || []).slice(0, 2).map(Number).join(",");
  const playerCartelaNumbers = useMemo(() => playerCartelaKey.split(",").map(Number).filter((number) => Number.isInteger(number) && number > 0), [playerCartelaKey]);
  const hasPlayerEntry = Boolean(playerId && round?.players && Object.prototype.hasOwnProperty.call(round.players, playerId));

  useEffect(() => {
    if (!hasPlayerEntry || !playerCartelaKey) { setCartelas([]); setCardsLoading(false); return; }
    const ids = playerCartelaKey.split(",").map(Number).filter((number) => Number.isInteger(number) && number > 0);
    if (!ids.length) { setCartelas([]); setCardsLoading(false); return; }
    let active = true;
    setCardsLoading(true);
    setCardError("");
    // The backend generator is deterministic by cartela number, so the player
    // gets an immediate exact card while the server copy hydrates in background.
    setCartelas(ids.map((number) => fallbackCartela(number)));
    Promise.all(ids.map(async (number) => ({ number, card: (await playerApi.cartela(number)).cartela })))
      .then((items) => {
        if (!active) return;
        const validItems = items.filter(({ number, card }) => isValidCartela(card, number));
        setCartelas(validItems.map(({ card }) => card as Cartela).concat(items.filter(({ number, card }) => !isValidCartela(card, number)).map(({ number }) => fallbackCartela(number))));
        if (validItems.length < ids.length) setCardError("Showing the verified local cartela while the server card is unavailable.");
      })
      .catch(() => { if (active) setCardError("Showing the verified local cartela while the server card is unavailable."); })
      .finally(() => { if (active) setCardsLoading(false); });
    return () => { active = false; };
  }, [hasPlayerEntry, playerCartelaKey]);

  const calledNumbers = round?.called_numbers || [];
  const called = useMemo(() => new Set(calledNumbers), [calledNumbers]);

  useEffect(() => {
    const latest = calledNumbers[calledNumbers.length - 1] || null;
    const previous = previousCalled.current;
    setCurrent(latest);
    const previousLatest = previous?.[previous.length - 1] || null;
    const callKey = latest ? `${roundId}:${latest}` : "";
    const isNewCall = previous !== null && latest !== null && calledNumbers.length > previous.length && latest !== previousLatest && lastPlayedCall.current !== callKey;
    if (isNewCall) {
      lastPlayedCall.current = callKey;
      if (voice && activeAudioSessionId === audioSessionId.current) playNumberAudio(latest, numberAudioCache.current, callAudio, audioSessionId.current);
    }
    previousCalled.current = calledNumbers;
  }, [audioSessionId, calledNumbers, roundId, voice]);

  useEffect(() => {
    if (!autoMark || !cartelas.length || !calledNumbers.length) return;
    const calledSet = new Set(calledNumbers);
    setMarked((old) => {
      const next = { ...old };
      let changed = false;
      for (const card of cartelas) {
        const existing = new Set(next[card.number] || []);
        for (const value of flattenCartela(card)) if (calledSet.has(value)) existing.add(value);
        if (existing.size !== (next[card.number]?.size || 0)) { next[card.number] = existing; changed = true; }
      }
      return changed ? next : old;
    });
  }, [autoMark, calledNumbers, cartelas]);

  // Realtime is the fast path. REST recovery is intentionally enabled only
  // while Socket.IO is disconnected, matching the supplied UI and avoiding a
  // second active stream competing with durable round snapshots.
  useEffect(() => {
    if (!roundId) return;
    let active = true;
    let recoveryTimer: number | null = null;
    const refreshRound = () => {
      void playerApi.round(roundId)
        .then(({ round: latest }) => { if (active) applyRound(latest); })
        .catch(() => undefined);
    };
    const setRecovery = (connected: boolean) => {
      if (connected) {
        if (recoveryTimer !== null) { window.clearInterval(recoveryTimer); recoveryTimer = null; }
        return;
      }
      if (recoveryTimer === null) {
        refreshRound();
        recoveryTimer = window.setInterval(refreshRound, 3000);
      }
    };
    const unsubscribe = observeRealtimeConnection(setRecovery);
    return () => { active = false; unsubscribe(); if (recoveryTimer !== null) window.clearInterval(recoveryTimer); };
  }, [applyRound, roundId]);

  useEffect(() => {
    if (!round || round.status !== "completed") return;
    const winnerId = String(round.winners?.[0] || "");
    const cartelaNumber = Number(round.winning_cartela || 0);
    if (!winnerId || !Number.isInteger(cartelaNumber) || cartelaNumber < 1) {
      navigate("/", { replace: true });
      return;
    }
    const key = `${round.id || roundId}:${winnerId}:${cartelaNumber}`;
    const name = round.winner_name || round.players?.[winnerId]?.name || "Player";
    setWinnerAnnouncement({ key, name, cartelaNumber, payout: Number(round.prize_per_winner || 0), isSelf: winnerId === playerId });
    if (announcedWinner.current !== key) {
      announcedWinner.current = key;
      if (voice && activeAudioSessionId === audioSessionId.current) playCartelaAudio(cartelaNumber, cartelaAudio, audioSessionId.current);
    }
  }, [navigate, playerId, round, roundId, selectionPath, voice]);

  useEffect(() => {
    if (!winnerAnnouncement) { setWinnerCartela(null); return; }
    let active = true;
    playerApi.cartela(winnerAnnouncement.cartelaNumber).then((response) => {
      if (active) setWinnerCartela(response.cartela);
    }).catch(() => { if (active) setWinnerCartela(null); });
    return () => { active = false; };
  }, [winnerAnnouncement?.key]);

  useEffect(() => {
    if (!winnerAnnouncement) return;
    void prewarmSelectionRound(Math.max(10, Number(round?.stake) || 10)).catch(() => undefined);
    setReturnCountdown(10);
    const timerId = window.setInterval(() => setReturnCountdown((seconds) => seconds > 0 ? seconds - 1 : 0), 1000);
    return () => window.clearInterval(timerId);
  }, [winnerAnnouncement?.key]);

  useEffect(() => {
    if (winnerAnnouncement && returnCountdown === 0) navigate(selectionPath, { replace: true });
  }, [navigate, returnCountdown, selectionPath, winnerAnnouncement]);

  function mark(cardNumber: number, number: number) {
    if (!called.has(number)) return;
    setMarked((old) => ({ ...old, [cardNumber]: new Set([...Array.from(old[cardNumber] || []), number]) }));
  }

  if (!round) return <div className="flex min-h-[calc(100vh-56px)] flex-col items-center justify-center gap-3 px-6 text-center text-white/45">{loadError ? <><p className="text-sm text-red-300">{loadError}</p><button onClick={() => navigate("/", { replace: true })} className="rounded-xl bg-[#FF8C00] px-5 py-2.5 text-xs font-black text-white">Choose a stake</button></> : <><Loader2 className="h-5 w-5 animate-spin" /><p className="text-xs">Connecting to the live round…</p></>}</div>;

  const isSpectator = !hasPlayerEntry || playerCartelaNumbers.length === 0;
  const roundStatusLabel = round.status === "completed" ? "Round complete" : round.status === "selecting" ? "Selection" : isSpectator ? "Spectating live" : "Live game";
  const sharedDerashPool = roundDerashPool(round);

  return <div className="flex min-h-[calc(100vh-56px)] flex-col bg-[linear-gradient(180deg,#0D1117_0%,#0A0F18_50%,#111827_100%)] px-2 py-1">
    <div className="mb-1 flex items-center justify-between rounded-xl border border-white/[0.06] bg-[#1A1A2E]/60 px-3 py-1.5"><span className="text-[10px] font-black uppercase tracking-wider text-white/65">{roundStatusLabel}</span><span className="text-[10px] font-bold text-white/35">#{String(round.id || roundId).slice(0, 8)}</span></div>
    <div className="grid grid-cols-3 gap-1.5">{[["GAME", `#${String(round.id || roundId).slice(0, 8)}`, "orange"], ["CARTELAS", round.player_count || 0, "green"], ["BET", etb(round.stake), "blue"], ["DERASH POOL", etb(sharedDerashPool), "purple"], ["CALLED", called.size, "teal"]].map(([label, value, tone]) => <div key={String(label)} className={`rounded-xl border px-2 py-1.5 ${toneClass(String(tone))}`}><p className="text-[8px] font-bold uppercase tracking-wider opacity-60">{label}</p><p className="mt-1 text-[10px] font-black">{value}</p></div>)}</div>
    {round.status === "selecting" && <div className="mt-1 rounded-xl border border-purple-400/30 bg-purple-500/20 px-4 py-2 text-center text-xs font-black text-purple-200">Game starting soon · the next number will be called automatically</div>}
    <div className="mt-1 flex min-h-0 flex-1 gap-2 pb-3">
      <section className="order-1 flex w-[45%] flex-col rounded-2xl border border-white/[0.06] bg-[#1A1A2E]/70 p-2 backdrop-blur-md"><div className="mb-1.5 grid grid-cols-5 gap-0.5">{letters.map((letter, index) => <div key={letter} className="rounded-lg py-1 text-center text-[10px] font-black text-white" style={{ background: colors[index] }}>{letter}</div>)}</div><div className="grid flex-1 grid-cols-5 gap-px overflow-hidden">{numbers.map((number) => <div key={number} className={`flex aspect-square items-center justify-center rounded-[3px] text-[8px] font-black ${called.has(number) ? "text-white shadow-[0_0_8px_rgba(255,255,255,0.35)]" : "bg-white/[0.02] text-white/25"}`} style={called.has(number) ? { background: colors[Math.floor((number - 1) / 15)] } : undefined}>{number}</div>)}</div></section>
      <section className="order-2 flex w-[55%] flex-col rounded-2xl border border-white/[0.06] bg-[#1A1A2E]/70 p-2 backdrop-blur-md"><div className="flex items-center justify-center gap-2 py-1"><button onClick={() => setVoice((value) => !value)} aria-label="Toggle voice" className={`audio-btn flex h-8 w-8 shrink-0 items-center justify-center rounded-full border ${voice ? "border-emerald-400/30 bg-emerald-500/10 text-emerald-300" : "border-white/10 bg-white/[0.08] text-white/45"}`}>{voice ? <Volume2 className="h-4 w-4" /> : <VolumeX className="h-4 w-4" />}</button><div className="number-circle-outer flex h-14 w-14 items-center justify-center rounded-full bg-[conic-gradient(from_0deg,#FFD700,#FF8C00,#FFD700,#FF8C00,#FFD700)] p-[3px]">{current ? <div className="flex h-full w-full flex-col items-center justify-center rounded-full border-2 border-yellow-300/30 bg-[radial-gradient(circle,#1A1A2E_60%,#0D1117_100%)]"><span className="text-[10px] font-black" style={{ color: colors[Math.floor((current - 1) / 15)] }}>{letters[Math.floor((current - 1) / 15)]}</span><span className="text-lg font-black">{current}</span></div> : <div className="flex h-full w-full items-center justify-center rounded-full bg-[#1A1A2E] text-[9px] text-white/30">Waiting</div>}</div><button onClick={() => setMusic((value) => !value)} aria-label="Toggle music" className={`audio-btn flex h-8 w-8 shrink-0 items-center justify-center rounded-full border ${music ? "border-orange-400/30 bg-orange-500/10 text-orange-300" : "border-white/10 bg-white/[0.08] text-white/45"}`}><Music className="h-4 w-4" /></button></div><div className="my-1 h-px bg-white/[0.06]" /><div className="flex min-h-[22px] gap-1 overflow-x-auto py-1 [scrollbar-width:none]">{calledNumbers.slice(-12).map((number) => <span key={number} className={`called-tag flex min-w-[36px] flex-col items-center rounded-lg border px-2 py-[3px] ${tagClass(number)}`}><span className="text-[8px] font-bold leading-none" style={{ color: colors[Math.floor((number - 1) / 15)] }}>{letters[Math.floor((number - 1) / 15)]}</span><span className="text-[11px] font-black leading-tight text-white">{number}</span></span>)}</div><div className="my-1 h-px bg-white/[0.06]" /><div className="flex min-h-0 flex-1 flex-col gap-1.5 overflow-y-auto">{cartelas.length ? cartelas.map((card) => <CartelaCard key={card.number} card={card} marked={marked[card.number] || EMPTY_MARKED} called={called} onMark={(number) => mark(card.number, number)} />) : playerCartelaNumbers.length ? playerCartelaNumbers.map((number) => <CartelaLoadingCard key={number} number={number} />) : <div className="flex flex-1 flex-col items-center justify-center px-2 py-4 text-center"><Eye className="mb-2 h-7 w-7 text-[#FF8C00]" /><p className="mb-1 text-sm font-bold text-[#FFB45C]">Spectating mode</p><p className="text-xs leading-5 text-white/45">You are watching this round. Join the next selecting round to play with a cartela.</p>{cardError && <p className="mt-2 text-[10px] text-red-300">{cardError}</p>}</div>}</div>
</section>
    </div>
    <div className="section-separator mx-2 h-px bg-white/[0.08]" /><div className="mt-auto px-2 py-2"><div className="flex items-center justify-between gap-2 rounded-2xl border border-white/[0.08] bg-[#1A1A2E]/80 px-3 py-2 backdrop-blur-xl"><button onClick={() => navigate("/", { replace: true })} className="flex items-center gap-1.5 rounded-xl border border-red-500/25 bg-red-500/15 px-3 py-2 text-[11px] font-semibold text-red-400 transition-transform active:scale-95"><X className="h-3.5 w-3.5" /> Leave</button><label className={`flex items-center gap-2 rounded-xl border px-3 py-2 ${autoMark ? "border-emerald-400/30 bg-emerald-500/10" : "border-white/10 bg-white/[0.04]"}`}><span className={`text-[10px] font-black uppercase tracking-wider ${autoMark ? "text-emerald-300" : "text-white/45"}`}>Auto mark</span><Switch checked={autoMark} onCheckedChange={setAutoMark} aria-label="Toggle automatic number marking" className="h-5 w-9 border-white/10 data-[state=checked]:bg-emerald-500 data-[state=unchecked]:bg-white/15 [&_[data-slot=switch-thumb]]:size-4" /></label></div></div>
    {winnerAnnouncement && <WinnerAnnouncement winner={winnerAnnouncement} cartela={winnerCartela} called={called} countdown={returnCountdown} onReturn={() => navigate(selectionPath, { replace: true })} />}
  </div>;
}

function CartelaLoadingCard({ number }: { number: number }) { return <div className="overflow-hidden rounded-xl border border-orange-400/30"><div className="bg-gradient-to-br from-[#FF8C00] to-[#FF6B00] py-1 text-center text-[10px] font-black tracking-wider text-white">CARTELA NO: {number}</div><div className="flex min-h-[118px] items-center justify-center gap-1.5 bg-[#1A1A2E] text-[9px] text-white/40"><Loader2 className="h-3 w-3 animate-spin text-[#FF8C00]" /> Syncing card</div></div>; }

function CartelaCard({ card, marked, called, onMark }: { card: Cartela; marked: Set<number>; called: Set<number>; onMark: (number: number) => void }) { const values = cardValues(card, card.number); return <div className="cartela-container overflow-hidden rounded-xl border border-orange-400/30"><div className="cartela-header bg-gradient-to-br from-[#FF8C00] to-[#FF6B00] py-1 text-center text-[10px] font-black tracking-wider text-white">CARTELA NO: {card.number}</div><div className="grid grid-cols-5 gap-px" style={{ background: "rgba(26,26,46,0.5)" }}>{letters.map((letter, index) => <div key={letter} className="py-0.5 text-center text-[8px] font-black text-white" style={{ background: colors[index] }}>{letter}</div>)}{values.map((number, index) => { const isMarked = marked.has(number) || index === 12; return <button key={`${card.number}-${index}`} onClick={() => onMark(number)} className={`cartela-cell aspect-square text-[9px] font-black transition-transform active:scale-90 ${isMarked ? "marked bg-gradient-to-br from-[#10B981] to-[#059669] text-white shadow-[0_0_8px_rgba(16,185,129,0.3)]" : "bg-[rgba(30,35,64,0.8)] text-white/75"}`} disabled={!called.has(number) && index !== 12}>{index === 12 ? "★" : number}</button>; })}</div></div>; }
function roundDerashPool(round: Round) { const cartelas = Math.max(0, Number(round.player_count) || 0); const stake = Math.max(0, Number(round.stake) || 0); if (round.status === "playing") return Math.round(cartelas * stake * 0.80 * 100) / 100; const authoritative = Number(round.derash); if (Number.isFinite(authoritative) && authoritative >= 0) return authoritative; return Math.round(cartelas * stake * 0.80 * 100) / 100; }
function flattenCartela(card?: Cartela) { return cardValues(card, card?.number); }
function playNumberAudio(number: number, cache: Map<number, HTMLAudioElement>, audioRef: { current: HTMLAudioElement | null }, sessionId: number) { if (activeAudioSessionId !== sessionId) return; const letter = letters[Math.floor((number - 1) / 15)]; const audio = cache.get(number) || new Audio(`/audio/${letter}${number}.mp3`); audio.preload = "auto"; audio.currentTime = 0; cache.set(number, audio); activeVoiceAudio?.pause(); audioRef.current?.pause(); activeVoiceAudio = audio; audioRef.current = audio; void audio.play().catch(() => undefined); }
function playCartelaAudio(number: number, audioRef: { current: HTMLAudioElement | null }, sessionId: number) { if (activeAudioSessionId !== sessionId) return; const audio = new Audio(`/audio/cartela_bingo/cartela_${number}.mp3`); audio.preload = "auto"; activeVoiceAudio?.pause(); audioRef.current?.pause(); activeVoiceAudio = audio; audioRef.current = audio; void audio.play().catch(() => undefined); }
function toneClass(tone: string) { return tone === "orange" ? "border-[#FF8C00]/30 bg-[#FF8C00]/10 text-[#FF8C00]" : tone === "green" ? "border-[#10B981]/30 bg-[#10B981]/10 text-[#34D399]" : tone === "blue" ? "border-[#3B82F6]/30 bg-[#3B82F6]/10 text-[#60A5FA]" : tone === "purple" ? "border-[#A855F7]/30 bg-[#A855F7]/10 text-[#C084FC]" : tone === "teal" ? "border-[#14B8A6]/30 bg-[#14B8A6]/10 text-[#2DD4BF]" : "border-red-400/30 bg-red-500/10 text-red-300"; }
function tagClass(number: number) { return ["border-blue-400/40 bg-blue-500/20", "border-violet-400/40 bg-violet-500/20", "border-fuchsia-400/40 bg-fuchsia-500/20", "border-emerald-400/40 bg-emerald-500/20", "border-orange-400/40 bg-orange-500/20"][Math.floor((number - 1) / 15)] || "border-white/10 bg-white/5"; }
