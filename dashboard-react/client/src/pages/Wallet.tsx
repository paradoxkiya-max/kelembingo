// Style reminder: match the legacy wallet flow with a compact dark-glass balance card, clear ETB actions, and accessible Telegram-sized dialogs.

import { ArrowDownToLine, ArrowUpFromLine, CheckCircle2, Loader2, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { usePlayer } from "@/contexts/PlayerContext";
import { playerApi, type Transaction } from "@/lib/gateway";
import { etb, relativeDate, walletValue } from "@/lib/format";
import { observePlayerPayments } from "@/lib/realtime";
import { getPlayerLanguage, playerCopy, type PlayerLanguage } from "@/lib/playerPreferences";

type DepositValues = { name: string; amount: string; transactionId: string };
type WithdrawValues = { phone: string; name: string; amount: string; method: "telebirr" | "cbe"; cbeAccount: string };
type DepositConfig = { phone?: string; pending_count?: number; pending_limit?: number; minimum_amount?: number; texts?: Record<string, string>; message?: string; ok?: boolean; error?: string };

const inputClass = "h-12 rounded-xl border-white/10 bg-white/[0.045] px-4 text-sm text-white shadow-inner placeholder:text-white/25 focus-visible:border-[#FF8C00] focus-visible:ring-2 focus-visible:ring-[#FF8C00]/25";
const buttonBase = "flex min-h-12 flex-1 items-center justify-center rounded-xl px-4 text-sm font-black transition-transform active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-45";

export default function Wallet() {
  const { player, refresh } = usePlayer();
  const [language, setLanguage] = useState<PlayerLanguage>(getPlayerLanguage);
  const t = playerCopy(language);
  useEffect(() => {
    const sync = () => setLanguage(getPlayerLanguage());
    window.addEventListener("aki-bingo:preferences", sync);
    return () => window.removeEventListener("aki-bingo:preferences", sync);
  }, []);
  const balance = walletValue(player?.play_wallet);
  const [modal, setModal] = useState<"deposit" | "withdraw" | null>(null);
  const [step, setStep] = useState(1);
  const [notice, setNotice] = useState("");
  const [formError, setFormError] = useState("");
  const [busy, setBusy] = useState(false);
  const [transactions, setTransactions] = useState<Transaction[]>([]);
  const [transactionsLoading, setTransactionsLoading] = useState(true);
  const [depositConfig, setDepositConfig] = useState<DepositConfig>({});
  const [deposit, setDeposit] = useState<DepositValues>({ name: "", amount: "", transactionId: "" });
  const [withdraw, setWithdraw] = useState<WithdrawValues>({ phone: "", name: "", amount: "", method: "telebirr", cbeAccount: "" });
  const cacheAt = useRef(0);

  const loadTransactions = useCallback(async () => {
    const id = player?.user_id;
    if (!id || Date.now() - cacheAt.current < 15000) return;
    setTransactionsLoading(true);
    try {
      const [deposits, withdrawals] = await Promise.all([playerApi.deposits(id), playerApi.withdrawals(id)]);
      const all = [...deposits.map((item) => ({ ...item, type: "deposit" })), ...withdrawals.map((item) => ({ ...item, type: "withdraw" }))]
        .sort((a, b) => new Date(String(b.created_at || 0)).getTime() - new Date(String(a.created_at || 0)).getTime());
      setTransactions(all.slice(0, 8));
      cacheAt.current = Date.now();
    } catch { setTransactions([]); }
    finally { setTransactionsLoading(false); }
  }, [player?.user_id]);

  useEffect(() => { void loadTransactions(); }, [loadTransactions]);
  useEffect(() => {
    const userId = String(player?.user_id || "");
    if (!userId) return;
    return observePlayerPayments(userId, () => { cacheAt.current = 0; void loadTransactions(); });
  }, [loadTransactions, player?.user_id]);

  function openModal(kind: "deposit" | "withdraw") {
    setNotice("");
    setFormError("");
    setStep(1);
    if (kind === "withdraw") setWithdraw({ phone: player?.phone || "", name: player?.telebirr_name || "", amount: "", method: "telebirr", cbeAccount: "" });
    setModal(kind);
  }

  async function openDeposit() {
    if (!player?.user_id) { setNotice(t("openTelegramWallet")); return; }
    setBusy(true); setNotice(""); setFormError("");
    try {
      const config = await playerApi.depositConfig(player.user_id);
      setDepositConfig(config);
      if (!config.ok) { setNotice(t("depositUnavailable")); return; }
      setDeposit({ name: player.telebirr_name || "", amount: "", transactionId: "" });
      setStep(1);
      setModal("deposit");
    } catch { setNotice(t("loadDepositSettings")); }
    finally { setBusy(false); }
  }

  function nextDepositStep() {
    if (step === 1 && !deposit.name.trim()) return setFormError(t("nameRegistered"));
    if (step === 2) {
      const amount = Number(deposit.amount);
      if (!Number.isFinite(amount) || amount < (depositConfig.minimum_amount || 10)) return setFormError(`${t("minimumDeposit")}: ${depositConfig.minimum_amount || 10} ETB.`);
    }
    setFormError("");
    setStep((current) => current + 1);
  }

  async function nextWithdrawStep() {
    const amount = Number(withdraw.amount);
    if (!Number.isFinite(amount) || amount <= 0) return setFormError(t("enterWithdrawAmount"));
    if (amount > balance) return setFormError(t("excessBalance"));
    if (!withdraw.phone) return setFormError(t("phoneNotRegistered"));
    if (!player?.user_id) return setFormError(t("openTelegramWallet"));
    setBusy(true); setFormError("");
    try {
      const validation = await playerApi.validateWithdrawal(player.user_id, amount);
      if (!validation.ok) {
        const messages: Record<string, string> = {
          invalid_amount: t("validWithdrawAmount"),
          below_min: `${t("minimumWithdraw")}: ${validation.min ?? ""} ETB.`,
          insufficient: t("insufficientBalance"),
          above_max: t("exceedsMaximum"),
          no_phone: t("phoneNotRegistered"),
          no_name: t("nameRegistered"),
          pending_exists: t("pendingWithdrawal"),
          account_new: t("accountTooNew"),
          deposit_required: t("depositFirst"),
          daily_limit: t("dailyLimit"),
          cooldown: t("cooldown"),
          system_error: t("serverWithdrawalError"),
        };
        return setFormError(messages[validation.error || ""] || t("validateWithdrawal"));
      }
      setStep(2);
    } catch { setFormError(t("validateWithdrawal")); }
    finally { setBusy(false); }
  }

  async function submitDeposit() {
    const name = deposit.name.trim(); const amount = Number(deposit.amount); const transactionId = deposit.transactionId.trim();
    const minimumAmount = depositConfig.minimum_amount || 10;
    if (!name || !Number.isFinite(amount) || amount < minimumAmount || transactionId.length < 3) { setFormError(`${t("validDeposit")} (${minimumAmount} ETB).`); return; }
    setBusy(true);
    try { await playerApi.submitDeposit({ telebirr_name: name, amount, transaction_id: transactionId }); setNotice(t("depositSubmitted")); setModal(null); cacheAt.current = 0; await Promise.all([refresh(), loadTransactions()]); }
    catch { setFormError(t("submitDepositFailed")); }
    finally { setBusy(false); }
  }

  async function submitWithdrawal() {
    const amount = Number(withdraw.amount); const phone = withdraw.phone.trim(); const name = withdraw.name.trim();
    const method = withdraw.method === "cbe" ? "cbe" : "telebirr";
    const cbeAccount = withdraw.cbeAccount.replace(/[\s-]+/g, "");
    if (!Number.isFinite(amount) || amount <= 0) { setFormError(t("enterWithdrawAmount")); return; }
    if (amount > balance) { setFormError(t("excessBalance")); return; }
    if (!phone) { setFormError(t("phoneNotRegistered")); return; }
    if (!name) { setFormError(method === "cbe" ? t("cbeAccountNameRequired") : t("nameRegistered")); return; }
    if (method === "cbe" && (!/^\d{8,20}$/.test(cbeAccount))) { setFormError(t("cbeAccountNumberRequired")); return; }
    setBusy(true); const key = `withdrawal:${crypto.randomUUID?.() || `${Date.now()}-${Math.random()}`}`;
    try {
      const body = method === "cbe"
        ? { amount, phone, telebirr_name: name, payment_method: "cbe" as const, cbe_account_number: cbeAccount }
        : { amount, phone, telebirr_name: name, payment_method: "telebirr" as const };
      const response = await playerApi.createWithdrawal(body, key);
       if (response.ok === false || response.error) { const messages: Record<string, string> = { invalid_amount: t("validWithdrawAmount"), below_min: `${t("minimumWithdraw")}: ${response.min || ""} ETB.`, insufficient: t("insufficientBalance"), above_max: t("exceedsMaximum"), no_phone: t("phoneNotRegistered"), no_name: t("nameRegistered"), invalid_cbe_account: t("cbeAccountNumberRequired"), invalid_payment_method: t("paymentMethod"), pending_exists: t("pendingWithdrawal"), account_new: t("accountTooNew"), deposit_required: t("depositFirst"), daily_limit: t("dailyLimit"), cooldown: t("cooldown"), system_error: t("serverWithdrawalError") }; const errorCode = typeof response.error === "string" ? response.error : ""; throw new Error(messages[errorCode] || t("withdrawalFailed")); }
       setNotice(t("withdrawalSubmitted")); setModal(null); cacheAt.current = 0; await Promise.all([refresh(), loadTransactions()]);
     } catch { setFormError(t("submitWithdrawalFailed")); }
    finally { setBusy(false); }
  }

  return <div className="min-h-[calc(100vh-56px)] bg-[linear-gradient(180deg,#0D1117_0%,#0A1628_40%,#111827_100%)] px-4 py-4"><h2 className="mb-4 text-xl font-bold text-white">{t("walletTitle")}</h2><div className="mb-4 rounded-2xl border border-white/10 bg-[#1A1A2E]/75 p-5 text-center shadow-[0_18px_45px_rgba(0,0,0,0.2)]"><div className="mb-1 text-xs uppercase tracking-wider text-white/50">{t("walletBalance")}</div><div className="text-4xl font-black text-[#10B981]">{balance.toLocaleString()} ETB</div><p className="mt-2 text-[10px] text-white/30">{t("depositsWithdrawalsNote")}</p></div><div className="mb-6 grid grid-cols-2 gap-3"><button onClick={() => void openDeposit()} disabled={busy} className="rounded-2xl bg-gradient-to-br from-[#10B981] to-[#059669] p-4 text-center shadow-[0_8px_25px_rgba(16,185,129,0.25)] transition-transform active:scale-[0.97] disabled:opacity-50"><ArrowDownToLine className="mx-auto mb-2 h-5 w-5 text-white" /><div className="text-sm font-semibold text-white">{t("deposit")}</div><div className="mt-1 text-[10px] text-white/70">{t("addBalance")}</div></button><button onClick={() => openModal("withdraw")} disabled={busy} className="rounded-2xl bg-gradient-to-br from-[#EF4444] to-[#F97316] p-4 text-center shadow-[0_8px_25px_rgba(239,68,68,0.22)] transition-transform active:scale-[0.97] disabled:opacity-50"><ArrowUpFromLine className="mx-auto mb-2 h-5 w-5 text-white" /><div className="text-sm font-semibold text-white">{t("withdraw")}</div><div className="mt-1 text-[10px] text-white/70">{t("withdrawSubtitle")}</div></button></div>{notice && <div className="mb-4 flex items-start gap-2 rounded-xl border border-[#F59E0B]/20 bg-[#F59E0B]/10 px-3 py-2 text-xs text-[#FCD34D]" role="status"><CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />{notice}</div>}<h3 className="mb-3 text-sm font-semibold uppercase tracking-wider text-white/70">{t("recentTransactions")}</h3>{transactionsLoading ? <div className="rounded-xl border border-white/10 bg-[#1A1A2E]/70 p-4 text-center"><Loader2 className="mx-auto h-4 w-4 animate-spin text-white/30" /></div> : transactions.length ? <div className="space-y-2">{transactions.map((item, index) => <div key={item.id || index} className="flex items-center justify-between rounded-xl border border-white/10 bg-[#1A1A2E]/70 px-4 py-3"><div><p className="text-xs font-black capitalize">{item.type ? (item.type === "withdraw" ? t("withdraw") : t("deposit")) : t("transaction")}</p><p className="mt-1 text-[10px] uppercase text-white/35">{localizedTransactionStatus(item.status, t)} · {relativeDate(item.created_at)}</p>{item.reference && <p className="mt-1 text-[10px] text-white/25">{t("receipt")}: {item.reference}</p>}</div><p className={`text-sm font-black ${item.type === "withdraw" ? "text-[#FFB45C]" : "text-[#34D399]"}`}>{item.type === "withdraw" ? "−" : "+"}{etb(item.amount)}</p></div>)}</div> : <div className="rounded-xl border border-white/10 bg-[#1A1A2E]/70 p-4 text-center"><p className="text-sm text-white/30">{t("noTransactions")}</p></div>}{modal === "deposit" && <DepositModal step={step} setStep={setStep} values={deposit} setValues={setDeposit} config={depositConfig} busy={busy} error={formError} onClose={() => setModal(null)} onSubmit={() => void submitDeposit()} onNext={nextDepositStep} t={t} />}{modal === "withdraw" && <WithdrawModal step={step} setStep={setStep} values={withdraw} setValues={setWithdraw} busy={busy} balance={balance} error={formError} onClose={() => setModal(null)} onSubmit={() => void submitWithdrawal()} onNext={() => void nextWithdrawStep()} t={t} />}</div>;
}

function DepositModal({ step, setStep, values, setValues, config, busy, error, onClose, onSubmit, onNext, t }: { step: number; setStep: (step: number) => void; values: DepositValues; setValues: (value: DepositValues) => void; config: DepositConfig; busy: boolean; error: string; onClose: () => void; onSubmit: () => void; onNext: () => void; t: (key: string) => string }) {
  const back = () => setStep(Math.max(1, step - 1));
  const botText = (key: string, fallback: string) => getPlayerLanguage() === "en" ? config.texts?.[key] || fallback : fallback;
  const sendTo = botText('send_to', t("sendAmountPrompt"))
    .replace('{amount}', values.amount || 'the amount')
    .replace('{phone}', config.phone || 'the configured TeleBirr number');
  return <Modal title={t("depositFunds")} subtitle={t("depositSteps")} error={error} onClose={onClose} closeLabel={t("close")}><PendingCard count={config.pending_count} limit={config.pending_limit} t={t} />{step === 1 && <><p className="mt-3 whitespace-pre-line text-xs leading-5 text-white/55">{botText('name_prompt', t('stepName'))}</p><Field label={`1. ${t("accountName")}`} htmlFor="deposit-name"><Input id="deposit-name" value={values.name} onChange={(event) => setValues({ ...values, name: event.target.value })} placeholder={t("accountNamePlaceholder")} autoComplete="name" className={inputClass} /></Field><ModalActions cancelLabel={t("cancel")} onCancel={onClose} proceedLabel={t("continue")} onProceed={onNext} /></>}{step === 2 && <><p className="mt-3 whitespace-pre-line text-xs leading-5 text-white/55">{botText('amount_prompt', t('stepAmount'))}</p><Field label={`2. ${t("amountToSend")}`} htmlFor="deposit-amount"><MoneyInput id="deposit-amount" value={values.amount} onChange={(amount) => setValues({ ...values, amount })} min={config.minimum_amount || 10} placeholder="0.00" accent="green" /></Field><p className="mt-3 whitespace-pre-line text-xs leading-5 text-white/40">{botText('minimum_amount', `${t('minDepositText').replace('{amount}', String(config.minimum_amount || 10))}`)}</p><ModalActions cancelLabel={t("back")} onCancel={back} proceedLabel={t("showNumber")} onProceed={onNext} /></>}{step === 3 && <><div className="rounded-xl border border-[#14B8A6]/25 bg-[#14B8A6]/[0.08] p-4"><div className="text-[10px] font-black uppercase tracking-wider text-white/45">{`3. ${t("paymentInstruction")}`}</div><div className="mt-2 whitespace-pre-line text-xs leading-5 text-white/60">{sendTo}</div></div><Field label={t("receiptNumber")} htmlFor="deposit-transaction"><Input id="deposit-transaction" value={values.transactionId} onChange={(event) => setValues({ ...values, transactionId: event.target.value })} placeholder={t("receiptPlaceholder")} autoComplete="off" className={inputClass} /></Field><ModalActions cancelLabel={t("back")} onCancel={back} proceedLabel={busy ? t("submitting") : t("submitRequest")} onProceed={onSubmit} disabled={busy} tone="green" /></>}</Modal>;
}

function WithdrawModal({ step, setStep, values, setValues, busy, balance, error, onClose, onSubmit, onNext, t }: { step: number; setStep: (step: number) => void; values: WithdrawValues; setValues: (value: WithdrawValues) => void; busy: boolean; balance: number; error: string; onClose: () => void; onSubmit: () => void; onNext: () => void; t: (key: string) => string }) {
  const registered = values.phone || t("notRegistered");
  const isCbe = values.method === "cbe";
  const methodButton = (method: "telebirr" | "cbe", label: string) => <button type="button" id={`withdraw-method-${method}`} onClick={() => setValues({ ...values, method })} className={`flex-1 rounded-xl border px-3 py-2 text-xs font-black transition-colors ${values.method === method ? (method === "cbe" ? "border-sky-400/60 bg-sky-500/20 text-sky-200" : "border-[#F59E0B]/60 bg-[#F59E0B]/20 text-[#FCD34D]") : "border-white/10 bg-white/[0.03] text-white/45"}`}>{label}</button>;
  return <Modal title={t("withdrawFunds")} subtitle={t("withdrawSubtitle")} error={error} onClose={onClose} closeLabel={t("close")}>
    {step === 1 ? <>
      <div className="mb-4 rounded-xl border border-emerald-400/20 bg-emerald-500/[0.08] p-4 text-center"><div className="text-[10px] font-black uppercase tracking-wider text-white/45">{t("availableBalance")}</div><div className="mt-1 text-xl font-black text-[#34D399]">{etb(balance)}</div></div>
      <Field label={t("amountWithdraw")} htmlFor="withdraw-amount"><MoneyInput id="withdraw-amount" value={values.amount} onChange={(amount) => setValues({ ...values, amount })} min={1} max={balance} placeholder="0.00" accent="orange" /></Field>
      <p className="mt-3 text-xs leading-5 text-white/40">{t("withdrawRules")}</p>
      <ModalActions cancelLabel={t("cancel")} onCancel={onClose} proceedLabel={t("continue")} onProceed={onNext} tone="orange" />
    </> : <>
      <div className="rounded-xl border border-[#F59E0B]/25 bg-[#F59E0B]/[0.08] p-4"><div className="text-[10px] font-black uppercase tracking-wider text-white/45">{t("verifiedPhone")}</div><div className="mt-1 text-lg font-black text-[#FCD34D]">{registered}</div><p className="mt-2 text-xs leading-5 text-white/50">{t("phoneSharedNote")}</p></div>
      <div className="mt-4"><div className="mb-2 text-[10px] font-black uppercase tracking-wider text-white/45">{t("paymentMethod")}</div><div className="flex gap-2">{methodButton("telebirr", `📱 ${t("telebirrLabel")}`)}{methodButton("cbe", `🏦 ${t("cbeLabel")}`)}</div></div>
      {isCbe ? <>
        <Field label={t("cbeAccountName")} htmlFor="withdraw-cbe-name"><Input id="withdraw-cbe-name" value={values.name} onChange={(event) => setValues({ ...values, name: event.target.value })} placeholder={t("cbeAccountNamePlaceholder")} autoComplete="name" className={inputClass} /></Field>
        <Field label={t("cbeAccountNumber")} htmlFor="withdraw-cbe-account"><Input id="withdraw-cbe-account" value={values.cbeAccount} onChange={(event) => setValues({ ...values, cbeAccount: event.target.value })} placeholder={t("cbeAccountNumberPlaceholder")} inputMode="numeric" autoComplete="off" className={inputClass} /></Field>
      </> : <Field label={t("accountName")} htmlFor="withdraw-name"><Input id="withdraw-name" value={values.name} onChange={(event) => setValues({ ...values, name: event.target.value })} placeholder={t("accountNamePlaceholder")} autoComplete="name" className={inputClass} /></Field>}
      <div className="mt-3 rounded-xl bg-white/[0.04] px-3 py-2 text-xs text-white/55">{t("requestPendingNote").replace("{amount}", values.amount || "0")}</div>
      <ModalActions cancelLabel={t("back")} onCancel={() => setStep(1)} proceedLabel={busy ? t("submitting") : t("submitRequest")} onProceed={onSubmit} disabled={busy} tone="orange" />
    </>}
  </Modal>;
}

function ModalActions({ cancelLabel, onCancel, proceedLabel, onProceed, disabled = false, tone = "green" }: { cancelLabel: string; onCancel: () => void; proceedLabel: string; onProceed: () => void; disabled?: boolean; tone?: "green" | "orange" }) { return <div className="mt-5 flex gap-3"><button onClick={onCancel} className={`${buttonBase} border border-white/10 bg-white/[0.06] text-white/70`}>{cancelLabel}</button><button onClick={onProceed} disabled={disabled} className={`${buttonBase} ${tone === "green" ? "bg-gradient-to-r from-[#10B981] to-[#059669]" : "bg-gradient-to-r from-[#F97316] to-[#EF4444]"} text-white`}>{disabled && proceedLabel.includes("Submitting") ? <Loader2 className="h-4 w-4 animate-spin" /> : proceedLabel}</button></div>; }

function PendingCard({ count = 0, limit = 3, t }: { count?: number; limit?: number; t: (key: string) => string }) { return <div className="rounded-xl border border-white/10 bg-white/[0.035] p-4 text-center"><div className="text-[10px] font-black uppercase tracking-wider text-white/45">{t("pendingDeposits")}</div><div className="mt-1 text-2xl font-black text-[#34D399]">{count} <span className="text-sm text-white/35">/ {limit}</span></div><div className="mt-1 text-[10px] text-white/30">{t("keepBelowLimit")}</div></div>; }
function localizedTransactionStatus(status: string | undefined, t: (key: string) => string) { if (status === "approved") return t("approvedStatus"); if (status === "rejected") return t("rejectedStatus"); return t("pendingStatus"); }
function MoneyInput({ id, value, onChange, min, max, placeholder, accent }: { id: string; value: string; onChange: (value: string) => void; min: number; max?: number; placeholder: string; accent: "green" | "orange" }) { return <div className="relative"><Input id={id} type="number" min={min} max={max} step="0.01" value={value} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} inputMode="decimal" className={`${inputClass} pr-16 ${accent === "green" ? "focus-visible:border-[#10B981] focus-visible:ring-[#10B981]/25" : "focus-visible:border-[#FF8C00]"}`} /><span className="pointer-events-none absolute inset-y-0 right-4 flex items-center text-xs font-black text-white/35">ETB</span></div>; }
function Field({ label, htmlFor, children }: { label: string; htmlFor: string; children: React.ReactNode }) { return <label htmlFor={htmlFor} className="mt-4 block text-[10px] font-black uppercase tracking-[0.12em] text-white/50">{label}<span className="mt-1.5 block normal-case tracking-normal">{children}</span></label>; }
function Modal({ title, subtitle, error, children, onClose, closeLabel = "Close" }: { title: string; subtitle?: string; error?: string; children: React.ReactNode; onClose: () => void; closeLabel?: string }) { return <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}><DialogContent showCloseButton={false} className="max-h-[88vh] max-w-[380px] overflow-y-auto rounded-3xl border-white/10 bg-[#1A1A2E]/[0.98] p-5 text-white shadow-[0_25px_70px_rgba(0,0,0,0.55)]"><DialogHeader className="mb-1 pr-8 text-left"><DialogTitle className="text-xl font-black text-white">{title}</DialogTitle>{subtitle && <DialogDescription className="mt-1 text-xs leading-5 text-white/45">{subtitle}</DialogDescription>}</DialogHeader><button onClick={onClose} className="absolute right-4 top-4 flex h-9 w-9 items-center justify-center rounded-full border border-white/10 bg-white/[0.06] text-white/60 transition-colors hover:text-white" aria-label={closeLabel}><X className="h-4 w-4" /></button>{error && <div className="mt-3 rounded-xl border border-red-400/25 bg-red-500/10 px-3 py-2.5 text-xs leading-5 text-red-200" role="alert">{error}</div>}<div className="mt-2">{children}</div></DialogContent></Dialog>; }
