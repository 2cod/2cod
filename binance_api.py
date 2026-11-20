import logging
from typing import Dict, Optional, Union, List, Tuple
from decimal import Decimal
from binance.client import Client
from binance.exceptions import BinanceAPIException, BinanceRequestException
import config
import pandas as pd
import json
import os
from pathlib import Path

logger = logging.getLogger(__name__)


class BinanceDataError(Exception):
    """Raised when Binance API returns an error response (not network failure).
    Contains error type and code for user-facing messages without secrets.
    """
    def __init__(self, error_type: str, code: int, message: str):
        self.error_type = error_type
        self.code = code
        self.message = message
        super().__init__(f"{error_type} (code {code}): {message}")


class ExchangeFilters:
    """Cache for exchange filters (LOT_SIZE, PRICE_FILTER, MIN_NOTIONAL)."""
    
    def __init__(self):
        self._cache: Dict[str, Dict] = {}
    
    def get_filters(self, client: Client, symbol: str) -> Dict:
        if symbol not in self._cache:
            try:
                info = client.get_symbol_info(symbol)
                if info:
                    filters = {f['filterType']: f for f in info.get('filters', [])}
                    self._cache[symbol] = filters
            except Exception as e:
                logger.warning(f"Could not fetch filters for {symbol}: {e}")
                self._cache[symbol] = {}
        return self._cache.get(symbol, {})
    
    def validate_quantity(self, client: Client, symbol: str, quantity: float) -> Tuple[float, Optional[str]]:
        """Validate and adjust quantity to match LOT_SIZE filter."""
        filters = self.get_filters(client, symbol)
        lot_size = filters.get('LOT_SIZE')
        if not lot_size:
            return quantity, None
        
        step_size = float(lot_size.get('stepSize', 0))
        min_qty = float(lot_size.get('minQty', 0))
        max_qty = float(lot_size.get('maxQty', float('inf')))
        
        if quantity < min_qty:
            return 0, f"Quantity {quantity} below minimum {min_qty}"
        if quantity > max_qty:
            return 0, f"Quantity {quantity} exceeds maximum {max_qty}"
        
        # Round to step size
        if step_size > 0:
            precision = len(str(step_size).split('.')[-1].rstrip('0'))
            adjusted = round(round(quantity / step_size) * step_size, precision)
            return adjusted, None
        return quantity, None
    
    def validate_price(self, client: Client, symbol: str, price: float) -> Tuple[float, Optional[str]]:
        """Validate and adjust price to match PRICE_FILTER."""
        filters = self.get_filters(client, symbol)
        price_filter = filters.get('PRICE_FILTER')
        if not price_filter:
            return price, None
        
        tick_size = float(price_filter.get('tickSize', 0))
        min_price = float(price_filter.get('minPrice', 0))
        max_price = float(price_filter.get('maxPrice', float('inf')))
        
        if price < min_price:
            return 0, f"Price {price} below minimum {min_price}"
        if price > max_price:
            return 0, f"Price {price} exceeds maximum {max_price}"
        
        if tick_size > 0:
            precision = len(str(tick_size).split('.')[-1].rstrip('0'))
            adjusted = round(round(price / tick_size) * tick_size, precision)
            return adjusted, None
        return price, None
    
    def validate_notional(self, client: Client, symbol: str, quantity: float, price: float) -> Optional[str]:
        """Validate order meets MIN_NOTIONAL requirement."""
        filters = self.get_filters(client, symbol)
        min_notional = filters.get('MIN_NOTIONAL')
        if not min_notional:
            return None
        
        min_notional_val = float(min_notional.get('minNotional', 0))
        notional = quantity * price
        if notional < min_notional_val:
            return f"Order notional {notional:.2f} below minimum {min_notional_val}"
        return None


_exchange_filters = ExchangeFilters()


