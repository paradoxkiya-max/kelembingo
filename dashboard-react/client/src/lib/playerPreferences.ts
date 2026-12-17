export const PLAYER_LANGUAGES = [
  ["en", "English", "🇬🇧"],
  ["am", "አማርኛ", "🇪🇹"],
  ["ti", "ትግርኛ", "🇪🇹"],
  ["om", "Afaan Oromoo", "🇪🇹"],
  ["so", "Soomaali", "🇪🇹"],
] as const;

export type PlayerLanguage = (typeof PLAYER_LANGUAGES)[number][0];

const copy: Record<PlayerLanguage, Record<string, string>> = {
  en: {
    game: "Game", history: "History", wallet: "Wallet", profile: "Profile", settings: "Settings",
    liveGame: "Live game", selection: "Selection", spectating: "Spectating live", roundComplete: "Round complete",
    gameId: "GAME", cartelas: "CARTELAS", bet: "BET", pool: "DERASH POOL", called: "CALLED",
    waiting: "Waiting", numberCalled: "Number called", starting: "Game starting soon · the next number will be called automatically",
    voice: "Toggle number caller", music: "Toggle music", autoMark: "Auto mark", leave: "Leave",
    spectatingMode: "Spectating mode", spectatingHelp: "You are watching this round. Join the next selecting round to play with a cartela.", cartelaNo: "CARTELA NO", syncingCard: "Syncing card",
    syncing: "Syncing card", settingsSubtitle: "Customize your Aki Bingo experience", preferences: "Preferences",
    sound: "Sound", enabled: "Enabled", muted: "Muted", nightMode: "Night mode", dark: "Dark", light: "Light",
    language: "Language", information: "Information", gameRules: "Game Rules", cardSelection: "Card selection",
    cardSelectionDesc: "Choose up to two cartelas during the live selection window. Each card uses the selected stake from your wallet.",
    gameplay: "Gameplay", gameplayDesc: "Numbers 1–75 are called live. Mark matching numbers on your cartela or use Auto mark on the game board.",
    winningPatterns: "Winning patterns", winningPatternsDesc: "Complete a horizontal row, vertical column, diagonal, or the four corners. Only the server can confirm a valid win.",
    claiming: "Claiming the prize", claimingDesc: "Press BINGO when your pattern is complete. The verified prize is shown in the winner announcement.",
    fairPlay: "Fair play", fairPlayDesc: "False claims are rejected for the round. Repeated invalid claims may restrict access.",
    chooseStake: "Choose a stake", connecting: "Connecting to the live round…", updateLanguage: "Language updated",
  },
  am: {
    game: "ጨዋታ", history: "ታሪክ", wallet: "ቦርሳ", profile: "መገለጫ", settings: "ቅንብሮች",
    liveGame: "ቀጥታ ጨዋታ", selection: "ምርጫ", spectating: "ቀጥታ እየተመለከቱ", roundComplete: "ዙሩ ተጠናቋል",
    gameId: "ጨዋታ", cartelas: "ካርዶች", bet: "ውርርድ", pool: "የድራሽ ገንዘብ", called: "የወጡ",
    waiting: "በመጠበቅ ላይ", numberCalled: "ቁጥር ወጥቷል", starting: "ጨዋታው በቅርቡ ይጀምራል · ቀጣዩ ቁጥር በራስ ሰር ይወጣል",
    voice: "የቁጥር ድምጽ", music: "ሙዚቃ", autoMark: "በራስ ሰር ምልክት", leave: "ውጣ",
    spectatingMode: "የመመልከቻ ሁነታ", spectatingHelp: "ይህን ዙር እየተመለከቱ ነው። ለመጫወት ቀጣዩን ዙር ይቀላቀሉ።", cartelaNo: "የካርድ ቁጥር", syncingCard: "ካርዱ እየተመሳሰለ ነው", syncing: "ካርዱ እየተመሳሰለ ነው",
    settingsSubtitle: "የአኪ ቢንጎ ልምድዎን ያበጁ", preferences: "ምርጫዎች", sound: "ድምጽ", enabled: "ነቅቷል", muted: "ጸጥ ብሏል", nightMode: "የሌሊት ሁነታ", dark: "ጨለማ", light: "ብርሃን", language: "ቋንቋ", information: "መረጃ", gameRules: "የጨዋታ ህጎች", cardSelection: "ካርድ መምረጥ", cardSelectionDesc: "በምርጫ ጊዜ እስከ ሁለት ካርዶችን ይምረጡ።", gameplay: "የጨዋታ ሂደት", gameplayDesc: "ከ1 እስከ 75 ያሉ ቁጥሮች በቀጥታ ይወጣሉ።", winningPatterns: "የማሸነፊያ ቅጦች", winningPatternsDesc: "ረድፍ፣ አምድ፣ ዲያጎናል ወይም አራቱን ማዕዘኖች ያጠናቅቁ።", claiming: "ሽልማት ማግኘት", claimingDesc: "ቅጹ ሲጠናቀቅ BINGO ይጫኑ።", fairPlay: "ፍትሃዊ ጨዋታ", fairPlayDesc: "የሐሰት ጥያቄዎች ውድቅ ይሆናሉ።", chooseStake: "ውርርድ ይምረጡ", connecting: "ከቀጥታ ዙሩ ጋር በመገናኘት ላይ…", updateLanguage: "ቋንቋ ተቀይሯል",
  },
  ti: { game: "ጸወታ", history: "ታሪኽ", wallet: "ቦርሳ", profile: "መገለጺ", settings: "ኣቀማምጣ", liveGame: "ቀጥታ ጸወታ", selection: "ምርጫ", spectating: "ቀጥታ እዩ ትዕዘብ", roundComplete: "ዙር ተወዲኡ", gameId: "ጸወታ", cartelas: "ካርዳት", bet: "ውርርድ", pool: "ገንዘብ", called: "ዝወጹ", waiting: "ይጽበ", numberCalled: "ቁጽሪ ወጺኡ", starting: "ጸወታ ቀልጢፉ ክጅምር እዩ", voice: "ድምጺ ቁጽሪ", music: "ሙዚቃ", autoMark: "ብርእሰ ምልክት", leave: "ውጻእ", spectatingMode: "ምርኣይ", spectatingHelp: "ነዚ ዙር ትዕዘብ ኣለኻ።", syncing: "ካርድ ይመሳሰል", settingsSubtitle: "ተመኩሮ ኣኪ ቢንጎ ኣስተካኽል", preferences: "ምርጫታት", sound: "ድምጺ", enabled: "ነቒሉ", muted: "ጠፊኡ", nightMode: "ለይቲ ሞድ", dark: "ጸልማት", light: "ብርሃን", language: "ቋንቋ", information: "ሓበሬታ", gameRules: "ሕግታት ጸወታ", cardSelection: "ምርጫ ካርድ", cardSelectionDesc: "ኣብ ግዜ ምርጫ ክሳብ ክልተ ካርዳት ምረጽ።", gameplay: "ጸወታ", gameplayDesc: "ቁጽሪታት 1–75 ብቐጥታ ይወጹ።", winningPatterns: "ቅጥዒ ዓወት", winningPatternsDesc: "መስመር፣ ዓንዲ፣ ዲያጎናል ወይ ኣርባዕተ ጥግታት ኣጠናቅቕ።", claiming: "ሽልማት", claimingDesc: "ቅጥዒ ምስ ወዳእካ BINGO ጠውቕ።", fairPlay: "ፍትሓዊ ጸወታ", fairPlayDesc: "ሓሶት ጥያቄታት ይንጸጉ።", chooseStake: "ውርርድ ምረጽ", connecting: "ምስ ቀጥታ ዙር ይራኸብ ኣሎ…", updateLanguage: "ቋንቋ ተቐይሩ" },
  om: { game: "Tapha", history: "Seenaa", wallet: "Boorsaa", profile: "Imaammata", settings: "Sajoo", liveGame: "Tapha kallattii", selection: "Filannoo", spectating: "Kallattii ilaalaa", roundComplete: "Marsaan xumurame", gameId: "TAPHA", cartelas: "KAARDII", bet: "QOODDII", pool: "KUUSAA", called: "WAAMAME", waiting: "Eegaa jira", numberCalled: "Lakkoofsi waamame", starting: "Taphaan yeroo dhiyootti jalqaba", voice: "Sagalee lakkoofsaa", music: "Muuziqaa", autoMark: "Mallattoo ofumaan", leave: "Ba'i", spectatingMode: "Haalata ilaalaa", spectatingHelp: "Marsaa kana ilaalaa jirta. Marsaa itti aanu seeni.", syncing: "Kaardiin wal-simsiifamaa jira", settingsSubtitle: "Muuxannoo Aki Bingo kee qopheessi", preferences: "Filannoowwan", sound: "Sagalee", enabled: "Hojii irra", muted: "Dhaame", nightMode: "Halkan", dark: "Dukkana", light: "Ifa", language: "Afaan", information: "Odeeffannoo", gameRules: "Seera Taphaa", cardSelection: "Filannoo kaardii", cardSelectionDesc: "Yeroo filannoo keessatti kaardii lama filadhu.", gameplay: "Taphuu", gameplayDesc: "Lakkoofsi 1–75 kallattiin waamama.", winningPatterns: "Haala mo'uu", winningPatternsDesc: "Tarree, shifirii, diagonal ykn rogafran xumuri.", claiming: "Badhaasa", claimingDesc: "Yeroo xumurtu BINGO tuqi.", fairPlay: "Tapha haqaa", fairPlayDesc: "Gaaffiin sobaa ni didama.", chooseStake: "Qooddii filadhu", connecting: "Marsaa kallattii waliin wal qunnamaa jira…", updateLanguage: "Afaan jijjiirame" },
  so: { game: "Ciyaar", history: "Taariikh", wallet: "Boorsada", profile: "Xogta", settings: "Dejinta", liveGame: "Ciyaar toos ah", selection: "Xulasho", spectating: "Daawanaya toos", roundComplete: "Wareeggu wuu dhammaaday", gameId: "CIYAAR", cartelas: "KAARAR", bet: "KUNO", pool: "ABAALMARIN", called: "LA WACAY", waiting: "Sugaya", numberCalled: "Lambarka la wacay", starting: "Ciyaartu dhawaan ayay bilaabanaysaa", voice: "Codka lambarka", music: "Muusig", autoMark: "Si otomaatig ah u calaamadee", leave: "Bax", spectatingMode: "Habka daawashada", spectatingHelp: "Wareeggan waad daawanaysaa. Ku biir wareegga xiga.", syncing: "Kaarka waa la waafajinayaa", settingsSubtitle: "Habee khibradda Aki Bingo", preferences: "Doorashooyin", sound: "Cod", enabled: "Shidan", muted: "Aamusan", nightMode: "Habka habeenka", dark: "Madow", light: "Iftiin", language: "Luuqad", information: "Macluumaad", gameRules: "Xeerarka ciyaarta", cardSelection: "Xulashada kaarka", cardSelectionDesc: "Dooro ilaa laba kaar inta lagu jiro xulashada.", gameplay: "Ciyaarta", gameplayDesc: "Lambarada 1–75 si toos ah ayaa loo wadaa.", winningPatterns: "Qaababka guusha", winningPatternsDesc: "Buuxi saf, tiir, diagonal ama afarta gees.", claiming: "Dalbashada abaalmarinta", claimingDesc: "Riix BINGO marka qaabku dhammaado.", fairPlay: "Ciyaar caddaalad ah", fairPlayDesc: "Sheegashooyinka beenta ah waa la diidaa.", chooseStake: "Dooro lacagta", connecting: "Ku xirnaanshaha wareegga tooska ah…", updateLanguage: "Luuqadda waa la beddelay" },
};

export function getPlayerLanguage(): PlayerLanguage {
  const value = typeof window === "undefined" ? "en" : window.localStorage.getItem("aki-bingo:language");
  return PLAYER_LANGUAGES.some(([code]) => code === value) ? value as PlayerLanguage : "en";
}

export function getPlayerSoundEnabled(): boolean {
  return typeof window === "undefined" || window.localStorage.getItem("aki-bingo:sound") !== "off";
}

export function translate(language: PlayerLanguage, key: string): string {
  return copy[language]?.[key] || copy.en[key] || key;
}

export function playerCopy(language: PlayerLanguage) {
  return (key: string) => translate(language, key);
}

export function setPlayerPreference(key: "aki-bingo:language" | "aki-bingo:sound", value: string) {
  window.localStorage.setItem(key, value);
  window.dispatchEvent(new CustomEvent("aki-bingo:preferences", { detail: { key, value } }));
}
