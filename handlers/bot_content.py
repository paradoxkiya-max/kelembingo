"""
Bot Content CMS — Dynamic message management
Fetches messages from Firestore 'bot_content' collection with in-memory cache.
Falls back to hardcoded defaults if Firestore is empty.
"""

import time
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

_cache = {}  # key -> (text, expiry)
_cache_ttl = 60  # seconds

# ═══════════════════════════════════════════════════════════════════
# Default messages — hardcoded fallbacks
# ═══════════════════════════════════════════════════════════════════
DEFAULTS = {
    # ── Welcome ──
    "welcome_registered": "👋 Welcome back, {name}!\n\n💰 Main Wallet: *{balance} ETB*\n🎮 Play Wallet: *{play_wallet} ETB*\n\nTap Play to start the game!",
    "welcome_new": "👋 Welcome to Aki Bingo! Choose an Option below.",
    "welcome_new_amharic": "🎮 ጨዋታውን ለመጀመር ከታች ያለውን Play የሚለውን ይጫኑ::\n(Click Play below to start the game)",
    "welcome_banner_caption": "👋 Welcome to Aki Bingo! Choose an Option below.",

    # ── Play ──
    "play_wallet_info": "💰 Your Play Wallet: *{play_wallet} ETB*\n\n🎯 Stake: *10 ETB* per cartela (max 2)\n🏆 Derash: *(Cartelas × Stake × 0.80) / Winners*\n\nTap below to open the game:",
    "play_need_start": "Please /start first.",

    # ── Register ──
    "register_already": "✅ You are already registered!\n\nName: {name}\nPhone: {phone}",
    "register_ask_contact": "📱 Tap the button below to share your contact:",
    "register_complete": "✅ Registration complete!\n\nName: {name}\nPhone: {phone}",
    "register_failed": "⚠️ I couldn't save your registration. Your account is not registered yet. Please share your contact again to retry.",

    # ── Balance ──
    "balance_info": "💰 *Account Info*\n\n👤 Name: {name}\n💳 Main wallet: {balance} ETB\n🎮 Play wallet: {play_wallet} ETB\n🪙 Bonus: {bonus} coins",

    # ── Deposit ──
    "deposit_too_many": "⚠️ You have too many pending deposits.\nWait for them to be processed.",
    "deposit_ask_name": "💰 Enter the name registered on the payment account:",
    "deposit_choose_method": "💳 Choose how you want to deposit:\nSelect a payment method below. Your payment details will be shown securely before you confirm.",
    "deposit_cbe_account_name": "Fanueal molla",
    "deposit_telebirr_account_name": "Fanueal molla",
    "deposit_cbe_account_number": "1000771335571",
    "deposit_cbe_branch": "",
    "deposit_cbe_account_type": "Business",
    "deposit_send_cbe": "🏦 *Commercial Bank of Ethiopia (CBE)*\n\nSend *{amount} ETB* to the account below:\n\n👤 Account name: *{account_name}*\n🔢 Account number:\n```\n{account_number}\n```\n🏢 Branch: {branch}\n💳 Account type: {account_type}\n\nTap the copy button on the account number above. After transferring, enter the transaction/reference number from your receipt:",
    "deposit_cbe_unconfigured": "🏦 CBE deposits are not set up yet. Please choose TeleBirr or contact support.",
    "deposit_ask_amount": "💰 Enter deposit amount (ETB):",
    "deposit_phone": "0920825100",
    "deposit_min_amount": "⚠️ Minimum deposit is 10 ETB. Enter again:",
    "deposit_invalid_number": "❌ Enter a valid number:",
    "deposit_send_to": "📱 Send {amount} ETB to this TeleBirr account:\n\n👤 Account name: *{account_name}*\n📞 Phone:\n```\n{phone}\n```\n\nAfter sending, enter the Transaction Number from your receipt:",
    "deposit_admin_offline": "⚠️ Admin is offline. Please try again later.",
    "withdraw_admin_offline": "⚠️ Admin is offline. Withdrawals are temporarily unavailable.",
    "deposit_submitted": "✅ Deposit request submitted!\n\n💵 Amount: {amount} ETB\n👤 Name: {telebirr_name}\n🔢 Transaction: {transaction_id}\n🆔 `{deposit_id}`\n\nAdmin will review and approve shortly.",
    "deposit_approved": "✅ Deposit approved!\n💰 {amount} ETB has been added to your wallet.",
    "deposit_rejected": "❌ Deposit rejected.\nPlease contact support if you need help.",
    "deposit_duplicate_txn": "❌ This transaction number was already submitted.",
    "deposit_submit_failed": "⚠️ We couldn't confirm that your deposit request was submitted. Please contact support with your transaction/reference number before trying again.",

    # ── Withdraw ──
    "withdraw_min_not_met": "❌ Minimum withdrawal is {min_withdraw} ETB.\nYour balance: {balance} ETB",
    "withdraw_deposit_required": "❌ You must deposit at least {min_deposit} ETB before you can make your first withdrawal.\n\nYour total deposits: {current_deposit} ETB",
    "withdraw_ask_amount": "🎰 *Withdraw*\n\nYour balance: *{balance} ETB*\nMinimum: {min_withdraw} ETB\n\nEnter amount:",
    "withdraw_invalid_range": "❌ Enter amount between {min_withdraw} and {balance} ETB.",
    "withdraw_invalid_number": "❌ Enter a valid number.",
    "withdraw_ask_name": "💰 Please enter your TeleBirr name\n(The name registered on your TeleBirr account):",
    "withdraw_choose_method": "💳 Choose how you want to receive your withdrawal:\nSelect TeleBirr or CBE below.",
    "withdraw_cbe_ask_name": "💰 Please enter the account holder name registered on your CBE account:",
    "withdraw_cbe_ask_account": "🏦 Enter your CBE account number (digits only):",
    "withdraw_cbe_invalid_account": "❌ Enter a valid CBE account number (8–20 digits).",
    "withdraw_submitted": "✅ Withdrawal request submitted!\n\nAmount: {amount} ETB\nPhone: {phone}\nID: `{withdrawal_id}`\n\nAdmin will process it shortly.",
    "withdraw_cbe_submitted": "✅ Withdrawal request submitted!\n\nAmount: {amount} ETB\nMethod: CBE\nAccount holder: {telebirr_name}\nCBE account: `{cbe_account_number}`\nID: `{withdrawal_id}`\n\nAdmin will process it shortly.",
    "withdraw_approved": "✅ Withdrawal approved!\n💰 {amount} ETB will be sent to your TeleBirr.",
    "withdraw_approved_cbe": "✅ Withdrawal approved!\n💰 {amount} ETB will be sent to your CBE account `{cbe_account_number}`.",
    "withdraw_rejected": "❌ Withdrawal rejected.\n💰 {amount} ETB has been refunded to your balance.",
    "withdraw_no_phone": "❌ Please register with your phone number first.\nUse /register to complete registration.",
    "withdraw_above_max": "❌ Maximum withdrawal is {max} ETB per request.",
    "withdraw_account_new": "❌ Your account is too new.\nPlease wait 24 hours after registration before withdrawing.",
    "withdraw_pending_exists": "❌ You already have a pending withdrawal.\nWait for it to be processed before requesting another.",
    "withdraw_daily_limit": "❌ Daily withdrawal limit reached.\nYou can make up to {limit} withdrawals per day. Try again tomorrow.",
    "withdraw_cooldown": "⏳ Please wait {minutes} minutes before making another withdrawal.\n(Cooldown: {hours} hours between requests)",

    # ── Transfer ──
    "transfer_no_balance": "❌ No balance to transfer.\nYour balance: {balance} ETB",
    "transfer_ask_id": "🎁 Transfer\nYour balance: {balance} ETB\n\nEnter recipient's Telegram User ID:",
    "transfer_invalid_id": "❌ Enter a valid numeric User ID.",
    "transfer_self": "❌ You cannot transfer to yourself.",
    "transfer_not_found": "❌ User not found. Check the ID and try again.",
    "transfer_ask_amount": "👤 Recipient: {name}\n💰 Enter amount to send (ETB):",
    "transfer_invalid_amount": "❌ Enter a valid number.",
    "transfer_amount_range": "❌ Enter amount between 1 and {balance} ETB.",
    "transfer_confirm": "📤 Send {amount} ETB to {name}?",
    "transfer_cancelled": "Transfer cancelled.",
    "transfer_sent": "✅ Sent {amount} ETB to {name} successfully!",
    "transfer_failed": "❌ Transfer failed. Check your balance and try again.",

    # ── Bonus ──
    "bonus_no_coins": "❌ No bonus coins to convert.",
    "bonus_convert_info": "🔄 Convert Bonus\n\nYou have: {coins} coins\nRate: {rate} coins = 1 ETB\nYou will receive: {etb} ETB in Play Wallet",
    "bonus_cancelled": "Cancelled.",
    "bonus_converted": "✅ Converted! +{etb} ETB added to your Play Wallet.",
    "bonus_convert_failed": "❌ Conversion failed. No bonus available.",

    # ── Invite ──
    "invite_link": "🔗 *Invite Friends*\n\nShare your personal link and invite your friends to play Aki Bingo:\n\n`{link}`\n\n👥 Friends invited: *{count}*\n\nTap *Share invite link* below, or copy the link and send it to your friends!",
    "referral_joined": "🎉 *New Friend Joined!*\n\n{name} just joined Aki Bingo using your invite link.\n\nKeep inviting friends to grow the game!",

    # ── Support ──
    "support_info": "🆘 Need help?\n\n👇 For any questions or feedback 👇\n\n👤 @{support_username}",

    # ── Leaderboard ──
    "leaderboard_no_games": "🏆 No games played yet. Be the first!",
    "leaderboard_title": "🏆 *Top Players*\n",

    # ── History ──
    "history_no_games": "No game history yet. Play a game first!",
    "history_title": "📋 *Your Recent Games*\n",

    # ── Stats ──
    "stats_title": "📊 *Your Stats*\n\n🎮 Games Played: {total}\n🏆 Wins: {wins}\n❌ Losses: {losses}\n📈 Win Rate: {win_rate}\n\n💳 Main Wallet: {balance} ETB\n🎮 Play Wallet: {play_wallet} ETB\n🪙 Bonus Coins: {bonus}",

    # ── Admin Notifications ──
    "admin_deposit_notification": "💵 *New Deposit Request*\n\n👤 *User:* {first_name} (@{username})\n🏦 *Payment method:* {payment_method}\n👤 *Account holder:* {telebirr_name}\n💵 *Amount:* {amount} ETB\n🔢 *Transaction/reference:* {transaction_id}\n\n🆔 `{deposit_id}`\n🕐 {timestamp}",
    "admin_withdrawal_notification": "🎰 *New Withdrawal Request*\n\n👤 {first_name} (@{username})\n💰 TeleBirr Name: {telebirr_name}\n💵 Amount: {amount} ETB\n📱 Phone: {phone}\n🆔 {withdrawal_id}\n🕐 {timestamp}",
    "admin_withdrawal_notification_cbe": "🏦 *New Withdrawal Request (CBE)*\n\n👤 {first_name} (@{username})\n👤 Account holder: {telebirr_name}\n🏦 CBE account: `{cbe_account_number}`\n💵 Amount: {amount} ETB\n📱 Phone: {phone}\n🆔 {withdrawal_id}\n🕐 {timestamp}",

    # ── Cancel ──
    "cancel": "Cancelled.",

    # ── Instruction ──
    "instruction": "📖 *How to Play Aki Bingo*\n\n1️⃣ Tap *Play 🎮* and choose your stake (10 or 20 ETB)\n2️⃣ Pick up to *2 cartelas* during the *45-second selection window*\n3️⃣ When the round starts, a new number is called every *3 seconds*\n4️⃣ Mark called numbers on your card — the center is a *free space*\n5️⃣ Complete a full *row, column, or diagonal*, then tap *BINGO* to claim the win!\n\n🏆 *Derash (Prize):* the winner takes *80%* of the total stake pool\n👥 The more players in a round, the bigger the Derash\n\n💰 *Wallets*\n• *Main Wallet* — deposit & withdraw via TeleBirr\n• *Play Wallet* — move funds here to join rounds\n\n🔗 *Invite:* share your link and invite friends to play\n📤 *Transfer:* send funds to another user by ID\n🔄 *Convert Bonus:* turn bonus coins into Play Wallet balance\n\nNeed help? Type /support anytime.",

    # ── Admin Confirmations ──
    "admin_deposit_not_found": "❌ Deposit not found.",
    "admin_already_processed": "Already {status}.",
    "admin_deposit_approved": "✅ Deposit approved\nUser: {first_name} | {amount} ETB",
    "admin_deposit_rejected": "❌ Deposit rejected\nUser: {first_name}",
    "admin_withdrawal_not_found": "❌ Withdrawal not found.",
    "admin_withdrawal_approved": "✅ Withdrawal approved\nUser: {first_name} | {amount} ETB",
    "admin_withdrawal_rejected": "❌ Withdrawal rejected\nUser: {first_name} | {amount} ETB",
    "admin_error": "❌ Error: {error}",
}

