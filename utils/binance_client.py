import os
from typing import Dict, Any, Union, List
from decimal import Decimal
import logging

# Ensure python-binance and requests are installed:
# pip install python-binance requests

from binance.client import Client
from binance.exceptions import BinanceAPIException, BinanceRequestException
from requests.exceptions import ConnectionError, Timeout

from config import Config

# Setup basic logging for the module
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class BinanceClient:
    """
    Encapsulates interactions with the Binance API, handling authentication
    and providing methods for market data retrieval, account balance checks,
    and trading operations.
    """
    def __init__(self, api_key: str, api_secret: str) -> None:
        """
        Initializes the BinanceClient with API key and secret.

        Args:
            api_key: The Binance API key.
            api_secret: The Binance API secret.
        """
        self.client = Client(api_key, api_secret)
        logger.info("BinanceClient initialized.")

    def _handle_api_errors(self, func_name: str, e: Exception) -> None:
        """
        Centralized error handling for Binance API calls. Logs the error.
        """
        if isinstance(e, BinanceAPIException):
            logger.error(f"Binance API Error in {func_name}: Code={e.code}, Message='{e.message}'")
        elif isinstance(e, BinanceRequestException):
            logger.error(f"Binance Request Error in {func_name}: Status Code={e.status_code}, Message='{e.message}'")
        elif isinstance(e, (ConnectionError, Timeout)):
            logger.error(f"Network Error in {func_name}: Could not connect to Binance API. Details: {e}")
        else:
            logger.error(f"An unexpected error occurred in {func_name}: {type(e).__name__}: {e}")

    def get_symbol_price(self, symbol: str) -> Union[Decimal, None]:
        """
        Retrieves the current market price for a given symbol.

        Args:
            symbol: The trading pair symbol (e.g., "BTCUSDT").

        Returns:
            The current price as a Decimal, or None if an error occurs.
        """
        try:
            ticker = self.client.get_symbol_ticker(symbol=symbol)
            return Decimal(ticker['price'])
        except Exception as e:
            self._handle_api_errors(f"get_symbol_price({symbol})", e)
            return None

    def get_all_balances(self, asset: str) -> Union[Decimal, None]:
        """
        Retrieves the available (free) balance for a specific asset.

        Args:
            asset: The asset symbol (e.g., "USDT", "BTC").

        Returns:
            The available balance as a Decimal, or None if an error occurs.
        """
        try:
            balance = self.client.get_asset_balance(asset=asset)
            # 'free' balance for trading, 'locked' for open orders
            return Decimal(balance['free'])
        except Exception as e:
            self._handle_api_errors(f"get_all_balances({asset})", e)
            return None

    def place_spot_order(self, symbol: str, side: str, order_type: str, quantity: Decimal, price: Union[Decimal, None] = None) -> Union[Dict[str, Any], None]:
        """
        Places a spot trading order (MARKET or LIMIT).

        Args:
            symbol: The trading pair symbol (e.g., "BTCUSDT").
            side: "BUY" or "SELL". Use `Client.SIDE_BUY` or `Client.SIDE_SELL`.
            order_type: "MARKET" or "LIMIT". Use `Client.ORDER_TYPE_MARKET` or `Client.ORDER_TYPE_LIMIT`.
            quantity: The amount of the base asset to buy/sell.
            price: Required for LIMIT orders, the price at which to place the order.

        Returns:
            A dictionary containing the order confirmation details, or None if an error occurs.
        """
        try:
            if order_type == Client.ORDER_TYPE_MARKET:
                # Binance quantity rules: for MARKET BUY/SELL, quantity is in base asset
                # Note: For MARKET BUY, one can also use `quoteOrderQty` (amount of quote asset to spend).
                # We'll stick to `quantity` as base asset for simplicity.
                order = self.client.create_order(
                    symbol=symbol,
                    side=side,
                    type=Client.ORDER_TYPE_MARKET,
                    quantity=f"{quantity:f}" # Ensure no scientific notation for quantity
                )
            elif order_type == Client.ORDER_TYPE_LIMIT:
                if price is None:
                    logger.error(f"Validation Error in place_spot_order: Price is required for LIMIT orders for {symbol}.")
                    return None
                order = self.client.create_order(
                    symbol=symbol,
                    side=side,
                    type=Client.ORDER_TYPE_LIMIT,
                    timeInForce=Client.TIME_IN_FORCE_GTC, # Good 'Til Canceled
                    quantity=f"{quantity:f}",
                    price=f"{price:f}" # Ensure no scientific notation for price
                )
            else:
                logger.error(f"Validation Error in place_spot_order: Unsupported order type: {order_type}. Use 'MARKET' or 'LIMIT'.")
                return None
            logger.info(f"Order placed successfully: {order}")
            return order
        except Exception as e:
            self._handle_api_errors(f"place_spot_order({symbol}, {side}, {order_type}, {quantity})", e)
            return None

    def get_open_orders(self, symbol: Union[str, None] = None) -> Union[List[Dict[str, Any]], None]:
        """
        Retrieves all open orders for a specific symbol or all symbols.

        Args:
            symbol: The trading pair symbol (e.g., "BTCUSDT"). If None, retrieves all open orders.

        Returns:
            A list of dictionaries, each representing an open order, or None if an error occurs.
        """
        try:
            if symbol:
                orders = self.client.get_open_orders(symbol=symbol)
            else:
                orders = self.client.get_open_orders()
            logger.debug(f"Open orders retrieved for {symbol if symbol else 'all'}: {orders}")
            return orders
        except Exception as e:
            self._handle_api_errors(f"get_open_orders({symbol if symbol else 'all'})", e)
            return None

    def cancel_order(self, symbol: str, order_id: int) -> Union[Dict[str, Any], None]:
        """
        Cancels an open order.

        Args:
            symbol: The trading pair symbol (e.g., "BTCUSDT").
            order_id: The ID of the order to cancel.

        Returns:
            A dictionary containing the cancellation details, or None if an error occurs.
        """
        try:
            result = self.client.cancel_order(symbol=symbol, orderId=order_id)
            logger.info(f"Order {order_id} for {symbol} cancelled successfully: {result}")
            return result
        except Exception as e:
            self._handle_api_errors(f"cancel_order({symbol}, {order_id})", e)
            return None

    def get_all_balances(self) -> Union[Dict[str, Decimal], None]:
        """
        Retrieves all non-zero asset balances for the account.

        Returns:
            A dictionary mapping asset symbols to their total (free + locked) balance as Decimal,
            or None if an error occurs.
        """
        try:
            account_info = self.client.get_account()
            balances: Dict[str, Decimal] = {}
            for asset_balance in account_info['balances']:
                free = Decimal(asset_balance['free'])
                locked = Decimal(asset_balance['locked'])
                total = free + locked
                if total > Decimal('0'):
                    balances[asset_balance['asset']] = total
            logger.debug(f"All balances retrieved: {balances}")
            return balances
        except Exception as e:
            self._handle_api_errors("get_all_balances", e)
            return None

    def get_exchange_info(self) -> Union[Dict[str, Any], None]:
        """
        Retrieves exchange information, including symbol filters (minQty, priceFilter, etc.).

        Returns:
            A dictionary containing exchange information, or None if an error occurs.
        """
        try:
            info = self.client.get_exchange_info()
            logger.debug("Exchange info retrieved.")
            return info
        except Exception as e:
            self._handle_api_errors("get_exchange_info", e)
            return None

