"""Shared Telegram input-menu setup for the Aki Bingo game bot."""

import logging

from telegram import Bot, BotCommand, MenuButtonCommands

logger = logging.getLogger(__name__)

GAME_BOT_COMMANDS = (
    BotCommand("start", "Start the bot and open the menu"),
    BotCommand("language", "Choose your language"),
    BotCommand("play", "Play Bingo"),
    BotCommand("register", "Register your account"),
    BotCommand("balance", "Check your balance"),
    BotCommand("deposit", "Deposit funds"),
    BotCommand("withdraw", "Withdraw funds"),
    BotCommand("transfer", "Transfer funds"),
    BotCommand("invite", "Invite friends"),
    BotCommand("bonus", "Convert bonus"),
    BotCommand("leaderboard", "View the leaderboard"),
    BotCommand("history", "View game history"),
    BotCommand("stats", "View your game statistics"),
    BotCommand("help", "Show instructions"),
    BotCommand("support", "Contact support"),
)


async def configure_game_bot_menu(bot: Bot) -> bool:
    """Publish supported commands and show Telegram's input-area Menu button."""
    try:
        await bot.set_my_commands(list(GAME_BOT_COMMANDS))
        await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    except Exception as exc:
        # Do not log exception text: Bot API errors can contain tokenized URLs.
        logger.error("Could not configure Telegram input menu (%s).", type(exc).__name__)
        return False

    logger.info("Configured Telegram input menu with %d commands.", len(GAME_BOT_COMMANDS))
    return True
