import logging
from typing import Callable
from decimal import Decimal, InvalidOperation

from telegram import Update
from telegram.ext import CallbackContext

from utils.binance_client import BinanceClient
from utils.telegram_client import TelegramClient

# Setup logging for this module
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
if not logger.handlers:
    handler = logging.StreamHandler()
    formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    handler.setFormatter(formatter)
    logger.addHandler(handler)

class BotLogic:
    """
    Contains the core business logic of the bot, processing Telegram commands
    and orchestrating interactions with the Binance client.
    """

    def __init__(self, binance_client: BinanceClient, telegram_client: TelegramClient) -> None:
        """
        Initializes the BotLogic with instances of BinanceClient and TelegramClient.

        Args:
            binance_client: An initialized BinanceClient instance.
            telegram_client: An initialized TelegramClient instance.
        """
        self.binance_client = binance_client
        self.telegram_client = telegram_client
        logger.info("BotLogic initialized.")

    def start(self, update: Update, context: CallbackContext) -> None:
        """
        Handles the /start command. Welcomes the user and provides basic instructions.
        """
        chat_id = update.effective_chat.id
        user_name = update.effective_user.first_name if update.effective_user else "there"
        message = (
            f"Hello {user_name}! I'm your Binance bot. 🤖\n\n"
            "Here are the commands you can use:\n"
            "/price &lt;SYMBOL&gt; - Get the current price of a cryptocurrency (e.g., <code>/price BTCUSDT</code>)\n"
            "/balance - Get your current Binance account balances\n"
            "/order &lt;SYMBOL&gt; &lt;SIDE&gt; &lt;QUANTITY&gt; [PRICE] - Place a limit or market order "
            "(e.g., <code>/order BTCUSDT BUY 0.001 20000</code> or <code>/order ETHUSDT SELL 0.1 MARKET</code>)\n"
            "/myorders - Get your open orders\n"
            "/cancel &lt;SYMBOL&gt; &lt;ORDER_ID&gt; - Cancel an open order\n"
            "/start - Show this welcome message again"
        )
        self.telegram_client.send_message(chat_id, message)
        logger.info(f"User {chat_id} started the bot.")

    def get_price_command(self, update: Update, context: CallbackContext) -> None:
        """
        Handles the /price &lt;SYMBOL&gt; command. Retrieves and sends the current price of a symbol.
        """
        chat_id = update.effective_chat.id
        args = context.args

        if not args:
            self.telegram_client.send_message(chat_id, "Please specify a trading pair. Example: <code>/price BTCUSDT</code>")
            return

        symbol = args[0].upper()
        logger.info(f"User {chat_id} requested price for {symbol}.")
        price = self.binance_client.get_symbol_price(symbol)

        if price is not None:
            message = f"The current price of <b>{symbol}</b> is <b>{price}</b> USDT."
        else:
            message = f"Could not retrieve price for <b>{symbol}</b>. Please check the symbol."
        self.telegram_client.send_message(chat_id, message)

    def get_balance_command(self, update: Update, context: CallbackContext) -> None:
        """
        Handles the /balance command. Retrieves and sends the user's account balances.
        """
        chat_id = update.effective_chat.id
        logger.info(f"User {chat_id} requested account balance.")
        balances = self.binance_client.get_all_balances()

        if balances:
            message_parts = ["<b>Your Binance Balances:</b>"]
            for asset, free, locked in balances:
                if free > Decimal('0') or locked > Decimal('0'):
                    total = free + locked
                    message_parts.append(f"• <b>{asset}</b>: Free={free.normalize()} | Locked={locked.normalize()} | Total={total.normalize()}")
            message = "\n".join(message_parts)
            if len(message_parts) == 1: # Only header, no assets found
                message = "No significant balances found or an error occurred."
        else:
            message = "Could not retrieve account balances. Please check your API keys or try again later."

        self.telegram_client.send_message(chat_id, message)

    def place_order_command(self, update: Update, context: CallbackContext) -> None:
        """
        Handles the /order &lt;SYMBOL&gt; &lt;SIDE&gt; &lt;QUANTITY&gt; [PRICE] command.
        Places a trading order on Binance.
        """
        chat_id = update.effective_chat.id
        args = context.args

        if len(args) < 3:
            self.telegram_client.send_message(chat_id,
                "Invalid order format. Usage: <code>/order &lt;SYMBOL&gt; &lt;SIDE&gt; &lt;QUANTITY&gt; [PRICE]</code>\n"
                "Example: <code>/order BTCUSDT BUY 0.001 20000</code> or <code>/order ETHUSDT SELL 0.1 MARKET</code>")
            return

        symbol = args[0].upper()
        side = args[1].upper()
        order_type = 'LIMIT'
        price = None

        try:
            quantity = Decimal(args[2])
            if quantity <= Decimal('0'):
                raise InvalidOperation("Quantity must be positive.")
        except InvalidOperation:
            self.telegram_client.send_message(chat_id, "Invalid quantity. Please provide a positive number.")
            return

        if len(args) == 4:
            if args[3].upper() == 'MARKET':
                order_type = 'MARKET'
            else:
                try:
                    price = Decimal(args[3])
                    if price <= Decimal('0'):
                        raise InvalidOperation("Price must be positive.")
                except InvalidOperation:
                    self.telegram_client.send_message(chat_id, "Invalid price. Please provide a positive number or 'MARKET'.")
                    return
        elif len(args) == 3: # If 3 args, it must be a market order
            order_type = 'MARKET'
            price = None # Ensure price is None for market orders

        if order_type == 'LIMIT' and price is None:
            self.telegram_client.send_message(chat_id, "For a LIMIT order, a price must be specified.")
            return

        logger.info(f"User {chat_id} requested order: Symbol={symbol}, Side={side}, Quantity={quantity}, Type={order_type}, Price={price}.")
        order_details = self.binance_client.place_order(symbol, side, quantity, order_type, price)

        if order_details:
            message = (
                f"<b>Order Placed Successfully!</b>\n"
                f"Symbol: {order_details.get('symbol')}\n"
                f"Side: {order_details.get('side')}\n"
                f"Type: {order_details.get('type')}\n"
                f"Quantity: {Decimal(order_details.get('origQty')).normalize()}\n"
                f"Price: {Decimal(order_details.get('price')).normalize()}\n"
                f"Status: {order_details.get('status')}\n"
                f"Order ID: <code>{order_details.get('orderId')}</code>"
            )
        else:
            message = "Failed to place order. Please check your parameters and try again. Ensure sufficient balance and valid trading rules."

        self.telegram_client.send_message(chat_id, message)

    def get_open_orders_command(self, update: Update, context: CallbackContext) -> None:
        """
        Handles the /myorders command. Retrieves and sends a list of open orders.
        """
        chat_id = update.effective_chat.id
        logger.info(f"User {chat_id} requested open orders.")
        open_orders = self.binance_client.get_open_orders()

        if open_orders:
            message_parts = ["<b>Your Open Orders:</b>"]
            for order in open_orders:
                message_parts.append(
                    f"• <b>{order.get('symbol')}</b> - {order.get('side')} {order.get('type')}\n"
                    f"  Qty: {Decimal(order.get('origQty')).normalize()} | Price: {Decimal(order.get('price')).normalize()}\n"
                    f"  Status: {order.get('status')} | Order ID: <code>{order.get('orderId')}</code>"
                )
            message = "\n\n".join(message_parts)
        else:
            message = "You have no open orders."

        self.telegram_client.send_message(chat_id, message)

    def cancel_order_command(self, update: Update, context: CallbackContext) -> None:
        """
        Handles the /cancel &lt;SYMBOL&gt; &lt;ORDER_ID&gt; command.
        Cancels a specific open order.
        """
        chat_id = update.effective_chat.id
        args = context.args

        if len(args) != 2:
            self.telegram_client.send_message(chat_id, "Invalid cancel command format. Usage: <code>/cancel &lt;SYMBOL&gt; &lt;ORDER_ID&gt;</code>")
            return

        symbol = args[0].upper()
        try:
            order_id = int(args[1])
        except ValueError:
            self.telegram_client.send_message(chat_id, "Invalid Order ID. Please provide a numeric ID.")
            return

        logger.info(f"User {chat_id} requested to cancel order {order_id} for {symbol}.")
        cancelled_order = self.binance_client.cancel_order(symbol, order_id)

        if cancelled_order:
            message = (
                f"<b>Order Cancelled Successfully!</b>\n"
                f"Symbol: {cancelled_order.get('symbol')}\n"
                f"Order ID: <code>{cancelled_order.get('orderId')}</code>\n"
                f"Status: {cancelled_order.get('status')}"
            )
        else:
            message = f"Failed to cancel order <code>{order_id}</code> for <b>{symbol}</b>. It might already be cancelled or filled, or the ID is incorrect."

        self.telegram_client.send_message(chat_id, message)

    def register_handlers(self, register_func: Callable[[str, Callable[[Update, CallbackContext], None]], None]) -> None:
        """
        Registers all bot command handlers with the provided registration function.
        This function is designed to be called by the TelegramClient to integrate
        these methods as actual Telegram handlers.

        Args:
            register_func: A callable that takes a command string and a handler function,
                           e.g., `telegram_client.add_command_handler`.
        """
        register_func("start", self.start)
        register_func("price", self.get_price_command)
        register_func("balance", self.get_balance_command)
        register_func("order", self.place_order_command)
        register_func("myorders", self.get_open_orders_command)
        register_func("cancel", self.cancel_order_command)
        logger.info("All bot command handlers registered.")