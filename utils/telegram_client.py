import logging
from typing import Callable, Any

from telegram.ext import Updater, CommandHandler, MessageHandler
from telegram.ext import filters  # Import filters module
from telegram.update import Update
from telegram.ext.callbackcontext import CallbackContext
from telegram.error import TelegramError

from config import Config

# Setup logging for this module
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
# Prevent duplicate handlers if run multiple times or in an environment
# where a root handler is already configured.
if not logger.handlers:
    handler = logging.StreamHandler()
    formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    handler.setFormatter(formatter)
    logger.addHandler(handler)


class TelegramClient:
    """
    Manages the Telegram bot's interaction, including setting up the Updater and Dispatcher.
    Provides methods for sending messages to users and registering command handlers for the bot.
    """

    def __init__(self, config: Config) -> None:
        """
        Initializes the TelegramClient with the bot token from the provided Config.

        Args:
            config: An instance of the Config class containing the Telegram bot token.
        """
        self.config = config
        # The Updater fetches updates from Telegram and passes them to the Dispatcher.
        self.updater: Updater = Updater(self.config.telegram_bot_token)
        # The Dispatcher dispatches all updates to its registered handlers.
        self.dispatcher = self.updater.dispatcher
        logger.info("TelegramClient initialized.")

    def send_message(self, chat_id: int, text: str, parse_mode: str = "HTML") -> None:
        """
        Sends a message to a specific chat ID.

        Args:
            chat_id: The ID of the chat to send the message to.
            text: The text content of the message.
            parse_mode: The parse mode for the message (e.g., "HTML", "MarkdownV2"). Defaults to "HTML".
        """
        try:
            # Use the bot instance from the updater to send messages
            self.updater.bot.send_message(chat_id=chat_id, text=text, parse_mode=parse_mode)
            logger.debug(f"Message sent to chat_id {chat_id}: {text[:50]}...")
        except TelegramError as e:
            logger.error(f"Failed to send message to chat_id {chat_id}: {e}")
        except Exception as e:
            logger.error(f"An unexpected error occurred while sending message to chat_id {chat_id}: {e}")

    def register_command_handler(self, command: str, handler_func: Callable[[Update, CallbackContext], None]) -> None:
        """
        Registers a command handler with the Telegram Dispatcher.
        A command handler responds to messages starting with a specific command (e.g., /start).

        Args:
            command: The command string (e.g., "start", "help").
            handler_func: The function to be called when the command is received.
                          This function should accept two arguments: update and context.
        """
        self.dispatcher.add_handler(CommandHandler(command, handler_func))
        logger.info(f"Registered command handler for /{command}")

    def register_message_handler(self, handler_func: Callable[[Update, CallbackContext], None], filters: Any = filters.TEXT & (~filters.COMMAND)) -> None:
        """
        Registers a message handler with the Telegram Dispatcher.
        By default, it handles all non-command text messages.

        Args:
            handler_func: The function to be called when a matching message is received.
                          This function should accept two arguments: update and context.
            filters: Filters to apply to the message handler. Defaults to text messages that are not commands.
        """
        self.dispatcher.add_handler(MessageHandler(filters, handler_func))
        logger.info(f"Registered message handler with filters: {filters}")

    def start_polling(self) -> None:
        """
        Starts the Telegram bot's polling mechanism to listen for updates.
        This method will block until the bot is stopped, e.g., via a keyboard interrupt.
        """
        logger.info("Starting Telegram bot polling...")
        self.updater.start_polling()
        # Blocks until one of the signals are received (SIGINT, SIGTERM, SIGABRT)
        self.updater.idle()
        logger.info("Telegram bot polling stopped.")

    def stop_polling(self) -> None:
        """
        Stops the Telegram bot's polling mechanism gracefully.
        """
        logger.info("Stopping Telegram bot polling gracefully...")
        self.updater.stop()