class BinanceAPI:
    def __init__(self):
        """
        Initializes the BinanceAPI client using API keys from the config module.
        Uses testnet if config.BINANCE_TESTNET is True.
        """
        if not config.API_KEY or not config.API_SECRET:
            raise ValueError("Binance API keys (API_KEY, API_SECRET) must be set in config.")
        
        try:
            self.client = Client(config.API_KEY, config.API_SECRET, testnet=config.BINANCE_TESTNET)
            self.client.ping()
            mode = "TESTNET" if config.BINANCE_TESTNET else "REAL"
            logger.info(f"Successfully connected to Binance API ({mode}).")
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

            if config.USE_CLOSED_CANDLES_ONLY and len(df) > 0:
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
        """Fetches the current ticker price for a given trading pair."""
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
        """Returns all non-zero balances for the account (free + locked).
        
        Raises:
            BinanceDataError: If Binance API returns an error response.
        """
        try:
            account_info = self.client.get_account()
            balances = {}
            for asset in account_info['balances']:
                free_balance = Decimal(asset['free'])
                locked_balance = Decimal(asset['locked'])
                total_balance = free_balance + locked_balance
                if total_balance > 0:
                    balances[asset['asset']] = total_balance
            return balances
        except BinanceAPIException as e:
            logger.error(f"Binance API error getting balances: {e}")
            raise BinanceDataError("BinanceAPIException", e.code, str(e))
        except BinanceRequestException as e:
            logger.error(f"Network error getting balances: {e}")
            raise BinanceDataError("BinanceRequestException", -1, str(e))
        except Exception as e:
            logger.error(f"Unexpected error getting balances: {e}")
            raise BinanceDataError("Exception", -1, str(e))

    def get_futures_balances(self) -> Dict[str, Decimal]:
        """Returns all non-zero balances for the Futures account.
        
        Raises:
            BinanceDataError: If Binance API returns an error response.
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
            raise BinanceDataError("BinanceAPIException", e.code, str(e))
        except BinanceRequestException as e:
            logger.error(f"Network error getting futures balances: {e}")
            raise BinanceDataError("BinanceRequestException", -1, str(e))
        except Exception as e:
            logger.error(f"Unexpected error getting futures balances: {e}")
            raise BinanceDataError("Exception", -1, str(e))

    def get_total_account_value_usdt(self) -> Decimal:
        """
        Calculate total account value in USDT by converting all assets.
        Uses current prices for conversion.
        Includes both free and locked balances.
        
        Raises:
            BinanceDataError: If get_all_balances fails with Binance API error,
                             or if price cannot be obtained for a held asset.
        """
        total_usdt = Decimal('0')
        balances = self.get_all_balances()  # Let BinanceDataError propagate
        
        for asset, amount in balances.items():
            if asset == 'USDT':
                total_usdt += amount
            else:
                # Try to get price in USDT
                symbol = f"{asset}USDT"
                ticker = self.get_symbol_ticker(symbol)
                if ticker and 'price' in ticker:
                    price = Decimal(str(ticker['price']))
                    total_usdt += amount * price
                else:
                    logger.error(f"No USDT pair for {asset}, cannot calculate total account value")
                    raise BinanceDataError("NoPriceData", -1, f"No USDT pair for asset {asset}")
        
        return total_usdt

    def validate_order_params(self, symbol: str, quantity: float, price: Optional[float] = None) -> Tuple[float, Optional[float], Optional[str]]:
        """Validate and adjust order parameters against exchange filters."""
        try:
            # Validate quantity
            adj_qty, err = _exchange_filters.validate_quantity(self.client, symbol, quantity)
            if err:
                return 0, None, err
            
            # Validate price if provided
            adj_price = price
            if price is not None:
                adj_price, err = _exchange_filters.validate_price(self.client, symbol, price)
                if err:
                    return 0, None, err
            
            # Validate notional if both provided
            if adj_price is not None:
                err = _exchange_filters.validate_notional(self.client, symbol, adj_qty, adj_price)
                if err:
                    return 0, None, err
            
            return adj_qty, adj_price, None
        except Exception as e:
            logger.error(f"Error validating order params for {symbol}: {e}")
            return 0, None, str(e)

    def place_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        order_type: str = "MARKET",
        price: Optional[float] = None,
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None,
        market: str = "spot"
    ) -> Optional[Dict]:
        """
        Centralized order placement with validation.
        Blocks futures orders. Places OCO for stop loss / take profit on spot.
        """
        # Block futures orders
        if market == "futures":
            logger.error(f"Futures order blocked for {symbol} {side}")
            return {"error": "Futures orders are not allowed. Use spot market only."}
        
        # Validate parameters
        adj_qty, adj_price, err = self.validate_order_params(symbol, quantity, price)
        if err:
            logger.error(f"Order validation failed: {err}")
            return {"error": err}
        
        try:
            if order_type == "MARKET":
                # For market orders, use quoteOrderQty for BUY to specify USDT amount
                if side == "BUY":
                    # Convert quantity to quoteOrderQty if it's a USDT amount
                    order = self.client.create_order(
                        symbol=symbol,
                        side=side,
                        type=Client.ORDER_TYPE_MARKET,
                        quoteOrderQty=round(quantity, 2) if side == "BUY" else None,
                        quantity=f"{adj_qty:f}" if side == "SELL" else None
                    )
                else:
                    order = self.client.create_order(
                        symbol=symbol,
                        side=side,
                        type=Client.ORDER_TYPE_MARKET,
                        quantity=f"{adj_qty:f}"
                    )
            elif order_type == "LIMIT":
                if adj_price is None:
                    return {"error": "Price required for LIMIT order"}
                order = self.client.create_order(
                    symbol=symbol,
                    side=side,
                    type=Client.ORDER_TYPE_LIMIT,
                    timeInForce=Client.TIME_IN_FORCE_GTC,
                    quantity=f"{adj_qty:f}",
                    price=f"{adj_price:f}"
                )
            else:
                return {"error": f"Unsupported order type: {order_type}"}
            
            logger.info(f"Order placed: {order}")
            
            # Place OCO for stop loss / take profit on spot market orders (BUY only)
            oco_result = None
            if market == "spot" and order_type == "MARKET" and (stop_loss or take_profit):
                if side == "BUY":
                    oco_result = self._place_oco_order(symbol, side, adj_qty, stop_loss, take_profit)
                else:
                    # SELL in spot: no OCO (no shorts in spot). Ignore SL/TP.
                    if stop_loss or take_profit:
                        logger.warning(f"Ignoring stop_loss/take_profit for SELL spot order on {symbol}")
            
            # Include OCO result in response
            if oco_result is not None:
                if isinstance(oco_result, dict) and 'error' in oco_result:
                    order['oco_error'] = oco_result['error']
                elif oco_result is False:
                    order['oco_error'] = 'OCO placement failed'
                else:
                    order['oco_placed'] = True
            
            return order
            
        except BinanceAPIException as e:
            logger.error(f"Binance API error placing order: {e}")
            return {"error": str(e)}
        except BinanceRequestException as e:
            logger.error(f"Network error placing order: {e}")
            return {"error": str(e)}
        except Exception as e:
            logger.error(f"Unexpected error placing order: {e}")
            return {"error": str(e)}

    def _place_oco_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        stop_loss: Optional[float],
        take_profit: Optional[float]
    ) -> Union[Dict, bool]:
        """Place OCO order for stop loss and take profit (spot only, BUY only).
        
        Returns:
            Dict with order info on success
            Dict with 'error' key on Binance API error
            False on unexpected error
        """
        if side != "BUY":
            raise ValueError("_place_oco_order only supports BUY side (SELL OCO for long protection)")
        
        # Require both stop_loss and take_profit for OCO
        if take_profit and not stop_loss:
            logger.error("OCO rejected: take_profit provided without stop_loss. OCO requires both.")
            return {"error": "OCO requires both stop_loss and take_profit"}
        
        try:
            # For BUY orders: stop_loss is SELL stop, take_profit is SELL limit
            oco_side = "SELL"
            
            params = {
                'symbol': symbol,
                'side': oco_side,
                'quantity': f"{quantity:f}",
            }
            
            if stop_loss:
                params['stopPrice'] = f"{stop_loss:f}"
                
                # Calculate stopLimitPrice with offset (slightly below stopPrice for SELL stop)
                # This ensures the limit order has a chance to fill after trigger
                offset_pct = config.STOP_LIMIT_OFFSET_PCT
                stop_limit_price = stop_loss * (1 - offset_pct)
                params['stopLimitPrice'] = f"{stop_limit_price:f}"
                params['stopLimitTimeInForce'] = 'GTC'
            
            if take_profit:
                params['price'] = f"{take_profit:f}"
            
            oco_order = self.client.create_oco_order(**params)
            logger.info(f"OCO order placed: {oco_order}")
            return oco_order
        except BinanceAPIException as e:
            logger.error(f"Binance API error placing OCO order: {e}")
            return {"error": str(e)}
        except BinanceRequestException as e:
            logger.error(f"Network error placing OCO order: {e}")
            return {"error": str(e)}
        except Exception as e:
            logger.error(f"Unexpected error placing OCO order: {e}")
            return False

    def cancel_open_entry_orders(self, symbol: Optional[str] = None) -> List[Dict]:
        """Cancel only ENTRY orders (pending limit/stop), NOT protective SL/TP."""
        try:
            if symbol:
                orders = self.client.get_open_orders(symbol=symbol)
            else:
                orders = self.client.get_open_orders()
            
            cancelled = []
            for order in orders:
                # Only cancel ENTRY orders (LIMIT, STOP_LOSS_LIMIT, TAKE_PROFIT_LIMIT)
                # NOT OCO orders or protective stops
                order_type = order.get('type', '')
                if order_type in ('LIMIT', 'STOP_LOSS_LIMIT', 'TAKE_PROFIT_LIMIT'):
                    try:
                        result = self.client.cancel_order(symbol=order['symbol'], orderId=order['orderId'])
                        cancelled.append(result)
                        logger.info(f"Cancelled entry order: {result}")
                    except Exception as e:
                        logger.error(f"Failed to cancel order {order['orderId']}: {e}")
            
            return cancelled
        except Exception as e:
            logger.error(f"Error cancelling entry orders: {e}")
            return []

    def get_open_oco_orders(self, symbol: Optional[str] = None) -> List[Dict]:
        """
        Get open OCO orders for a symbol.
        OCO orders can be identified by:
        - orderListId present (for OCO list)
        - type being 'STOP_LOSS_LIMIT' or 'TAKE_PROFIT_LIMIT' with stopPrice set
        - or by checking if it's part of an OCO list
        
        Args:
            symbol: Trading pair symbol (optional)
            
        Returns:
            List of OCO order dicts
        """
        try:
            if symbol:
                orders = self.client.get_open_orders(symbol=symbol)
            else:
                orders = self.client.get_open_orders()
            
            oco_orders = []
            for order in orders:
                # Detect OCO orders:
                # 1. Has orderListId (Binance OCO list ID)
                # 2. Type is STOP_LOSS_LIMIT with stopPrice (stop leg of OCO)
                # 3. Type is TAKE_PROFIT_LIMIT with stopPrice (TP leg of OCO)
                order_type = order.get('type', '')
                has_order_list_id = 'orderListId' in order and order['orderListId'] != -1
                has_stop_price = order.get('stopPrice') is not None and float(order.get('stopPrice', 0)) > 0
                
                is_oco = (
                    has_order_list_id or
                    (order_type in ('STOP_LOSS_LIMIT', 'TAKE_PROFIT_LIMIT') and has_stop_price)
                )
                
                if is_oco:
                    oco_orders.append(order)
            
            return oco_orders
            
        except Exception as e:
            logger.error(f"Error getting open OCO orders: {e}")
            return []

    def get_current_price(self, symbol: str) -> Optional[float]:
        """Get current price for slippage check."""
        ticker = self.get_symbol_ticker(symbol)
        if ticker and 'price' in ticker:
            return float(ticker['price'])
        return None

    def get_deposit_withdraw_history(
        self,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        asset: Optional[str] = None,
        type_filter: Optional[str] = None  # 'deposit' or 'withdraw'
    ) -> List[Dict]:
        """
        Get deposit and withdrawal history for daily loss adjustment.
        
        Args:
            start_time: Start timestamp in milliseconds
            end_time: End timestamp in milliseconds
            asset: Asset symbol filter (optional)
            type_filter: 'deposit' or 'withdraw' (optional)
            
        Returns:
            List of deposit/withdrawal records with amount, asset, status, timestamp
            
        Raises:
            BinanceDataError: If deposit/withdraw history cannot be fetched.
        """
        try:
            deposits = []
            withdraws = []
            
            # Get deposits
            if type_filter is None or type_filter == 'deposit':
                deposit_history = self.client.get_deposit_history(
                    coin=asset,
                    startTime=start_time,
                    endTime=end_time
                )
                for d in deposit_history:
                    d['type'] = 'deposit'
                    d['asset'] = d.get('coin', '')
                    d['amount'] = Decimal(str(d.get('amount', 0)))
                    d['status'] = d.get('status', '')
                    d['timestamp'] = d.get('insertTime', 0)
                deposits = deposit_history
            
            # Get withdrawals
            if type_filter is None or type_filter == 'withdraw':
                withdraw_history = self.client.get_withdraw_history(
                    coin=asset,
                    startTime=start_time,
                    endTime=end_time
                )
                for w in withdraw_history:
                    w['type'] = 'withdraw'
                    w['asset'] = w.get('coin', '')
                    w['amount'] = Decimal(str(w.get('amount', 0)))
                    w['status'] = w.get('status', '')
                    w['timestamp'] = w.get('applyTime', 0)
                withdraws = withdraw_history
            
            all_records = deposits + withdraws
            # Sort by timestamp
            all_records.sort(key=lambda x: x.get('timestamp', 0))
            return all_records
            
        except BinanceAPIException as e:
            logger.error(f"Binance API error fetching deposit/withdraw history: {e}")
            raise BinanceDataError("BinanceAPIException", e.code, str(e))
        except BinanceRequestException as e:
            logger.error(f"Network error fetching deposit/withdraw history: {e}")
            raise BinanceDataError("BinanceRequestException", -1, str(e))
        except Exception as e:
            logger.error(f"Unexpected error fetching deposit/withdraw history: {e}")
            raise BinanceDataError("Exception", -1, str(e))

    def get_open_positions(self, min_value_usdt: Optional[float] = None) -> Dict[str, Dict]:
        """
        Get open positions (non-USDT assets with USDT value above min threshold).
        
        Definition of "open position":
        - Asset != USDT
        - Total balance (free + locked) > 0
        - USDT value = total_balance * current_price > min_value_usdt
        
        Args:
            min_value_usdt: Minimum USDT value to consider as open position (default from config)
            
        Returns:
            Dict of asset -> {amount, usdt_value, price}
            
        Raises:
            BinanceDataError: If get_all_balances fails with Binance API error,
                             or if price cannot be obtained for a held asset.
        """
        if min_value_usdt is None:
            min_value_usdt = config.MIN_POSITION_VALUE_USDT
            
        balances = self.get_all_balances()  # Let BinanceDataError propagate
        positions = {}
        
        for asset, total_amount in balances.items():
            if asset == 'USDT' or total_amount <= 0:
                continue
            
            # Get current price in USDT
            symbol = f"{asset}USDT"
            ticker = self.get_symbol_ticker(symbol)
            if not ticker or 'price' not in ticker:
                logger.error(f"No USDT pair for {asset}, cannot value position")
                raise BinanceDataError("NoPriceData", -1, f"No USDT pair for asset {asset}")
            
            price = Decimal(str(ticker['price']))
            usdt_value = total_amount * price
            
            if usdt_value >= min_value_usdt:
                positions[asset] = {
                    'amount': total_amount,
                    'usdt_value': usdt_value,
                    'price': price
                }
                logger.debug(f"Open position: {asset} = {total_amount} (${usdt_value:.2f} USDT)")
        
        logger.info(f"Open positions ({len(positions)}): {list(positions.keys())}")
        return positions

    def get_order_history(
        self,
        symbol: str,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 50
    ) -> List[Dict]:
        """
        Get order history for a symbol (for cooldown detection).
        
        Args:
            symbol: Trading pair symbol
            start_time: Start timestamp in milliseconds
            end_time: End timestamp in milliseconds
            limit: Maximum number of orders to return
            
        Returns:
            List of order records with status, side, type, executedQty, price, time
        """
        try:
            orders = self.client.get_all_orders(
                symbol=symbol,
                startTime=start_time,
                endTime=end_time,
                limit=limit
            )
            
            # Filter filled orders only
            filled_orders = [
                o for o in orders 
                if o.get('status') == 'FILLED' and float(o.get('executedQty', 0)) > 0
            ]
            
            # Sort by time descending
            filled_orders.sort(key=lambda x: x.get('time', 0), reverse=True)
            
            return filled_orders
            
        except Exception as e:
            logger.error(f"Error fetching order history for {symbol}: {e}")
            return []

    def check_stop_loss_filled_recently(
        self,
        symbol: str,
        cooldown_hours: float
    ) -> bool:
        """
        Check if a stop loss order was filled for this symbol within cooldown window.
        Detects stop loss fills by looking for SELL orders that filled below market price
        or orders with stopPrice set.
        
        Args:
            symbol: Trading pair symbol
            cooldown_hours: Cooldown window in hours
            
        Returns:
            True if stop loss was filled within cooldown window
        """
        try:
            cooldown_ms = int(cooldown_hours * 3600 * 1000)
            start_time = int(time.time() * 1000) - cooldown_ms
            
            orders = self.get_order_history(symbol, start_time=start_time)
            
            for order in orders:
                # Check if it's a filled SELL order that could be a stop loss
                if order.get('side') == 'SELL' and order.get('status') == 'FILLED':
                    # Check if it has stopPrice (stop loss order)
                    if order.get('stopPrice') and float(order.get('stopPrice', 0)) > 0:
                        logger.info(f"Stop loss fill detected for {symbol}: order {order.get('orderId')}")
                        return True
                    
                    # Alternative: check if order type indicates stop loss
                    order_type = order.get('type', '')
                    if 'STOP' in order_type.upper():
                        logger.info(f"Stop loss fill detected for {symbol} (type={order_type}): order {order.get('orderId')}")
                        return True
            
            return False
        
        except Exception as e:
            logger.error(f"Error checking stop loss history for {symbol}: {e}")
            return False

    # Keep existing methods for compatibility


if __name__ == "__main__":
    try:
        binance_api = BinanceAPI()
        print(f"\n--- Checking Balances ({'TESTNET' if config.BINANCE_TESTNET else 'REAL'}) ---")
        balances = binance_api.get_all_balances()
        if balances:
            for asset, amount in balances.items():
                print(f"{asset}: {amount}")
        else:
            print("Failed to get balances.")
    except Exception as e:
        print(f"Error inicializando BinanceAPI: {e}")

    print("\n--- BinanceAPI demonstration complete ---")