# Payment-flow translations used when a Telegram user has Amharic selected.
# These bypass English CMS values so the live payment conversation stays Amharic.
AMHARIC_DEFAULTS = {
    "welcome_registered": "👋 እንኳን ተመለሱ, {name}!\n\n💰 ዋና ቦርሳ: *{balance} ETB*\n🎮 የጨዋታ ቦርሳ: *{play_wallet} ETB*\n\nለመጫወት ከታች ይጫኑ!",
    "welcome_new": "👋 ወደ Aki Bingo እንኳን በደህና መጡ! አንድ አማራጭ ይምረጡ።",
    "welcome_banner_caption": "👋 ወደ Aki Bingo እንኳን በደህና መጡ! ከታች አንድ አማራጭ ይምረጡ።",
    "welcome_new_amharic": "🎮 ጨዋታውን ለመጀመር ከታች ያለውን Play ይጫኑ።",
    "play_wallet_info": "💰 የጨዋታ ቦርሳዎ: *{play_wallet} ETB*\n\n🎯 ውርርድ: *10 ETB* ለእያንዳንዱ ካርድ (እስከ 2)\n🏆 ድራሽ: *የዙሩ ሽልማት*\n\nጨዋታውን ለመክፈት ይጫኑ:",
    "register_ask_contact": "📱 እውቂያዎን ለማጋራት ከታች ያለውን ቁልፍ ይጫኑ፦",
    "balance_info": "💰 *የመለያ መረጃ*\n\n👤 ስም: {name}\n💳 ዋና ቦርሳ: {balance} ETB\n🎮 የጨዋታ ቦርሳ: {play_wallet} ETB\n🪙 ቦነስ: {bonus} ሳንቲሞች",
    "deposit_approved": "✅ ገቢ ማድረግ ጸድቋል! {amount} ETB ወደ ቦርሳዎ ተጨምሯል።",
    "deposit_rejected": "❌ ገቢ ማድረግ አልተቀበለም። እገዛ ከፈለጉ ድጋፍን ያግኙ።",
    "withdraw_approved": "✅ ማውጣት ጸድቋል! {amount} ETB ወደ TeleBirr ይላካል።",
    "admin_withdrawal_notification_cbe": "🏦 *አዲስ የማውጣት ጥያቄ (CBE)*\n\n👤 {first_name} (@{username})\n👤 የሂሳብ ባለቤት: {telebirr_name}\n🏦 CBE ሂሳብ: `{cbe_account_number}`\n💵 መጠን: {amount} ETB\n📱 ስልክ: {phone}\n🆔 {withdrawal_id}\n🕐 {timestamp}",
    "withdraw_rejected": "❌ ማውጣት አልተቀበለም። {amount} ETB ወደ ቀሪ ሂሳብዎ ተመልሷል።",
    "transfer_ask_id": "🎁 ገንዘብ አስተላልፍ\nቀሪ ሂሳብዎ: {balance} ETB\n\nየተቀባዩን Telegram User ID ያስገቡ፦",
    "transfer_invalid_id": "❌ ትክክለኛ የቁጥር User ID ያስገቡ።",
    "transfer_confirm": "📤 {amount} ETB ወደ {name} ይላኩ?",
    "bonus_convert_info": "🔄 ቦነስ ቀይር\n\nያለዎት: {coins} ሳንቲሞች\nመጠን: {rate} ሳንቲሞች = 1 ETB\nበጨዋታ ቦርሳ ውስጥ {etb} ETB ይቀበላሉ።",
    "history_no_games": "እስካሁን የጨዋታ ታሪክ የለም። መጀመሪያ ጨዋታ ይጫወቱ!",
    "support_info": "🆘 እገዛ ይፈልጋሉ?\n\nለጥያቄዎችና አስተያየቶች:\n👤 @{support_username}",
    "register_already": "✅ አስቀድመው ተመዝግበዋል!\n\nስም: {name}\nስልክ: {phone}",
    "register_complete": "✅ ምዝገባ ተጠናቋል!\n\nስም: {name}\nስልክ: {phone}",
    "register_failed": "⚠️ ምዝገባዎን ማስቀመጥ አልተቻለም። እባክዎ እውቂያዎን እንደገና ያጋሩ።",
    "transfer_no_balance": "❌ የሚያስተላልፉት ቀሪ ሂሳብ የለም።\nቀሪ ሂሳብዎ: {balance} ETB",
    "transfer_ask_amount": "👤 ተቀባይ: {name}\n💰 የሚላከውን መጠን (ETB) ያስገቡ:",
    "transfer_amount_range": "❌ በ1 እና {balance} ETB መካከል ያለ መጠን ያስገቡ።",
    "transfer_cancelled": "ማስተላለፉ ተሰርዟል።",
    "transfer_failed": "❌ ማስተላለፉ አልተሳካም። ቀሪ ሂሳብዎን ያረጋግጡና ይሞክሩ።",
    "transfer_sent": "✅ {amount} ETB ለ{name} በተሳካ ሁኔታ ተልኳል!",
    "transfer_invalid_amount": "❌ ትክክለኛ መጠን ያስገቡ።",
    "transfer_not_found": "❌ ተጠቃሚው አልተገኘም። ID ያረጋግጡ።",
    "transfer_self": "❌ ለራስዎ ገንዘብ ማስተላለፍ አይችሉም።",
    "bonus_no_coins": "❌ የሚቀየር የቦነስ ሳንቲም የለም።",
    "bonus_cancelled": "ተሰርዟል።",
    "bonus_converted": "✅ ተቀይሯል! {etb} ETB ወደ ጨዋታ ቦርሳዎ ተጨምሯል።",
    "bonus_convert_failed": "❌ መቀየር አልተሳካም። ቦነስ የለም።",
    "invite_link": "🔗 *ጓደኞችን ይጋብዙ*\n\nየግል ማገናኛዎን ያጋሩ: `{link}`\n\n👥 የተጋበዙ ጓደኞች: *{count}*",
    "referral_joined": "🎉 *አዲስ ጓደኛ ተቀላቅሏል!*\n\n{name} የግብዣ ማገናኛዎን ተጠቅሞ Aki Bingo ተቀላቅሏል።",
    "cancel": "ተሰርዟል።",
    "history_title": "📋 *የቅርብ ጊዜ ጨዋታዎችዎ*\n",
    "leaderboard_title": "🏆 *ከፍተኛ ተጫዋቾች*\n",
    "leaderboard_no_games": "🏆 ጨዋታ አልተጫወተም። እርስዎ ቀዳሚ ይሁኑ!",
    "stats_title": "📊 *የእርስዎ ስታቲስቲክስ*\n\n🎮 ጨዋታዎች: {total}\n🏆 ድሎች: {wins}\n❌ ሽንፈቶች: {losses}\n📈 የድል መጠን: {win_rate}\n\n💳 ዋና ቦርሳ: {balance} ETB\n🎮 የጨዋታ ቦርሳ: {play_wallet} ETB\n🪙 ቦነስ: {bonus}",
    "instruction": "📖 *አኪ ቢንጎን እንዴት መጫወት እንደሚቻል*\n\n1️⃣ ጨዋታ ይጫኑና ውርርድ ይምረጡ።\n2️⃣ በምርጫ ጊዜ እስከ 2 ካርዶችን ይምረጡ።\n3️⃣ የተጠሩ ቁጥሮችን በካርድዎ ላይ ምልክት ያድርጉ።\n4️⃣ ረድፍ ሲሞላ BINGO ይጫኑ።\n\n🏆 አሸናፊው የድራሽ ሽልማት ያገኛል።\n💰 በTeleBirr ገንዘብ ያስገቡ ወይም ያውጡ።",
    "play_need_start": "እባክዎ መጀመሪያ /start ይጫኑ።",
    "deposit_too_many": "⚠️ በጣም ብዙ ተጠባባቂ የገቢ ጥያቄዎች አሉዎት።\nእስኪሰሩ ድረስ ይጠብቁ።",
    "deposit_ask_name": "💰 በክፍያ ሂሳቡ ላይ የተመዘገበውን ስም ያስገቡ፦",
    "deposit_choose_method": "💳 የገንዘብ ማስገቢያ ዘዴ ይምረጡ፦\nከታች አንዱን ይምረጡ። የክፍያ መረጃው ከማረጋገጥዎ በፊት ይታያል።",
    "deposit_send_cbe": "🏦 *የኢትዮጵያ ንግድ ባንክ (CBE)*\n\n*{amount} ETB* ወደዚህ ሂሳብ ያስተላልፉ፦\n\n👤 የሂሳብ ስም: *{account_name}*\n🔢 የሂሳብ ቁጥር:\n```\n{account_number}\n```\n🏢 ቅርንጫፍ: {branch}\n💳 የሂሳብ አይነት: {account_type}\n\nከላይ ባለው የሂሳብ ቁጥር ላይ ያለውን የመቅዳት ቁልፍ ይጠቀሙ። ካስተላለፉ በኋላ በደረሰኙ ላይ ያለውን የግብይት ቁጥር ያስገቡ፦",
    "deposit_cbe_unconfigured": "🏦 የCBE ገንዘብ ማስገቢያ ገና አልተዘጋጀም። እባክዎ TeleBirr ይምረጡ ወይም ድጋፍን ያግኙ።",
    "deposit_ask_amount": "💰 የሚያስገቡትን መጠን በETB ያስገቡ፦",
    "deposit_send_to": "📱 {amount} ETB ወደዚህ የTeleBirr ሂሳብ ይላኩ፦\n\n👤 የሂሳብ ስም: *{account_name}*\n📞 ስልክ:\n```\n{phone}\n```\n\nከላኩ በኋላ በደረሰኝዎ ላይ ያለውን የግብይት ቁጥር ያስገቡ፦",
    "deposit_min_amount": "⚠️ ዝቅተኛው የገቢ መጠን 10 ETB ነው። እንደገና ያስገቡ፦",
    "deposit_invalid_number": "❌ ትክክለኛ ቁጥር ያስገቡ።",
    "deposit_admin_offline": "⚠️ አስተዳዳሪው ከመስመር ውጭ ነው። እባክዎ ቆይተው ይሞክሩ።",
    "deposit_submitted": "✅ የገቢ ጥያቄዎ ተልኳል!\n\n💵 መጠን፦ {amount} ETB\n👤 ስም፦ {telebirr_name}\n🔢 ግብይት፦ {transaction_id}\n🆔 `{deposit_id}`\n\nአስተዳዳሪው በቅርቡ ይመረምረዋል።",
    "deposit_duplicate_txn": "❌ ይህ የግብይት ቁጥር ከዚህ በፊት ተልኳል።",
    "deposit_submit_failed": "⚠️ የገቢ ጥያቄዎ መላኩን ማረጋገጥ አልተቻለም። እባክዎ የግብይት ቁጥሩን ለድጋፍ ይላኩ።",
    "withdraw_admin_offline": "⚠️ አስተዳዳሪው ከመስመር ውጭ ነው። ገንዘብ ማውጣት ለጊዜው አይቻልም።",
    "withdraw_min_not_met": "❌ ዝቅተኛው የማውጣት መጠን {min_withdraw} ETB ነው።\nቀሪ ሂሳብዎ፦ {balance} ETB",
    "withdraw_deposit_required": "❌ ለመጀመሪያ ጊዜ ገንዘብ ለማውጣት ቢያንስ {min_deposit} ETB ማስገባት አለብዎት።\n\nጠቅላላ ያስገቡት፦ {current_deposit} ETB",
    "withdraw_ask_amount": "🎰 *ገንዘብ አውጣት*\n\nቀሪ ሂሳብዎ፦ *{balance} ETB*\nዝቅተኛው፦ {min_withdraw} ETB\n\nየሚያወጡትን መጠን ያስገቡ፦",
    "withdraw_invalid_range": "❌ በ{min_withdraw} እና {balance} ETB መካከል ያለ መጠን ያስገቡ።",
    "withdraw_invalid_number": "❌ ትክክለኛ ቁጥር ያስገቡ።",
    "withdraw_ask_name": "💰 በTeleBirr ላይ የተመዘገበውን ስም ያስገቡ።\n(በTeleBirr መለያዎ ላይ የተመዘገበው ስም)፦",
    "withdraw_choose_method": "💳 ገንዘብዎን በየትኛው መንገድ መቀበል ይፈልጋሉ?\nከታች TeleBirr ወይም CBE ይምረጡ።",
    "withdraw_cbe_ask_name": "💰 በCBE ሂሳብዎ ላይ የተመዘገበውን የሂሳብ ባለቤት ስም ያስገቡ፦",
    "withdraw_cbe_ask_account": "🏦 የCBE ሂሳብ ቁጥርዎን ያስገቡ (ቁጥሮች ብቻ)፦",
    "withdraw_cbe_invalid_account": "❌ ትክክለኛ የCBE ሂሳብ ቁጥር ያስገቡ (8–20 ቁጥሮች)።",
    "withdraw_submitted": "✅ የማውጣት ጥያቄዎ ተልኳል!\n\nመጠን፦ {amount} ETB\nስልክ፦ {phone}\nመለያ፦ `{withdrawal_id}`\n\nአስተዳዳሪው በቅርቡ ያስኬደዋል።",
    "withdraw_cbe_submitted": "✅ የማውጣት ጥያቄዎ ተልኳል!\n\nመጠን፦ {amount} ETB\nመንገድ፦ CBE\nየሂሳብ ባለቤት፦ {telebirr_name}\nየCBE ሂሳብ፦ `{cbe_account_number}`\nመለያ፦ `{withdrawal_id}`\n\nአስተዳዳሪው በቅርቡ ያስኬደዋል።",
    "withdraw_approved_cbe": "✅ ማውጣት ጸድቋል!\n💰 {amount} ETB ወደ CBE ሂሳብዎ `{cbe_account_number}` ይላካል።",
    "withdraw_no_phone": "❌ እባክዎ መጀመሪያ በስልክ ቁጥርዎ ይመዝገቡ።\nምዝገባውን ለመጨረስ /register ይጫኑ።",
    "withdraw_above_max": "❌ በአንድ ጥያቄ ማውጣት የሚችሉት ከፍተኛው {max} ETB ነው።",
    "withdraw_account_new": "❌ መለያዎ አዲስ ነው።\nገንዘብ ከማውጣትዎ በፊት ከምዝገባ በኋላ 24 ሰዓት ይጠብቁ።",
    "withdraw_pending_exists": "❌ ቀድሞውኑ ተጠባባቂ የማውጣት ጥያቄ አለዎት።\nሌላ ጥያቄ ከማቅረብዎ በፊት እስኪሰራ ይጠብቁ።",
    "withdraw_daily_limit": "❌ የዕለት የማውጣት ገደብ ደርሷል።\nበቀን እስከ {limit} ጊዜ ማውጣት ይችላሉ። ነገ እንደገና ይሞክሩ።",
    "withdraw_cooldown": "⏳ ሌላ ገንዘብ ከማውጣትዎ በፊት {minutes} ደቂቃ ይጠብቁ።\n(በጥያቄዎች መካከል {hours} ሰዓት የመጠበቂያ ጊዜ አለ)።",
}