if __name__ == "__main__":
    # This block demonstrates how to use the TelegramClient.
    # For actual execution, ensure TELEGRAM_BOT_TOKEN environment variable is set.

    import os
    import time

    # Mock environment variable for testing purposes if not set
    # In a real deployment, these would come from the environment.
    if "TELEGRAM_BOT_TOKEN" not in os.environ:
        os.environ["TELEGRAM_BOT_TOKEN"] = "MOCK_TELEGRAM_BOT_TOKEN_FOR_TESTING_12345:ABCDEF"
        print("MOCK TELEGRAM_BOT_TOKEN set for demonstration.")
    # Also mock Binance keys, as Config class expects them all
    if "BINANCE_API_KEY" not in os.environ:
        os.environ["BINANCE_API_KEY"] = "MOCK_BINANCE_API_KEY_FOR_TESTING_12345"
    if "BINANCE_API_SECRET" not in os.environ:
        os.environ["BINANCE_API_SECRET"] = "MOCK_BINANCE_API_SECRET_FOR_TESTING_67890"

    print("\n--- TelegramClient Demonstration ---")

    try:
        # 1. Load configuration
        conf = Config()
        print(f"Loaded Telegram Bot Token (first 5 chars): {conf.telegram_bot_token[:5]}*****")

        # 2. Initialize TelegramClient
        telegram_client = TelegramClient(conf)

        # 3. Define simple command and message handlers
        def start_command(update: Update, context: CallbackContext) -> None:
            user = update.effective_user
            if user and update.message:
                update.message.reply_html(
                    f"Hi {user.mention_html()}!\n"
                    "I'm a mock Telegram bot. Try /hello or send me any text message."
                )
                logger.info(f"Handled /start command from user {user.id}")
            else:
                logger.warning("Received /start but effective_user or message is None.")

        def hello_command(update: Update, context: CallbackContext) -> None:
            if update.message:
                update.message.reply_text("Hello there! This is a /hello response.")
                logger.info(f"Handled /hello command from user {update.effective_user.id}")

        def echo_message(update: Update, context: CallbackContext) -> None:
            if update.message and update.message.text:
                update.message.reply_text(f"You said: {update.message.text}")
                logger.info(f"Echoed message from user {update.effective_user.id}: {update.message.text[:30]}...")

        # 4. Register handlers
        telegram_client.register_command_handler("start", start_command)
        telegram_client.register_command_handler("hello", hello_command)
        # Register a message handler for all non-command text messages
        telegram_client.register_message_handler(echo_message)

        # 5. Start polling
        print("\nTelegram bot is starting polling. Send /start or /hello to your bot, or any text message.")
        print("Press Ctrl+C to stop the bot.")
        
        # Check if we are using a mock token, if so, simulate execution without connecting
        if "MOCK_TELEGRAM_BOT_TOKEN" in os.environ.get("TELEGRAM_BOT_TOKEN", ""):
            print("\n------------------------------------------------------------")
            print("NOTE: Using a MOCK_TELEGRAM_BOT_TOKEN. The bot will NOT actually connect to Telegram.")
            print("To run the bot, please set a valid TELEGRAM_BOT_TOKEN environment variable.")
            print("Simulating bot running for 5 seconds (no actual network activity)...")
            print("------------------------------------------------------------\n")
            time.sleep(5)  # Simulate running time
            print("Demonstration finished for mock token.")
        else:
            # If a real token is set, attempt to start polling and connect to Telegram
            print("Attempting to connect to Telegram with provided token...")
            print("Waiting for updates... (Press Ctrl+C to stop)")
            telegram_client.start_polling() # This will block until Ctrl+C
            
    except ValueError as e:
        print(f"Configuration error: {e}")
        print("Please ensure the TELEGRAM_BOT_TOKEN (and BINANCE_API_KEY, BINANCE_API_SECRET) environment variables are set.")
    except Exception as e:
        logger.exception("An unexpected error occurred during TelegramClient demonstration:")
        print(f"An unexpected error occurred: {e}")