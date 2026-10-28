from telegram_bot import TelegramBot

def main() -> None:
    """
    Entry point of the application.
    Initializes and starts the Telegram bot for Binance integration.
    """
    print("Starting Telegram Binance bot application...")
    try:
        bot = TelegramBot()              # crea una instancia del bot
        bot.application.run_polling()    # inicia el bot y lo pone a escuchar mensajes
    except Exception as e:
        print(f"An unhandled error occurred during bot startup: {e}")
        # En producción, esto debería ir a un sistema de logging robusto.

if __name__ == "__main__":
    main()