# Player conversation fallback copy. CMS entries (key__locale) override these,
# while this map ensures every player sees their selected language out of the box.
LOCALE_DEFAULTS = {
    "om": {
        "welcome_registered": "👋 Baga deebitee, {name}!\n\n💰 Boorsaa ijoo: *{balance} ETB*\n🎮 Boorsaa taphaa: *{play_wallet} ETB*\n\nTaphachuuf Tapha tuqi!",
        "welcome_new": "👋 Baga gara Aki Bingo dhuftan! Filannoo tokko filadhaa.",
        "welcome_banner_caption": "👋 Baga gara Aki Bingo dhuftan! Filannoo armaan gadii keessaa tokko filadhaa.",
        "welcome_new_amharic": "🎮 Taphicha jalqabuuf Tapha armaan gadii tuqi.",
        "play_wallet_info": "💰 Boorsaa taphaa kee: *{play_wallet} ETB*\n\n🎯 Qooddii: *10 ETB* kaardii tokkoof (hanga 2)\n🏆 Derash: *badhaasa marsaa*\n\nTapha banuuf asitti tuqi:",
        "play_need_start": "Maaloo jalqaba /start tuqi.",
        "register_already": "✅ Duraan galmoofteetta!\n\nMaqaa: {name}\nBilbila: {phone}",
        "register_ask_contact": "📱 Quunnamtii kee qooduuf barruu armaan gadii tuqi:",
        "register_complete": "✅ Galmeen xumurame!\n\nMaqaa: {name}\nBilbila: {phone}",
        "register_failed": "⚠️ Galmee kee olkaa'uun hin danda'amne. Maaloo quunnamtii kee irra deebi'ii qoodi.",
        "balance_info": "💰 *Odeeffannoo herregaa*\n\n👤 Maqaa: {name}\n💳 Boorsaa ijoo: {balance} ETB\n🎮 Boorsaa taphaa: {play_wallet} ETB\n🪙 Boonasa: saantima {bonus}",
        "deposit_ask_name": "💰 Maqaa herrega kaffaltii irratti galmaa'e galchi:",
        "deposit_choose_method": "💳 Akkaataa itti maallaqa galchitu filadhu:",
        "deposit_send_cbe": "🏦 *Baankii Daldalaa Itoophiyaa (CBE)*\n\n*{amount} ETB* gara herrega kanaatti ergi:\n\n👤 Maqaa herregaa: *{account_name}*\n🔢 Lakkoofsa herregaa:\n```\n{account_number}\n```\n🏢 Damee: {branch}\n💳 Gosa herregaa: {account_type}\n\nButton waraabuu lakkoofsa herregaa armaan olii irra jiru tuqi. Erga kaffaltee booda lakkoofsa ragaa daddabarsaa galchi:",
        "deposit_cbe_unconfigured": "🏦 Kaffaltiin CBE ammaaf hin qophoofne. Maaloo TeleBirr filadhu ykn deeggarsa qunnami.",
        "deposit_ask_amount": "💰 Baay'ina galchuu (ETB) galchi:",
        "deposit_too_many": "⚠️ Gaaffiin galchuu eeggataa baay'ee qabda.\nHanga isaan ilaalamanitti eegi.",
        "deposit_send_to": "📱 {amount} ETB gara herrega TeleBirr kanaatti ergi:\n\n👤 Maqaa herregaa: *{account_name}*\n📞 Bilbila:\n```\n{phone}\n```\n\nErga ergee booda lakkoofsa daddabarsa ragaa irraa galchi:",
        "withdraw_ask_amount": "🎰 *Maallaqa baasi*\n\nBoorsaa kee: *{balance} ETB*\nXiqqaan: {min_withdraw} ETB\n\nBaay'ina baasuu galchi:",
        "withdraw_invalid_number": "❌ Lakkoofsa sirrii galchi.",
        "withdraw_invalid_range": "❌ Baay'ina {min_withdraw} hanga {balance} ETB galchi.",
        "withdraw_min_not_met": "❌ Baasuun xiqqaan {min_withdraw} ETB dha.\nBaay'ina kee: {balance} ETB",
        "withdraw_deposit_required": "❌ Baasuu jalqabaa dura {min_deposit} ETB yoo xiqqaate galchuu qabda.\n\nGalchite: {current_deposit} ETB",
        "withdraw_above_max": "❌ Gaaffii tokko keessatti {max} ETB ol baasuu hin dandeessu.",
        "withdraw_account_new": "❌ Herregni kee haaraa dha. Baasuu dura erga galmooftee sa'aatii 24 eegi.",
        "withdraw_pending_exists": "❌ Gaaffiin baasuu kee tokko eeggataa jira. Hanga ilaalamutti eegi.",
        "withdraw_daily_limit": "❌ Daangaa baasuu guyyaa geesseetta. Guyyaatti {limit} yeroo qofa gaafadhu.",
        "withdraw_cooldown": "⏳ Baasuu biraa dura daqiiqaa {minutes} eegi. (Eeggannoo: sa'aatii {hours})",
        "withdraw_submitted": "✅ Gaaffiin baasuu ergameera!\n\nBaay'ina: {amount} ETB\nBilbila: {phone}\nID: `{withdrawal_id}`\n\nBulchaan ni ilaala.",
        "withdraw_choose_method": "💳 Maallaqa baasuu akkamitti fudhachuu barbaadda?\nArmaan gadii TeleBirr ykn CBE filadhu.",
        "withdraw_cbe_ask_name": "💰 Maqaa abbaa herrega CBE irratti galmaa'e galchi:",
        "withdraw_cbe_ask_account": "🏦 Lakkoofsa herrega CBE kee galchi (lakkoofsota qofa):",
        "withdraw_cbe_invalid_account": "❌ Lakkoofsa herrega CBE sirrii galchi (lakkoofsa 8–20).",
        "withdraw_cbe_submitted": "✅ Gaaffiin baasuu ergameera!\n\nBaay'ina: {amount} ETB\nMala: CBE\nAbbaa herregaa: {telebirr_name}\nHerrega CBE: `{cbe_account_number}`\nID: `{withdrawal_id}`\n\nBulchaan ni ilaala.",
        "withdraw_approved_cbe": "✅ Baasiin mirkanaa'eera!\n💰 {amount} ETB gara herrega CBE kee `{cbe_account_number}` ergama.",
        "admin_withdrawal_notification_cbe": "🏦 *Gaaffii Baasuu Haaraa (CBE)*\n\n👤 {first_name} (@{username})\n👤 Abbaa herregaa: {telebirr_name}\n🏦 Herrega CBE: `{cbe_account_number}`\n💵 Baay'ina: {amount} ETB\n📱 Bilbila: {phone}\n🆔 {withdrawal_id}\n🕐 {timestamp}",
        "deposit_min_amount": "⚠️ Galchuun xiqqaan 10 ETB dha. Irra deebi'ii galchi:",
        "deposit_invalid_number": "❌ Lakkoofsa sirrii galchi:",
        "deposit_duplicate_txn": "❌ Lakkoofsi daddabarsa kun duraan galmaa'eera.",
        "deposit_submit_failed": "⚠️ Gaaffiin galchuu kee erguun isaa mirkanaa'uu hin dandeenye. Maaloo lakkoofsa daddabarsa kee deeggarsaaf ergi.",
        "deposit_admin_offline": "⚠️ Bulchaan yeroo ammaa hin jiru. Boodarra irra deebi'ii yaali.",
        "deposit_submitted": "✅ Gaaffiin galchuu ergameera!\n\n💵 Baay'ina: {amount} ETB\n👤 Maqaa: {telebirr_name}\n🔢 Daddabarsa: {transaction_id}\n🆔 `{deposit_id}`\n\nBulchaan ni ilaala.",
        "deposit_approved": "✅ Galchuun mirkanaa'eera! {amount} ETB boorsaa kee keessatti dabalame.",
        "deposit_rejected": "❌ Galchuun hin fudhatamne. Gargaarsaaf support qunnami.",
        "withdraw_approved": "✅ Baasiin mirkanaa'eera! {amount} ETB gara TeleBirr kee ni ergama.",
        "withdraw_rejected": "❌ Baasiin hin fudhatamne. {amount} ETB gara boorsaa kee deebifameera.",
        "withdraw_admin_offline": "⚠️ Bulchaan hin jiru. Baasiin yeroo ammaa hin hojjetu.",
        "withdraw_ask_name": "💰 Maqaa herrega TeleBirr irratti galmaa'e galchi:",
        "withdraw_no_phone": "❌ Dura lakkoofsa bilbila keetiin galmaa'i. Galmee xumuruuf /register tuqi.",
        "transfer_ask_id": "🎁 Maallaqa dabarsi\nBoorsaa kee: {balance} ETB\n\nID Telegram nama fudhatu galchi:",
        "transfer_invalid_id": "❌ ID Telegram lakkoofsa sirrii galchi.",
        "transfer_self": "❌ Ofuma keetti maallaqa dabarsuu hin dandeessu.",
        "transfer_not_found": "❌ Fayyadamaan hin argamne. ID mirkaneessi.",
        "transfer_ask_amount": "👤 Nama fudhatu: {name}\n💰 Baay'ina ergamu (ETB) galchi:",
        "transfer_invalid_amount": "❌ Baay'ina sirrii galchi.",
        "transfer_amount_range": "❌ Baay'ina 1 hanga {balance} ETB galchi.",
        "transfer_confirm": "📤 {amount} ETB gara {name}tti ergaa?",
        "transfer_cancelled": "Daddabarsi haqame.",
        "transfer_sent": "✅ {amount} ETB gara {name}tti milkaa'inaan ergiteetta!",
        "transfer_failed": "❌ Daddabarsi hin milkoofne. Maallaqa kee ilaaliitii irra deebi'i.",
        "bonus_no_coins": "❌ Saantimni boonasa jijjiiramu hin jiru.",
        "bonus_convert_info": "🔄 Boonasa jijjiiri\n\nSaantima: {coins}\nSadarkaa: {rate} saantima = 1 ETB\nBoorsaa taphaa keessatti {etb} ETB argatta.",
        "bonus_cancelled": "Jijjiiruun haqame.",
        "bonus_converted": "✅ Jijjiirame! {etb} ETB boorsaa taphaa kee keessatti dabalame.",
        "bonus_convert_failed": "❌ Jijjiiruun hin milkoofne. Boonasni hin jiru.",
        "history_title": "📋 *Taphoota dhiheenya taphatte*\n",
        "stats_title": "📊 *Lakkoofsa kee*\n\n🎮 Taphoota: {total}\n🏆 Mo'annoowwan: {wins}\n❌ Mo'amuun: {losses}\n📈 Sadarkaa mo'achuu: {win_rate}\n\n💳 Boorsaa ijoo: {balance} ETB\n🎮 Boorsaa taphaa: {play_wallet} ETB\n🪙 Boonasa: {bonus}",
        "transfer_no_balance": "❌ Maallaqa dabarsuu hin qabdu.\nBoorsaa kee: {balance} ETB",
        "referral_joined": "🎉 *Hiriyyaan haaraan makame!*\n\n{name} linkii affeerraa kee fayyadamuun Aki Bingo makame.",
        "instruction": "📖 *Akkaataa Aki Bingo taphatan*\n\n1️⃣ Tapha tuqiitii qooddii filadhu.\n2️⃣ Yeroo filannoo kaardii hanga 2 filadhu.\n3️⃣ Lakkoofsota waamaman kaardii irratti mallattoo godhi.\n4️⃣ Sarara guutuu xumuriitii BINGO tuqi.\n\n🏆 Mo'ataan badhaasa Derash argata.\n💰 Maallaqa galchuu fi baasuu TeleBirr fayyadami.",
        "leaderboard_no_games": "🏆 Hanga ammaatti tapha hin taphanne. Ati isa jalqabaa ta'i!",
        "leaderboard_title": "🏆 *Taphattoota ciccimoo*\n",
        "invite_link": "🔗 *Hiriyoota affeeri*\n\nLinkii kee qoodi: `{link}`\n\n👥 Hiriyoota affeeraman: *{count}*",
        "support_info": "🆘 Gargaarsa barbaaddaa?\n\nGaaffii ykn yaadaaf:\n👤 @{support_username}",
        "history_no_games": "Seenaa taphaa hin jiru. Dura tapha taphadhu!",
        "cancel": "Dhiifame.",
    },
    "so": {
        "welcome_registered": "👋 Soo noqo, {name}!\n\n💰 Boorsada weyn: *{balance} ETB*\n🎮 Boorsada ciyaarta: *{play_wallet} ETB*\n\nTaabo Ciyaar si aad u bilowdo!",
        "welcome_new": "👋 Ku soo dhawoow Aki Bingo! Dooro ikhtiyaar.",
        "welcome_banner_caption": "👋 Ku soo dhawoow Aki Bingo! Dooro mid ka mid ah xulashooyinka hoose.",
        "welcome_new_amharic": "🎮 Taabo Ciyaar hoose si aad ciyaarta u bilowdo.",
        "play_wallet_info": "💰 Boorsada ciyaarta: *{play_wallet} ETB*\n\n🎯 Kuno: *10 ETB* kaar kasta (ugu badnaan 2)\n🏆 Derash: *abaalmarinta wareegga*\n\nTaabo si aad ciyaarta u furto:",
        "play_need_start": "Fadlan marka hore taabo /start.",
        "register_already": "✅ Hore ayaad isu diiwaangelisay!\n\nMagac: {name}\nTelefoon: {phone}",
        "register_ask_contact": "📱 Taabo badhanka hoose si aad ula wadaagto xiriirkaaga:",
        "register_complete": "✅ Diiwaangelintu way dhammaatay!\n\nMagac: {name}\nTelefoon: {phone}",
        "register_failed": "⚠️ Diiwaangelinta lama kaydin karin. Fadlan mar kale la wadaag xiriirkaaga.",
        "balance_info": "💰 *Xogta akoonka*\n\n👤 Magac: {name}\n💳 Boorsada weyn: {balance} ETB\n🎮 Boorsada ciyaarta: {play_wallet} ETB\n🪙 Gunno: {bonus} qadaadiic",
        "deposit_ask_name": "💰 Geli magaca ku diiwaangashan akoonka lacag-bixinta:",
        "deposit_choose_method": "💳 Dooro habka aad lacagta ku shubanayso:",
        "deposit_send_cbe": "🏦 *Bangiga Ganacsiga Itoobiya (CBE)*\n\nU dir *{amount} ETB* akoonkan:\n\n👤 Magaca akoonka: *{account_name}*\n🔢 Lambarka akoonka:\n```\n{account_number}\n```\n🏢 Laanta: {branch}\n💳 Nooca akoonka: {account_type}\n\nTaabo badhanka nuqulka ee lambarka akoonka ee kor ku yaal. Markaad wareejiso, geli lambarka tixraaca ee rasiidka:",
        "deposit_cbe_unconfigured": "🏦 Dhigista CBE weli lama dejin. Fadlan dooro TeleBirr ama la xiriir taageerada.",
        "deposit_ask_amount": "💰 Geli lacagta dhigista (ETB):",
        "deposit_too_many": "⚠️ Waxaad leedahay codsiyo dhigista oo sugaya oo badan.\nSug inta dib loo eegayo.",
        "deposit_send_to": "📱 {amount} ETB u dir akoonkan TeleBirr:\n\n👤 Magaca akoonka: *{account_name}*\n📞 Telefoon:\n```\n{phone}\n```\n\nMarkaad dirto, geli lambarka macaamilka ee rasiidka:",
        "withdraw_ask_amount": "🎰 *La bax lacag*\n\nBoorsadaada: *{balance} ETB*\nUgu yaraan: {min_withdraw} ETB\n\nGeli lacagta bixitaanka:",
        "withdraw_invalid_number": "❌ Geli lambar sax ah.",
        "withdraw_invalid_range": "❌ Geli lacag u dhexaysa {min_withdraw} iyo {balance} ETB.",
        "withdraw_min_not_met": "❌ Bixitaanka ugu yar waa {min_withdraw} ETB.\nHadhaagaaga: {balance} ETB",
        "withdraw_deposit_required": "❌ Waa inaad dhigataa ugu yaraan {min_deposit} ETB ka hor bixitaanka koowaad.\n\nWadarta aad dhigtay: {current_deposit} ETB",
        "withdraw_above_max": "❌ Ugu badnaan {max} ETB ayaad hal mar la bixi kartaa.",
        "withdraw_account_new": "❌ Akoonkaagu waa cusub yahay. Sug 24 saacadood kadib diiwaangelinta ka hor bixitaan.",
        "withdraw_pending_exists": "❌ Waxaad leedahay codsi bixitaan oo sugaya. Sug inta la farsamaynayo.",
        "withdraw_daily_limit": "❌ Waxaad gaartay xadka bixitaanka maalinlaha ah ee {limit}. Mar kale isku day berri.",
        "withdraw_cooldown": "⏳ Sug {minutes} daqiiqo ka hor bixitaan kale. (Sugitaanku waa {hours} saacadood.)",
        "withdraw_submitted": "✅ Codsiga bixitaanka waa la diray!\n\nLacag: {amount} ETB\nTelefoon: {phone}\nID: `{withdrawal_id}`\n\nMaamuluhu wuu farsamayn doonaa.",
        "withdraw_choose_method": "💳 Dooro sida aad lacagta bixitaanka u helayso:\nHoos ka dooro TeleBirr ama CBE.",
        "withdraw_cbe_ask_name": "💰 Geli magaca milkiilaha akoonka ku diiwaangashan akoonka CBE:",
        "withdraw_cbe_ask_account": "🏦 Geli lambarka akoonkaaga CBE (lambarro kaliya):",
        "withdraw_cbe_invalid_account": "❌ Geli lambar akoon CBE sax ah (8–20 lambar).",
        "withdraw_cbe_submitted": "✅ Codsiga bixitaanka waa la diray!\n\nLacag: {amount} ETB\nHabka: CBE\nMilkiilaha akoonka: {telebirr_name}\nAkoonka CBE: `{cbe_account_number}`\nID: `{withdrawal_id}`\n\nMaamuluhu wuu farsamayn doonaa.",
        "withdraw_approved_cbe": "✅ Bixitaanka waa la ansixiyay!\n💰 {amount} ETB waxaa laguugu diri doonaa akoonkaaga CBE `{cbe_account_number}`.",
        "admin_withdrawal_notification_cbe": "🏦 *Codsiga Bixitaanka Cusub (CBE)*\n\n👤 {first_name} (@{username})\n👤 Milkiilaha akoonka: {telebirr_name}\n🏦 Akoonka CBE: `{cbe_account_number}`\n💵 Lacag: {amount} ETB\n📱 Telefoon: {phone}\n🆔 {withdrawal_id}\n🕐 {timestamp}",
        "deposit_min_amount": "⚠️ Lacagta ugu yar ee dhigistu waa 10 ETB. Mar kale geli:",
        "deposit_invalid_number": "❌ Geli lambar sax ah:",
        "deposit_duplicate_txn": "❌ Lambarkan macaamilka hore ayaa loo gudbiyay.",
        "deposit_submit_failed": "⚠️ Lama xaqiijin karin in codsiga dhigista la diray. Fadlan taageerada la wadaag lambarka tixraaca.",
        "deposit_admin_offline": "⚠️ Maamuluhu hadda ma joogo. Mar dambe isku day.",
        "deposit_submitted": "✅ Codsiga dhigista waa la diray!\n\n💵 Lacag: {amount} ETB\n👤 Magac: {telebirr_name}\n🔢 Macaamil: {transaction_id}\n🆔 `{deposit_id}`\n\nMaamuluhu wuu eegi doonaa.",
        "deposit_approved": "✅ Dhigista waa la ansixiyay! {amount} ETB ayaa lagu daray boorsadaada.",
        "deposit_rejected": "❌ Dhigista waa la diiday. Caawimaad kala xiriir taageerada.",
        "withdraw_approved": "✅ Bixitaanka waa la ansixiyay! {amount} ETB ayaa laguugu diri doonaa TeleBirr.",
        "withdraw_rejected": "❌ Bixitaanka waa la diiday. {amount} ETB ayaa laguugu celiyay boorsada.",
        "withdraw_admin_offline": "⚠️ Maamuluhu hadda ma joogo. Bixitaanku si ku-meel-gaar ah ayuu u xiran yahay.",
        "withdraw_ask_name": "💰 Geli magaca ka diiwaangashan akoonka TeleBirr:",
        "withdraw_no_phone": "❌ Marka hore ku diiwaangeli lambarka telefoonkaaga. Taabo /register si aad u dhammaystirto.",
        "transfer_ask_id": "🎁 Lacag dir\nHadhaagaaga: {balance} ETB\n\nGeli aqoonsiga Telegram-ka qofka qaadanaya:",
        "transfer_invalid_id": "❌ Geli aqoonsi Telegram oo tiro sax ah ah.",
        "transfer_self": "❌ Naftaada lacag uma diri kartid.",
        "transfer_not_found": "❌ Isticmaalaha lama helin. Hubi aqoonsiga.",
        "transfer_ask_amount": "👤 Qofka qaadanaya: {name}\n💰 Geli lacagta la dirayo (ETB):",
        "transfer_invalid_amount": "❌ Geli lacag sax ah.",
        "transfer_amount_range": "❌ Geli lacag u dhexaysa 1 iyo {balance} ETB.",
        "transfer_confirm": "📤 U dir {amount} ETB {name}?",
        "transfer_cancelled": "Diristii waa la joojiyay.",
        "transfer_sent": "✅ Waxaad {amount} ETB si guul leh ugu dirtay {name}!",
        "transfer_failed": "❌ Diristu way fashilantay. Hubi hadhaagaaga oo mar kale isku day.",
        "bonus_no_coins": "❌ Ma jiraan qadaadiic gunno ah oo la beddeli karo.",
        "bonus_convert_info": "🔄 Beddel gunnada\n\nWaxaad haysataa: {coins} qadaadiic\nHeerka: {rate} qadaadiic = 1 ETB\nWaxaad boorsada ciyaarta ku helaysaa {etb} ETB.",
        "bonus_cancelled": "Waa la joojiyay.",
        "bonus_converted": "✅ Waa la beddelay! {etb} ETB ayaa lagu daray boorsada ciyaarta.",
        "bonus_convert_failed": "❌ Beddeliddu way fashilantay. Gunno ma jirto.",
        "history_title": "📋 *Ciyaarihii ugu dambeeyay*\n",
        "stats_title": "📊 *Tirakoobkaaga*\n\n🎮 Ciyaaro: {total}\n🏆 Guulo: {wins}\n❌ Guuldarrooyin: {losses}\n📈 Heerka guusha: {win_rate}\n\n💳 Boorsada weyn: {balance} ETB\n🎮 Boorsada ciyaarta: {play_wallet} ETB\n🪙 Gunno: {bonus}",
        "transfer_no_balance": "❌ Ma lihid lacag aad dirto.\nHadhaagaaga: {balance} ETB",
        "referral_joined": "🎉 *Saaxiib cusub ayaa ku soo biiray!*\n\n{name} wuxuu Aki Bingo ku soo galay xiriirkaaga casuumaadda.",
        "instruction": "📖 *Sida loo ciyaaro Aki Bingo*\n\n1️⃣ Taabo Ciyaar oo dooro lacagta.\n2️⃣ Dooro ilaa 2 kaar inta xulashadu socoto.\n3️⃣ Calaamadee lambarrada la waco.\n4️⃣ Buuxi saf oo taabo BINGO si aad u sheegato guusha.\n\n🏆 Guuleystuhu wuxuu helayaa abaalmarinta Derash.\n💰 TeleBirr ku dhig ama kala bax lacag.",
        "leaderboard_no_games": "🏆 Weli ciyaaro lama ciyaarin. Adigu noqo qofka ugu horreeya!",
        "leaderboard_title": "🏆 *Ciyaartoyda ugu sarreeya*\n",
        "invite_link": "🔗 *Casuun saaxiibbo*\n\nLa wadaag xiriirkaaga: `{link}`\n\n👥 Saaxiibbada la casuumay: *{count}*",
        "support_info": "🆘 Caawin ma u baahan tahay?\n\nSu'aalo ama talo:\n👤 @{support_username}",
        "history_no_games": "Taariikh ciyaar ma jirto. Marka hore ciyaar!",
        "cancel": "Waa la joojiyay.",
    },
    "ti": {
        "welcome_registered": "👋 እንደገና ብደሓን ምጻእ, {name}!\n\n💰 ቀንዲ ቦርሳ: *{balance} ETB*\n🎮 ቦርሳ ጸወታ: *{play_wallet} ETB*\n\nንምጅማር ጸወታ ጠውቕ!",
        "welcome_new": "👋 ናብ Aki Bingo ብደሓን ምጻእ! ሓደ ኣማራጺ ምረጽ።",
        "welcome_banner_caption": "👋 ናብ Aki Bingo ብደሓን ምጻእኩም! ካብ ታሕቲ ሓደ ምርጫ ምረጹ።",
        "welcome_new_amharic": "🎮 ጸወታ ንምጅማር ኣብ ታሕቲ ዘሎ ጸወታ ጠውቕ።",
        "play_wallet_info": "💰 ቦርሳ ጸወታኻ: *{play_wallet} ETB*\n\n🎯 ውርርድ: *10 ETB* ንሓደ ካርድ (ክሳብ 2)\n🏆 ድራሽ: *ሽልማት ዙር*\n\nንምኽፋት ጸወታ ኣብዚ ጠውቕ:",
        "play_need_start": "በጃኻ መጀመርታ /start ጠውቕ።",
        "register_already": "✅ ድሮ ተመዝጊብካ ኣለኻ!\n\nስም: {name}\nስልኪ: {phone}",
        "register_ask_contact": "📱 ርክብካ ንምክፋል ኣብ ታሕቲ ዘሎ ቁልፊ ጠውቕ:",
        "register_complete": "✅ ምዝገባ ተዛዚሙ!\n\nስም: {name}\nስልኪ: {phone}",
        "register_failed": "⚠️ ምዝገባኻ ምቕማጥ ኣይተኻእለን። በጃኻ ርክብካ እንደገና ኣካፍል።",
        "balance_info": "💰 *ሓበሬታ ሕሳብ*\n\n👤 ስም: {name}\n💳 ቀንዲ ቦርሳ: {balance} ETB\n🎮 ቦርሳ ጸወታ: {play_wallet} ETB\n🪙 ቦነስ: {bonus} ሳንቲም",
        "deposit_ask_name": "💰 ኣብ ሕሳብ ክፍሊት ዝተመዝገበ ስም ኣእቱ:",
        "deposit_choose_method": "💳 ናይ ገንዘብ ምእታው መገዲ ምረጽ:",
        "deposit_send_cbe": "🏦 *ባንኪ ንግዲ ኢትዮጵያ (CBE)*\n\n*{amount} ETB* ናብዚ ሕሳብ ስደድ:\n\n👤 ስም ሕሳብ: *{account_name}*\n🔢 ቁጽሪ ሕሳብ:\n```\n{account_number}\n```\n🏢 ጨንፈር: {branch}\n💳 ዓይነት ሕሳብ: {account_type}\n\nኣብ ልዕሊ ዘሎ ቁጽሪ ሕሳብ ዘሎ ቁልፊ ቅዳሕ ጠውቕ። ድሕሪ ምስዳድ ካብ ደረሰኝኻ ቁጽሪ መወከሲ ኣእቱ:",
        "deposit_cbe_unconfigured": "🏦 ናይ CBE ምእታው ገንዘብ ገና ኣይተዳለወን። TeleBirr ምረጽ ወይ ሓገዝ ርኸብ።",
        "deposit_ask_amount": "💰 መጠን ምእታው (ETB) ኣእቱ:",
        "deposit_too_many": "⚠️ ብዙሓት ተጸባዪ ሕቶታት ምእታው ገንዘብ ኣለዉኻ።\nክሳብ ዝግምገሙ ተጸበ።",
        "deposit_send_to": "📱 {amount} ETB ናብዚ ሕሳብ TeleBirr ስደድ:\n\n👤 ስም ሕሳብ: *{account_name}*\n📞 ስልኪ:\n```\n{phone}\n```\n\nምስ ሰደድካ ካብ ደረሰኝካ ቁጽሪ ምንቅስቓስ ኣእቱ:",
        "withdraw_ask_amount": "🎰 *ገንዘብ ኣውጽእ*\n\nቦርሳኻ: *{balance} ETB*\nዝተሓተ: {min_withdraw} ETB\n\nዝተውጽእ መጠን ኣእቱ:",
        "withdraw_invalid_number": "❌ ቅኑዕ ቁጽሪ ኣእቱ።",
        "withdraw_invalid_range": "❌ ካብ {min_withdraw} ክሳብ {balance} ETB ዘሎ መጠን ኣእቱ።",
        "withdraw_min_not_met": "❌ ዝተሓተ ምውጻእ {min_withdraw} ETB እዩ።\nሚዛንካ: {balance} ETB",
        "withdraw_deposit_required": "❌ ቅድሚ መጀመርታ ምውጻእ {min_deposit} ETB እንተወሓደ ኣእቱ።\n\nጠቕላላ ዘእተኻዮ: {current_deposit} ETB",
        "withdraw_above_max": "❌ ኣብ ሓደ ሕቶ {max} ETB ካብ ምውጻእ ኣይትሓልፍ።",
        "withdraw_account_new": "❌ ሕሳብካ ሓድሽ እዩ። ቅድሚ ምውጻእ ድሕሪ ምዝገባ 24 ሰዓት ተጸበ።",
        "withdraw_pending_exists": "❌ ተጸባዪ ሕቶ ምውጻእ ኣለካ። ክሳብ ዝስራሕ ተጸበ።",
        "withdraw_daily_limit": "❌ ናይ መዓልቲ ወሰን ምውጻእ {limit} በጺሕካ። ጽባሕ እንደገና ፈትን።",
        "withdraw_cooldown": "⏳ ቅድሚ ካልእ ምውጻእ {minutes} ደቒቕ ተጸበ። (ናይ ምጽባይ ግዜ {hours} ሰዓት እዩ.)",
        "withdraw_submitted": "✅ ሕቶ ምውጻእ ተላኢኹ!\n\nመጠን: {amount} ETB\nስልኪ: {phone}\nID: `{withdrawal_id}`\n\nኣመሓዳሪ ክሰርሖ እዩ።",
        "withdraw_choose_method": "💳 ገንዘብካ ብኸመይ ክትቕበሎ ትደሊ?\nኣብ ታሕቲ TeleBirr ወይ CBE ምረጽ።",
        "withdraw_cbe_ask_name": "💰 ኣብ ሕሳብ CBE ዝተመዝገበ ስም ባዕለ ሕሳብ ኣእቱ፦",
        "withdraw_cbe_ask_account": "🏦 ቁጽሪ ሕሳብ CBE ኣእቱ (ቁጽርታት ጥራይ)፦",
        "withdraw_cbe_invalid_account": "❌ ቅኑዕ ቁጽሪ ሕሳብ CBE ኣእቱ (8–20 ቁጽርታት)።",
        "withdraw_cbe_submitted": "✅ ሕቶ ምውጻእ ተላኢኹ!\n\nመጠን: {amount} ETB\nመገዲ: CBE\nባዕለ ሕሳብ: {telebirr_name}\nሕሳብ CBE: `{cbe_account_number}`\nID: `{withdrawal_id}`\n\nኣመሓዳሪ ክሰርሖ እዩ።",
        "withdraw_approved_cbe": "✅ ምውጻእ ጸዲቑ!\n💰 {amount} ETB ናብ ሕሳብ CBE ካባኻ `{cbe_account_number}` ክለኣኽ እዩ።",
        "admin_withdrawal_notification_cbe": "🏦 *ሓድሽ ሕቶ ምውጻእ (CBE)*\n\n👤 {first_name} (@{username})\n👤 ባዕለ ሕሳብ: {telebirr_name}\n🏦 ሕሳብ CBE: `{cbe_account_number}`\n💵 መጠን: {amount} ETB\n📱 ስልኪ: {phone}\n🆔 {withdrawal_id}\n🕐 {timestamp}",
        "deposit_min_amount": "⚠️ ዝተሓተ ምእታው 10 ETB እዩ። እንደገና ኣእቱ:",
        "deposit_invalid_number": "❌ ቅኑዕ ቁጽሪ ኣእቱ:",
        "deposit_duplicate_txn": "❌ እዚ ቁጽሪ ምንቅስቓስ ድሮ ተላኢኹ እዩ።",
        "deposit_submit_failed": "⚠️ ሕቶ ምእታው ገንዘብካ ምልኣኹ ኣይተረጋገጸን። ናይ ምንቅስቓስ ቁጽሪ ናብ ደገፍ ስደድ።",
        "deposit_admin_offline": "⚠️ ኣመሓዳሪ ኣብዚ ሰዓት የለን። ድሕሪ ግዜ እንደገና ፈትን።",
        "deposit_submitted": "✅ ሕቶ ምእታው ገንዘብ ተላኢኹ!\n\n💵 መጠን: {amount} ETB\n👤 ስም: {telebirr_name}\n🔢 ምንቅስቓስ: {transaction_id}\n🆔 `{deposit_id}`\n\nኣመሓዳሪ ክግምግሞ እዩ።",
        "deposit_approved": "✅ ምእታው ገንዘብ ጸዲቑ! {amount} ETB ኣብ ቦርሳኻ ተወሲኹ።",
        "deposit_rejected": "❌ ምእታው ገንዘብ ኣይተቐበለን። ሓገዝ እንተድለየካ support ርኸብ።",
        "withdraw_approved": "✅ ምውጻእ ጸዲቑ! {amount} ETB ናብ TeleBirr ክለኣኽ እዩ።",
        "withdraw_rejected": "❌ ምውጻእ ኣይተቐበለን። {amount} ETB ናብ ቦርሳኻ ተመሊሱ።",
        "withdraw_admin_offline": "⚠️ ኣመሓዳሪ ኣብዚ ሰዓት የለን። ምውጻእ ገንዘብ ንግዚኡ ተዓጽዩ ኣሎ።",
        "withdraw_ask_name": "💰 ኣብ ሕሳብ TeleBirr ዝተመዝገበ ስም ኣእቱ:",
        "withdraw_no_phone": "❌ ቅድሚ ኩሉ ብቁጽሪ ስልኪኻ ተመዝገብ። ንምዝዛም /register ጠውቕ።",
        "transfer_ask_id": "🎁 ገንዘብ ኣመሓላልፍ\nቦርሳኻ: {balance} ETB\n\nTelegram ID ናይ ተቐባሊ ኣእቱ:",
        "transfer_invalid_id": "❌ ቅኑዕ ቁጽሪ Telegram ID ኣእቱ።",
        "transfer_self": "❌ ንርእስኻ ገንዘብ ከተመሓላልፍ ኣይትኽእልን።",
        "transfer_not_found": "❌ ተጠቃሚ ኣይተረኽበን። ID ኣረጋግጽ።",
        "transfer_ask_amount": "👤 ተቐባሊ: {name}\n💰 ዝለኣኽ መጠን (ETB) ኣእቱ:",
        "transfer_invalid_amount": "❌ ቅኑዕ መጠን ኣእቱ።",
        "transfer_amount_range": "❌ ካብ 1 ክሳብ {balance} ETB ዘሎ መጠን ኣእቱ።",
        "transfer_confirm": "📤 {amount} ETB ናብ {name} ስደድ?",
        "transfer_cancelled": "ምምሕልላፍ ተሰሪዙ።",
        "transfer_sent": "✅ {amount} ETB ናብ {name} ብዓወት ሰዲድካ!",
        "transfer_failed": "❌ ምምሕልላፍ ኣይተሳኽዐን። ሚዛንካ ኣረጋግጽን እንደገና ፈትንን።",
        "bonus_no_coins": "❌ ክቕየር ዝኽእል ቦነስ የለን።",
        "bonus_convert_info": "🔄 ቦነስ ቀይር\n\nዘለዉኻ: {coins} ሳንቲም\nመጠን: {rate} ሳንቲም = 1 ETB\nኣብ ቦርሳ ጸወታ {etb} ETB ክትረክብ ኢኻ።",
        "bonus_cancelled": "ምቕያር ተሰሪዙ።",
        "bonus_converted": "✅ ተቐይሩ! {etb} ETB ኣብ ቦርሳ ጸወታኻ ተወሲኹ።",
        "bonus_convert_failed": "❌ ምቕያር ኣይተሳኽዐን። ቦነስ የለን።",
        "history_title": "📋 *ናይ ቀረባ ግዜ ጸወታታትካ*\n",
        "stats_title": "📊 *ስታቲስቲክስካ*\n\n🎮 ጸወታታት: {total}\n🏆 ዓወታት: {wins}\n❌ ስዕረት: {losses}\n📈 መጠን ዓወት: {win_rate}\n\n💳 ቀንዲ ቦርሳ: {balance} ETB\n🎮 ቦርሳ ጸወታ: {play_wallet} ETB\n🪙 ቦነስ: {bonus}",
        "transfer_no_balance": "❌ ከተመሓላልፍ ገንዘብ የብልካን።\nሚዛንካ: {balance} ETB",
        "referral_joined": "🎉 *ሓድሽ ዓርኪ ተጸንቢሩ!*\n\n{name} ናይ ዕድመ መላግቦኻ ተጠቒሙ ናብ Aki Bingo ተጸንቢሩ።",
        "instruction": "📖 *ከመይ ጌርካ Aki Bingo ትጻወት*\n\n1️⃣ ጸወታ ጠውቕን ውርርድ ምረጽን።\n2️⃣ ኣብ እዋን ምርጫ ክሳብ 2 ካርድ ምረጽ።\n3️⃣ ዝተጸውዑ ቁጽርታት ኣብ ካርድካ ምልክት ግበር።\n4️⃣ ረድፍ ምስ ኣጠናቐቕካ BINGO ጠውቕ።\n\n🏆 ተዓዋቲ ሽልማት ድራሽ ይወስድ።\n💰 ብTeleBirr ገንዘብ ኣእቱ ወይ ኣውጽእ።",
        "leaderboard_no_games": "🏆 ክሳብ ሕጂ ጸወታ የለን። ቀዳማይ ኩን!",
        "leaderboard_title": "🏆 *ቀዳሞት ተጻወትቲ*\n",
        "invite_link": "🔗 *ኣዕሩኽ ዓድም*\n\nናይ ባዕልኻ መላግቦ ኣካፍል: `{link}`\n\n👥 ዝተዓደሙ ኣዕሩኽ: *{count}*",
        "support_info": "🆘 ሓገዝ ትደሊ?\n\nንሕቶታትን ርእይቶን:\n👤 @{support_username}",
        "history_no_games": "ታሪኽ ጸወታ የለን። መጀመርታ ተጻወት!",
        "cancel": "ተሰሪዙ።",
    },
}


