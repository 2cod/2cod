from telegram_bot import TelegramBot
import config

def main() -> None:
    """
    Entry point of the application.
    Initializes and starts the Telegram bot for Binance integration.
    """
    mode = "[TESTNET]" if config.BINANCE_TESTNET else "[REAL]"
    print(f"Starting Telegram Binance bot application... {mode}")
    print(f"Admin ID: {config.TELEGRAM_ADMIN_ID}")
    print(f"Trading: DESACTIVADO (envía /reanudar para activar)")
    try:
        bot = TelegramBot(trading_enabled=False)
        bot.application.run_polling()
    except ValueError as e:
        print(f"CONFIG ERROR: {e}")
        print("Bot detenido. Corrige config.yaml / .env y reinicia.")
        sys.exit(1)
    except Exception as e:
        print(f"An unhandled error occurred during bot startup: {e}")

if __name__ == "__main__":
    import sys
    main()