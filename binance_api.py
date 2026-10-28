import os
import logging
from typing import Dict, Optional, Union
from decimal import Decimal
from binance.client import Client
from binance.exceptions import BinanceAPIException, BinanceRequestException
import config
import pandas as pd

# Configure logging
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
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
            # Test connectivity
            self.client.ping()
            logger.info("Successfully connected to Binance API.")
        except BinanceRequestException as e:
            logger.error(f"Failed to connect to Binance API: {e}")
            raise ConnectionError(f"Could not connect to Binance API: {e}")
        except Exception as e:
            logger.error(f"An unexpected error occurred during Binance API client initialization: {e}")
            raise
    def get_historical_data(self, symbol: str, interval="1h", market="spot", limit=100) -> Optional[pd.DataFrame]:
        """
        Devuelve un DataFrame con datos históricos de velas (klines).
        market puede ser 'spot' o 'futures'.
        """
        try:
            if market == "spot":
                klines = self.client.get_klines(symbol=symbol, interval=interval, limit=limit)
            elif market == "futures":
                klines = self.client.futures_klines(symbol=symbol, interval=interval, limit=limit)
            else:
                raise ValueError("Market debe ser 'spot' o 'futures'")

            df = pd.DataFrame(klines, columns=[
                "timestamp","open","high","low","close","volume",
                "close_time","quote_asset_volume","trades",
                "taker_buy_base","taker_buy_quote","ignore"
            ])

            # Convertir columnas numéricas
            for col in ["open","high","low","close","volume"]:
                df[col] = pd.to_numeric(df[col], errors="coerce")

            # Convertir columnas de tiempo a datetime
            df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
            df["close_time"] = pd.to_datetime(df["close_time"], unit="ms")    

            # Validar antes de devolver
            if df is not None and not df.empty:
                return df
            else:
                return None
        except Exception as e:
                logger.error(f"Error al obtener datos históricos de {symbol}: {e}")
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
            Devuelve todos los balances disponibles en la cuenta.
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
                logger.error(f"Binance API error al obtener balances: {e}")
                return {}
            except BinanceRequestException as e:
                logger.error(f"Error de red al obtener balances: {e}")
                return {}
            except Exception as e:
                logger.error(f"Error inesperado al obtener balances: {e}")
                return {}
            
    def get_futures_balances(self) -> Dict[str, Decimal]:
        """
        Devuelve los balances disponibles en la cuenta de Futures.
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
            logger.error(f"Binance API error al obtener balances de Futures: {e}")
            return {}
        except BinanceRequestException as e:
            logger.error(f"Error de red al obtener balances de Futures: {e}")
            return {}
        except Exception as e:
            logger.error(f"Error inesperado al obtener balances de Futures: {e}")
            return {}

    def withdraw_funds(self,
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

        Args:
            asset (str): The cryptocurrency symbol to withdraw (e.g., "USDT", "BTC").
            amount (Decimal): The amount to withdraw.
            address (str): The recipient's cryptocurrency address.
            network (Optional[str]): The withdrawal network (e.g., "ETH", "BSC", "TRX").
                                      If not provided, Binance might choose a default or require it for certain assets.
            address_tag (Optional[str]): Memo or tag required for some cryptocurrencies (e.g., XRP, XLM).

        Returns:
            Optional[Dict]: The withdrawal response dictionary from Binance if successful, None otherwise.
        """
        params: Dict[str, Union[str, float]] = {
            'asset': asset,
            'address': address,
            'amount': float(amount)  # Binance API often expects float for quantities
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

# Example usage (for testing purposes, not part of the final bot logic)
if __name__ == "__main__":
    # Ensure .env is loaded (config.py handles this)
    # Mock some config values for standalone testing if needed,
    # but in a real scenario, config.py would have loaded them.
    # For this file to run standalone, you would need BINANCE_API_KEY
    # and BINANCE_API_SECRET present in your .env file.
    
    try:
        binance_api = BinanceAPI()

        # Test balance check
        print("\n--- Checking Balances ---")
        balances = binance_api.get_all_balances()
        if balances:
            for asset, amount in balances.items():
                print(f"{asset}: {amount}")
        else:
            print("Failed to get balances.")

        
        # Consultar solo BTC
        btc_balance = balances.get("BTC")
        if btc_balance:
            print(f"BTC Balance: {btc_balance}")
        else:
            print("No BTC balance found.")
    except Exception as e:
        print(f"Errgeor inicializando BinanceAPI: {e}")

        # Test placing a market buy order (DANGER: This will execute a real trade!)
        # print("\n--- Placing Test Order (DANGER: LIVE TRADE) ---")
        # # Make sure you have enough USDT and replace with a small, testable quantity
        # try:
        #     # Attempt to buy a very small amount of BTC with USDT
        #     # Ensure your account meets Binance's minimum order size (e.g., min trade value of 10 USDT for BTCUSDT)
        #     # For testing, ensure quantity is above min order size. E.g., 0.0001 BTC if BTC is ~30k, that's 3 USDT.
        #     # Adjust symbol and quantity as per your test environment and risk tolerance.
        #     test_order_quantity = Decimal("0.00002") # Example, adjust as per minimum lot size for BTC
        #     test_symbol = "BTCUSDT"
        #     print(f"Attempting to place a MARKET BUY order for {test_order_quantity} {test_symbol}")
        #     # test_order = binance_api.place_spot_order(
        #     #     symbol=test_symbol,
        #     #     side=Client.SIDE_BUY,
        #     #     order_type=Client.ORDER_TYPE_MARKET,
        #     #     quantity=test_order_quantity
        #     # )
        #     # if test_order:
        #     #     print(f"Market BUY order successful: {test_order}")
        #     # else:
        #     #     print("Market BUY order failed.")
        #     print("Market BUY order functionality is commented out for safety.")
        # except Exception as e:
        #     print(f"Error during test order placement: {e}")

        # Test withdrawal (DANGER: This will attempt a real withdrawal!)
        # print("\n--- Testing Withdrawal (DANGER: LIVE WITHDRAWAL) ---")
        # # This requires a whitelisted address and the correct network.
        # # Replace with actual test values.
        # # test_withdrawal_asset = "USDT"
        # # test_withdrawal_amount = Decimal("10.0") # Adjust to a small amount
        # # test_withdrawal_address = "YOUR_WHITELISTED_USDT_ADDRESS"
        # # test_withdrawal_network = "TRX" # Example: TRC20 network for USDT
        # #
        # # print(f"Attempting to withdraw {test_withdrawal_amount} {test_withdrawal_asset} to {test_withdrawal_address} via {test_withdrawal_network}")
        # # # withdrawal_result = binance_api.withdraw_funds(
        # # #     asset=test_withdrawal_asset,
        # # #     amount=test_withdrawal_amount,
        # # #     address=test_withdrawal_address,
        # # #     network=test_withdrawal_network
        # # # )
        # # # if withdrawal_result:
        # # #     print(f"Withdrawal request successful: {withdrawal_result}")
        # # # else:
        # # #     print("Withdrawal request failed.")
        # print("Withdrawal functionality is commented out for safety and requires whitelisted addresses.")

    except ConnectionError:
        print("Application stopped due to Binance API connection issues.")
    except ValueError as ve:
        print(f"Configuration error: {ve}")
    except Exception as e:
        print(f"An unhandled error occurred: {e}")