def _payment_copy_templates():
    """Current deposit payment templates keyed by bot_content document key."""
    templates = {}
    for key in ("deposit_send_cbe", "deposit_send_to"):
        templates[key] = DEFAULTS[key]
        if key in AMHARIC_DEFAULTS:
            templates[f"{key}__am"] = AMHARIC_DEFAULTS[key]
        for language, values in LOCALE_DEFAULTS.items():
            if key in values:
                templates[f"{key}__{language}"] = values[key]
    return templates


def migrate_legacy_payment_copy(db=None) -> int:
    """Upgrade saved old-format deposit copy messages to native copy blocks.

    Older seeds stored the account/phone in inline backticks with a separate
    copy keyboard button. Once that button is removed, saved Firestore content
    would otherwise keep overriding the new block-format defaults forever.
    """
    if not db:
        return 0
    templates = _payment_copy_templates()
    placeholders = {
        "deposit_send_cbe": "{account_number}",
        "deposit_send_to": "{phone}",
    }
    updated = 0
    try:
        collection = db.collection("bot_content")
        for doc in collection.get():
            data = doc.to_dict() or {}
            doc_id = str(getattr(doc, "id", "") or data.get("key") or "")
            key = str(data.get("key") or doc_id)
            base_key = key.split("__", 1)[0]
            template = templates.get(key)
            placeholder = placeholders.get(base_key)
            content = str(data.get("content") or "")
            if not template or not placeholder or placeholder not in content:
                continue
            has_copy_block = f"```\n{placeholder}\n```" in content
            needs_account_name = base_key == "deposit_send_to" and "{account_name}" not in content
            if has_copy_block and not needs_account_name:
                continue
            collection.document(doc_id or key).set({"content": template}, merge=True)
            updated += 1
        if updated:
            logger.info("Updated %d legacy deposit payment copy message(s)", updated)
    except Exception as exc:
        logger.warning("Could not migrate legacy deposit payment copy: %s", exc)
    return updated


