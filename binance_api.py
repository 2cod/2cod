import logging
from typing import Dict, Optional, Union
from decimal import Decimal
from binance.client import Client
from binance.exceptions import BinanceAPIException, BinanceRequestException
import config
import pandas as pd

logger = logging.getLogger(__name__)


class BinanceAPI:
    def __init__(self):
        """
        Initializes the BinanceAPI client using API keys from the config module.
        Raises a ValueError if API keys are not properly configured.
        """
        if not config.API_KEY or not config.API_SECRET:
            raise ValueError("Binance API keys (API_KEY, API_SECRET) must be set in config.")

        try:
            self.client = Client(config.API_KEY, config.API_SECRET)
            self.client.ping()
            logger.info("Successfully connected to Binance API.")
        except BinanceRequestException as e:
            logger.error(f"Failed to connect to Binance API: {e}")
            raise ConnectionError(f"Could not connect to Binance API: {e}")
        except Exception as e:
            logger.error(f"An unexpected error occurred during Binance API client initialization: {e}")
            raise

    def get_historical_data(
        self,
        symbol: str,
        interval: str = "1h",
        market: str = "spot",
        limit: Optional[int] = None,
        use_closed_candles: Optional[bool] = None,
    ) -> Optional[pd.DataFrame]:
        """
        Returns a DataFrame with historical candlestick data (klines).
        Market can be 'spot' or 'futures'.
        Always returns a normalized DataFrame with consistent columns.
        """
        if limit is None:
            limit = config.SPOT_CANDLE_LIMIT if market == "spot" else config.FUTURES_CANDLE_LIMIT

        if use_closed_candles is None:
            use_closed_candles = config.USE_CLOSED_CANDLES_ONLY

        try:
            if market == "spot":
                klines = self.client.get_klines(symbol=symbol, interval=interval, limit=limit)
            elif market == "futures":
                klines = self.client.futures_klines(symbol=symbol, interval=interval, limit=limit)
            else:
                raise ValueError("Market must be 'spot' or 'futures'")

            if not klines:
                logger.warning(f"No klines returned for {symbol} {interval} {market}")
                return None

            df = pd.DataFrame(klines, columns=[
                "timestamp", "open", "high", "low", "close", "volume",
                "close_time", "quote_asset_volume", "trades",
                "taker_buy_base", "taker_buy_quote", "ignore"
            ])

            for col in ["open", "high", "low", "close", "volume"]:
                df[col] = pd.to_numeric(df[col], errors="coerce")

            df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
            df["close_time"] = pd.to_datetime(df["close_time"], unit="ms")

            if use_closed_candles and len(df) > 0:
                df = df.iloc[:-1].copy()
                logger.debug(f"Removed incomplete candle for {symbol} {interval}, remaining: {len(df)}")

            if df.empty:
                logger.warning(f"DataFrame empty after closed-candle filtering for {symbol} {interval}")
                return None

            return df

        except Exception as e:
            logger.error(f"Error fetching historical data for {symbol} {interval} {market}: {e}")
            return None

    def get_symbol_ticker(self, symbol: str) -> Optional[Dict]:
        """
        Fetches the current ticker price for a given trading pair (e.g., BTCUSDT).
        """
        try:
            ticker = self.client.get_symbol_ticker(symbol=symbol)
            return ticker
        except BinanceAPIException as e:
            logger.error(f"Binance API error getting ticker for {symbol}: {e}")
            return None
        except BinanceRequestException as e:
            logger.error(f"Network error getting ticker for {symbol}: {e}")
            return None
        except Exception as e:
            logger.error(f"Unexpected error getting ticker for {symbol}: {e}")
            return None

    def get_all_balances(self) -> Dict[str, Decimal]:
        """
        Returns all non-zero balances for the account.
        """
        try:
            account_info = self.client.get_account()
            balances = {}
            for asset in account_info['balances']:
                free_balance = Decimal(asset['free'])
                if free_balance > 0:
                    balances[asset['asset']] = free_balance
            return balances
        except BinanceAPIException as e:
            logger.error(f"Binance API error getting balances: {e}")
            return {}
        except BinanceRequestException as e:
            logger.error(f"Network error getting balances: {e}")
            return {}
        except Exception as e:
            logger.error(f"Unexpected error getting balances: {e}")
            return {}

    def get_futures_balances(self) -> Dict[str, Decimal]:
        """
        Returns all non-zero balances for the Futures account.
        """
        try:
            futures_info = self.client.futures_account_balance()
            balances = {}
            for asset in futures_info:
                balance = Decimal(asset['balance'])
                if balance > 0:
                    balances[asset['asset']] = balance
            return balances
        except BinanceAPIException as e:
            logger.error(f"Binance API error getting futures balances: {e}")
            return {}
        except BinanceRequestException as e:
            logger.error(f"Network error getting futures balances: {e}")
            return {}
        except Exception as e:
            logger.error(f"Unexpected error getting futures balances: {e}")
            return {}

    def withdraw_funds(
        self,
        asset: str,
        amount: Decimal,
        address: str,
        network: Optional[str] = None,
        address_tag: Optional[str] = None
    ) -> Optional[Dict]:
        """
        Initiates a withdrawal of funds from the Binance account.

        WARNING: Binance API withdrawals often require the withdrawal address
        to be whitelisted in advance in your Binance account security settings.
        Attempting to withdraw to a non-whitelisted address via API will fail.
        """
        params: Dict[str, Union[str, float]] = {
            'asset': asset,
            'address': address,
            'amount': float(amount)
        }
        if network:
            params['network'] = network
        if address_tag:
            params['addressTag'] = address_tag

        logger.info(f"Attempting to withdraw {amount} {asset} to {address} (Network: {network or 'Default'})")

        try:
            withdrawal = self.client.withdraw(**params)
            logger.info(f"Withdrawal request submitted successfully: {withdrawal}")
            return withdrawal
        except BinanceAPIException as e:
            logger.error(f"Binance API error during withdrawal of {asset}: {e}")
            if "not exist or not support withdraw" in str(e):
                logger.error("Common withdrawal issue: Make sure the address is whitelisted in your Binance security settings or the network is correct.")
            return None
        except BinanceRequestException as e:
            logger.error(f"Network error during withdrawal of {asset}: {e}")
            return None
        except Exception as e:
            logger.error(f"An unexpected error occurred during withdrawal of {asset}: {e}")
            return None


class TradingBot:
    def __init__(self, api_key: str, api_secret: str):
        self.client = Client(api_key, api_secret)

    def get_price(self, symbol: str, market: str = "spot") -> Optional[float]:
        ...

    def get_historical_data(self, symbol: str, interval="1h", market="spot", limit=100) -> Optional[pd.DataFrame]:
        ...

    def analyze_market(self, df: pd.DataFrame) -> Optional[Dict]:
        ...


if __name__ == "__main__":
    try:
        binance_api = BinanceAPI()

        print("\n--- Checking Balances ---")
        balances = binance_api.get_all_balances()
        if balances:
            for asset, amount in balances.items():
                print(f"{asset}: {amount}")
        else:
            print("Failed to get balances.")

        btc_balance = balances.get("BTC")
        if btc_balance:
            print(f"BTC Balance: {btc_balance}")
        else:
            print("No BTC balance found.")
    except Exception as e:
        print(f"Error inicializando BinanceAPI: {e}")

    print("\n--- BinanceAPI demonstration complete ---")