if __name__ == "__main__":
    # This block demonstrates how to use the BinanceClient.
    # For actual execution, these environment variables should be set externally.
    # For testing, we can mock them if they are not set.

    # Mock environment variables if not set, for demonstration purposes
    if "BINANCE_API_KEY" not in os.environ:
        os.environ["BINANCE_API_KEY"] = "MOCK_BINANCE_API_KEY_FOR_TESTING_12345"
        print("MOCK BINANCE_API_KEY set for demonstration.")
    if "BINANCE_API_SECRET" not in os.environ:
        os.environ["BINANCE_API_SECRET"] = "MOCK_BINANCE_API_SECRET_FOR_TESTING_67890"
        print("MOCK BINANCE_API_SECRET set for demonstration.")
    if "TELEGRAM_BOT_TOKEN" not in os.environ: # Required by Config, even if not used here
        os.environ["TELEGRAM_BOT_TOKEN"] = "MOCK_TELEGRAM_BOT_TOKEN_FOR_TESTING"
        print("MOCK TELEGRAM_BOT_TOKEN set for demonstration.")

    print("\n--- Initializing Config ---")
    try:
        cfg = Config()
        print("Config loaded successfully.")
    except ValueError as e:
        print(f"Error loading configuration: {e}")
        print("Please set BINANCE_API_KEY, BINANCE_API_SECRET, and TELEGRAM_BOT_TOKEN environment variables.")
        exit(1)

    print("\n--- Initializing BinanceClient ---")
    binance_client = BinanceClient(cfg.binance_api_key, cfg.binance_api_secret)
    print("BinanceClient created. (Note: Using mock keys if not set, actual connection may fail without real keys)")

    # Test methods (these will likely fail with mock keys, but demonstrate usage)
    print("\n--- Testing get_symbol_price('BTCUSDT') ---")
    btc_price = binance_client.get_symbol_price("BTCUSDT")
    if btc_price is not None:
        print(f"Current BTCUSDT price: {btc_price}")
    else:
        print("Failed to get BTCUSDT price (expected with mock keys or network issues).")

    print("\n--- Testing get_all_balances('USDT') ---")
    usdt_balance = binance_client.get_all_balances("USDT")
    if usdt_balance is not None:
        print(f"Your USDT balance: {usdt_balance}")
    else:
        print("Failed to get USDT balance (expected with mock keys or network issues).")

    print("\n--- Testing get_all_balances() ---")
    all_balances = binance_client.get_all_balances()
    if all_balances is not None:
        print("All non-zero balances:")
        for asset, balance in all_balances.items():
            print(f"  {asset}: {balance}")
    else:
        print("Failed to get all balances (expected with mock keys or network issues).")

    print("\n--- Testing get_open_orders() ---")
    open_orders = binance_client.get_open_orders()
    if open_orders is not None:
        print(f"You have {len(open_orders)} open orders.")
        # For brevity, not printing full order details
    else:
        print("Failed to get open orders (expected with mock keys or network issues).")

    print("\n--- Testing place_spot_order (MARKET BUY - MOCK, WILL FAIL WITH MOCK KEYS) ---")
    # This will likely fail as mock keys don't allow real trades.
    # Use small quantities and a testnet for real testing.
    mock_symbol = "BNBUSDT"
    mock_quantity = Decimal("0.001") # Example quantity
    mock_order = binance_client.place_spot_order(
        symbol=mock_symbol,
        side=Client.SIDE_BUY,
        order_type=Client.ORDER_TYPE_MARKET,
        quantity=mock_quantity
    )
    if mock_order:
        print(f"Mock MARKET BUY order placed (would have): {mock_order}")
    else:
        print("Failed to place mock MARKET BUY order (expected with mock keys).")

    print("\n--- Testing place_spot_order (LIMIT SELL - MOCK, WILL FAIL WITH MOCK KEYS) ---")
    mock_price = Decimal("300.00") # Example price
    mock_limit_order = binance_client.place_spot_order(
        symbol=mock_symbol,
        side=Client.SIDE_SELL,
        order_type=Client.ORDER_TYPE_LIMIT,
        quantity=mock_quantity,
        price=mock_price
    )
    if mock_limit_order:
        print(f"Mock LIMIT SELL order placed (would have): {mock_limit_order}")
    else:
        print("Failed to place mock LIMIT SELL order (expected with mock keys).")

    print("\n--- BinanceClient demonstration complete ---")