def preload_bot_content(db=None) -> int:
    """Warm the local message cache with one gateway/database read at startup."""
    if not db:
        return 0
    migrate_legacy_payment_copy(db)
    loaded = 0
    try:
        for doc in db.collection('bot_content').get():
            data = doc.to_dict() or {}
            key = str(data.get('key') or doc.id or '')
            text = data.get('content', '')
            if key and text:
                _cache[key] = (text, time.time() + _cache_ttl)
                loaded += 1
    except Exception as exc:
        logger.warning("Could not preload bot content: %s", exc)
    if loaded:
        logger.info("⚡ Preloaded %d bot-content messages", loaded)
    return loaded


def get_bot_text(key: str, db=None, **kwargs) -> str:
    """
    Get a bot message by key. GatewayClient workers read Bot Content live so
    admin edits propagate across processes immediately; local gateway reads
    retain the short in-process cache for ordinary API work.
    Falls back to hardcoded defaults. Supports {variable} interpolation.
    """
    global _cache
    language = kwargs.pop("language", None)
    if language and language != "en":
        localized_key = f"{key}__{language}"
        if db:
            try:
                localized_doc = db.collection('bot_content').document(localized_key).get()
                if localized_doc.exists:
                    localized_text = (localized_doc.to_dict() or {}).get('content', '')
                    if localized_text:
                        return _format(localized_text, **kwargs)
            except Exception as e:
                logger.warning("Failed to fetch localized bot_content/%s: %s", localized_key, e)
    if language == "am" and key in AMHARIC_DEFAULTS:
        return _format(AMHARIC_DEFAULTS[key], **kwargs)
    if language in LOCALE_DEFAULTS and key in LOCALE_DEFAULTS[language]:
        return _format(LOCALE_DEFAULTS[language][key], **kwargs)
    gateway_worker = bool(getattr(db, "gateway_url", None))
    cache_ttl = 0 if gateway_worker else _cache_ttl

    # Never serve stale CMS text from a separate GatewayClient worker.
    if cache_ttl > 0 and key in _cache:
        text, expiry = _cache[key]
        if time.time() < expiry:
            return _format(text, **kwargs)

    # Try Firestore
    if db:
        try:
            doc = db.collection('bot_content').document(key).get()
            if doc.exists:
                data = doc.to_dict()
                text = data.get('content', '')
                if text:
                    if cache_ttl > 0:
                        _cache[key] = (text, time.time() + cache_ttl)
                    return _format(text, **kwargs)
        except Exception as e:
            logger.warning(f"Failed to fetch bot_content/{key}: {e}")

    # Fall back to default
    text = DEFAULTS.get(key, f"[Missing: {key}]")
    if cache_ttl > 0:
        _cache[key] = (text, time.time() + cache_ttl)
    return _format(text, **kwargs)


def _format(text: str, **kwargs) -> str:
    """Safe string formatting — only replaces known {variables}."""
    if not kwargs:
        return text
    try:
        return text.format(**kwargs)
    except (KeyError, IndexError):
        return text


def invalidate_cache(key: str = None):
    """Invalidate cache for a specific key or all keys."""
    global _cache
    if key:
        _cache.pop(key, None)
    else:
        _cache = {}


def get_all_defaults():
    """Return all default messages grouped by category."""
    categories = {}
    for key, value in DEFAULTS.items():
        cat = key.split('_')[0]
        if cat not in categories:
            categories[cat] = {}
        categories[cat][key] = value
    return categories


# ═══════════════════════════════════════════════════════════════════
# Config value defaults (matching dashboard Config tab)
# ═══════════════════════════════════════════════════════════════════
_CONFIG_DEFAULTS = {
    'cfg_min_withdraw': 50,
    'cfg_max_withdraw': 50000,
    'cfg_min_initial_deposit': 50,
    'cfg_max_withdraw_per_day': 3,
    'cfg_withdraw_cooldown_hours': 1,
    'cfg_referral_bonus': 10,
    'cfg_bonus_to_etb_rate': 10,
    'cfg_support_username': 'Akisupports_bot',
}


def get_config_value(key: str, db=None, as_type=int):
    """
    Get a system config value from Firestore (cfg_* keys).

    Always reads live from the database (no caching). Config values such as the
    minimum withdrawal are edited by admins from the dashboard and must take
    effect immediately — the bot and API run in separate processes, so a cached
    value in one process would not be invalidated when the admin saves a change.
    These values are only read on user actions (withdraw/deposit/invite), never
    in a hot loop, so reading live has negligible cost.

    as_type: int, float, or str — used to cast the stored string value.
    """
    # Try Firestore (live, uncached)
    if db:
        try:
            doc = db.collection('bot_content').document(key).get()
            if doc.exists:
                text = doc.to_dict().get('content', '')
                if text != '' and text is not None:
                    if key == 'cfg_support_username':
                        legacy_username = str(text).strip().removeprefix('@').casefold()
                        if legacy_username in {'sela_supportbot', 'aki_supportbot'}:
                            text = _CONFIG_DEFAULTS[key]
                    try:
                        return as_type(text)
                    except (ValueError, TypeError):
                        return _CONFIG_DEFAULTS.get(key, text)
        except Exception as e:
            logger.warning(f"Failed to fetch config/{key}: {e}")

    # Fall back to default
    return _CONFIG_DEFAULTS.get(key)
