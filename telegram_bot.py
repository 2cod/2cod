#!/usr/bin/env python3
"""
Telegram bot for managing Binance trading via Telegram commands.

This module defines the TelegramBot class which handles Telegram commands
and interacts with the Binance API for trading operations.
"""

import asyncio
import json
import logging
import os
import sys
import tempfile
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple, Callable
from decimal import Decimal
from zoneinfo import ZoneInfo

# telegram bot library
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, ContextTypes, CallbackQueryHandler

# Project imports
import config
from binance_api import BinanceAPI, BinanceDataError
from kronos import kronos_small

# Configure logging
logging.basicConfig(level=config.LOG_LEVEL, format=config.LOG_FORMAT)
logger = logging.getLogger(__name__)

# Audit logger (no secrets)
audit_logger = logging.getLogger("audit")
audit_logger.setLevel(logging.INFO)
audit_log_path = os.environ.get("AUDIT_LOG_PATH", "audit.log")
audit_handler = logging.FileHandler(audit_log_path)
audit_handler.setFormatter(logging.Formatter('%(asctime)s - %(message)s'))
audit_logger.addHandler(audit_handler)
audit_logger.propagate = False

# Signal constants
SIGNAL_BUY = "BUY ✅"
SIGNAL_SELL = "SELL ❌"
SIGNAL_HOLD = "⚠️ Observación"

# Order confirmation timeout (seconds)
CONFIRMATION_TIMEOUT = 60

# Timezone helper
def get_configured_timezone():
    """Get timezone from config, fallback to UTC-7 (America/Tijuana)."""
    try:
        return ZoneInfo(config.DAILY_LOSS_TIMEZONE)
    except Exception:
        return timezone(timedelta(hours=-7))  # America/Tijuana = UTC-7


async def send_message(update: Update, text: str, parse_mode: Optional[str] = None) -> None:
    """Send message with configured max length and parse mode."""
    if parse_mode is None:
        parse_mode = config.TELEGRAM_PARSE_MODE
    max_len = config.TELEGRAM_MAX_MESSAGE_LEN
    # Split message if too long
    if len(text) > max_len:
        # Split into chunks
        for i in range(0, len(text), max_len):
            chunk = text[i:i+max_len]
            if update.message:
                await update.message.reply_text(chunk, parse_mode=parse_mode)
            elif update.callback_query:
                await update.callback_query.edit_message_text(chunk, parse_mode=parse_mode)
    else:
        if update.message:
            await update.message.reply_text(text, parse_mode=parse_mode)
        elif update.callback_query:
            await update.callback_query.edit_message_text(text, parse_mode=parse_mode)


# Global state for pending orders (in-memory, also persisted)
pending_orders: Dict[str, Dict] = {}


def admin_only(handler: Callable) -> Callable:
    """Decorator to restrict command/callback to admin only."""
    async def wrapper(self: 'TelegramBot', update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user_id = update.effective_user.id if update.effective_user else None
        if user_id != self.admin_id:
            mode_str = "[REAL]" if self.mode_real else "[TESTNET]"
            logger.warning(f"{mode_str} Acceso denegado: user={user_id} cmd={getattr(update.message, 'text', getattr(update.callback_query, 'data', 'callback'))}")
            if update.message:
                await update.message.reply_text("🚫 Acceso denegado. Solo el administrador puede usar este bot.")
            elif update.callback_query:
                await update.callback_query.answer("🚫 Acceso denegado", show_alert=True)
            # Audit log unauthorized attempt
            self._audit_log("UNAUTHORIZED_ATTEMPT", "", "", 0, "REJECTED", f"user={user_id}")
            return
        return await handler(self, update, context)
    return wrapper


class TelegramBot:
    """
    Telegram bot for Binance trading with security protections.
    All orders require admin confirmation. Futures trading blocked.
    """

    def __init__(self, trading_enabled: bool = False):
        """
        Initialize the Telegram bot.
        
        Args:
            trading_enabled: Must be False at startup. Use /reanudar to enable.
        """
        # Validate config
        if not config.TELEGRAM_TOKEN:
            raise ValueError("Telegram bot token (TELEGRAM_TOKEN) must be set in config.")
        if config.TELEGRAM_ADMIN_ID <= 0:
            raise ValueError("Telegram admin ID (TELEGRAM_ADMIN_ID) must be set in config for security.")
        
        self.admin_id = config.TELEGRAM_ADMIN_ID
        self.trading_enabled = trading_enabled  # Must be False at startup
        self.mode_real = False  # Testnet by default, requires /mode real each session
        
        # State persistence
        self.state_file = Path(config.STATE_FILE)
        self._load_state()
        
        # Ensure trading starts disabled
        self.trading_enabled = False
        
        # Binance API
        self.binance_api = BinanceAPI()
        
        # Application setup
        self.application = Application.builder().token(config.TELEGRAM_TOKEN).build()
        
        # Command handlers (all protected by @admin_only)
        self.application.add_handler(CommandHandler("start", self.start))
        self.application.add_handler(CommandHandler("balance", self.balance))
        self.application.add_handler(CommandHandler("buy", self.buy_cmd))
        self.application.add_handler(CommandHandler("sell", self.sell_cmd))
        self.application.add_handler(CommandHandler("price", self.price))
        self.application.add_handler(CommandHandler("stocks", self.stocks))
        self.application.add_handler(CommandHandler("market", self.market))
        self.application.add_handler(CommandHandler("backtest", self.run_backtest))
        self.application.add_handler(CommandHandler("stop", self.stop_cmd))
        self.application.add_handler(CommandHandler("reanudar", self.resume_cmd))
        self.application.add_handler(CommandHandler("mode", self.mode_cmd))
        self.application.add_handler(CommandHandler("estado", self.status_cmd))
        
        # Callback query handler for confirmations
        self.application.add_handler(CallbackQueryHandler(self.handle_callback))
        
        server_mode = "REAL" if not config.BINANCE_TESTNET else "TESTNET"
        logger.info(f"Telegram Bot initialized. Servidor Binance: {server_mode}. Mode: {'REAL' if self.mode_real else 'TESTNET'}. Trading: {'ON' if self.trading_enabled else 'OFF'}.")

    # ==================== STATE PERSISTENCE ====================
    
    def _load_state(self) -> None:
        """Load persistent state from JSON file (atomic read)."""
        if self.state_file.exists():
            try:
                with open(self.state_file, 'r') as f:
                    data = json.load(f)
                
                # Check if state file has trading_enabled=true (should be forced OFF)
                saved_trading = data.get('trading_enabled', False)
                saved_mode_real = data.get('mode_real', False)
                
                # Restore state
                self.trading_enabled = False  # Always start with trading disabled
                self.mode_real = False  # Never persist real mode across restarts
                self.daily_loss_base = data.get('daily_loss_base')
                self.daily_loss_date = data.get('daily_loss_date')
                self.orders_today = data.get('orders_today', 0)
                self.orders_date = data.get('orders_date')
                self.cooldowns = data.get('cooldowns', {})  # symbol -> timestamp
                self.daily_loss_pct = data.get('daily_loss_pct', 0.0)
                
                # Log explicitly if state file had trading enabled
                if saved_trading:
                    logger.info("State loaded (trading forced OFF at startup)")
                else:
                    logger.info(f"State loaded: trading=OFF")
            except (json.JSONDecodeError, KeyError) as e:
                logger.error(f"State file corrupt: {e}. Starting with trading DISABLED.")
                self._reset_state()
        else:
            self._reset_state()
    
    def _reset_state(self) -> None:
        """Reset to safe defaults."""
        self.trading_enabled = False
        self.mode_real = False
        self.daily_loss_base = None
        self.daily_loss_date = None
        self.orders_today = 0
        self.orders_date = None
        self.cooldowns = {}
        self.daily_loss_pct = 0.0
    
    def _save_state(self) -> None:
        """Save state atomically (temp file + rename)."""
        data = {
            'trading_enabled': self.trading_enabled,
            'mode_real': False,  # Never persist real mode
            'daily_loss_base': float(self.daily_loss_base) if self.daily_loss_base else None,
            'daily_loss_date': self.daily_loss_date,
            'orders_today': self.orders_today,
            'orders_date': self.orders_date,
            'cooldowns': self.cooldowns,
            'daily_loss_pct': self.daily_loss_pct,
            'updated_at': datetime.now(timezone.utc).isoformat()
        }
        
        try:
            # Atomic write: temp file + rename
            with tempfile.NamedTemporaryFile(
                mode='w', 
                dir=self.state_file.parent, 
                delete=False,
                suffix='.tmp'
            ) as tmp:
                json.dump(data, tmp)
                tmp_path = tmp.name
            
            os.replace(tmp_path, self.state_file)
        except Exception as e:
            logger.error(f"Failed to save state: {e}")
    
    def _audit_log(self, action: str, symbol: str, side: str, quantity: float, 
                   result: str, error: str = "") -> None:
        """Log audit entry without secrets, with mode prefix."""
        mode_str = "[REAL]" if not config.BINANCE_TESTNET else "[TESTNET]"
        audit_logger.info(
            f"{mode_str} action={action} symbol={symbol} side={side} qty={quantity} "
            f"result={result} error={error or 'none'} user={self.admin_id}"
        )
    
    def _audit_log_event(self, event: str, details: str = "") -> None:
        """Log general audit event with mode prefix."""
        mode_str = "[REAL]" if not config.BINANCE_TESTNET else "[TESTNET]"
        audit_logger.info(f"[EVENT] {mode_str} {event} {details}".strip())

    # ==================== ADMIN CHECK ====================
    
    def _is_admin(self, user_id: int) -> bool:
        return user_id == self.admin_id

    async def _send_unauthorized(self, update: Update) -> None:
        if update.message:
            await update.message.reply_text("🚫 Acceso denegado. Solo el administrador puede usar este bot.")
        elif update.callback_query:
            await update.callback_query.answer("🚫 Acceso denegado", show_alert=True)
        _uid = update.effective_user.id if update.effective_user else "unknown"
        logger.warning(f"Unauthorized access attempt by user ID: {_uid}")
        self._audit_log("UNAUTHORIZED_ATTEMPT", "", "", 0, "REJECTED", f"user={_uid}")

    # ==================== CORE COMMANDS ====================
    
    @admin_only
    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handles the /start command."""
        if update.message:
            server_mode = "REAL" if not config.BINANCE_TESTNET else "TESTNET"
            trading = "ACTIVADO" if self.trading_enabled else "DESACTIVADO"
            await update.message.reply_text(
                f"🤖 Binance Trading Bot\n"
                f"Modo: {server_mode}\n"
                f"Trading: {trading}\n\n"
                "Comandos disponibles:\n"
                "/balance - Ver balances\n"
                "/buy <SYMBOL> <CANTIDAD> - Comprar (con confirmación)\n"
                "/sell <SYMBOL> <CANTIDAD> - Vender (con confirmación)\n"
                "/price <SYMBOL> - Precio actual\n"
                "/stocks - Lista acciones tokenizadas\n"
                "/market - Reporte técnico multi-timeframe\n"
                "/backtest - Ejecutar backtest\n"
                "/stop - Detener trading (cancela órdenes entrada)\n"
                "/reanudar - Activar trading\n"
                "/mode real - Cambiar a modo REAL (requiere frase)\n"
                "/estado - Ver estado del bot\n\n"
                "⚠️ Solo el administrador puede operar. Trading inicia DESACTIVADO."
            )
        logger.info(f"User {update.effective_user.id} initiated /start")
        self._audit_log_event("START", f"user={update.effective_user.id}")

    @admin_only
    async def status_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Show bot status."""
        server_mode = "REAL" if not config.BINANCE_TESTNET else "TESTNET"
        trading = "ACTIVADO" if self.trading_enabled else "DESACTIVADO"
        
        # Calculate current daily loss
        loss_pct = await self._calculate_daily_loss_pct()
        
        msg = (
            f"📊 Estado del Bot\n"
            f"Modo: {server_mode}\n"
            f"Trading: {trading}\n"
            f"Pérdida diaria: {self.daily_loss_pct:.2f}% (límite: {config.MAX_DAILY_LOSS_PCT}%)\n"
            f"Órdenes hoy: {self.orders_today}/{config.MAX_ORDERS_PER_DAY}\n"
            f"Límite por orden: {config.MAX_ORDER_USDT} USDT\n"
            f"Máx posiciones: {config.MAX_OPEN_POSITIONS}\n"
            f"Máx pérdida diaria: {config.MAX_DAILY_LOSS_PCT}%\n"
        )
        
        if self.cooldowns:
            msg += "\n⏳ Enfriamientos activos:\n"
            for sym, ts in self.cooldowns.items():
                dt = datetime.fromtimestamp(ts, tz=timezone.utc)
                msg += f"  {sym}: hasta {dt.strftime('%H:%M')}\n"
        
        if update.message:
            await update.message.reply_text(msg)
        
        self._audit_log_event("STATUS_CHECK", f"user={update.effective_user.id}")

    # ==================== ADMIN-ONLY READ COMMANDS ====================
    
    @admin_only
    async def price(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not context.args:
            await update.message.reply_text("Uso: /price BTC o /price BTCUSDT")
            return
        
        symbol = context.args[0].upper()
        if not symbol.endswith("USDT"):
            symbol += "USDT"
        
        try:
            ticker = await asyncio.to_thread(self.binance_api.get_symbol_ticker, symbol)
            if not ticker or "price" not in ticker:
                await update.message.reply_text(f"No encontré la moneda {symbol}.")
                return
            await update.message.reply_text(f"Precio actual de {symbol}: {ticker['price']} USDT")
        except Exception as e:
            await update.message.reply_text(f"Error al obtener precio de {symbol}: {e}")
        
        self._audit_log_event("PRICE_CHECK", f"symbol={symbol} user={update.effective_user.id}")

    @admin_only
    async def balance(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        try:
            spot_balances = await asyncio.to_thread(self.binance_api.get_all_balances)
            
            # Skip futures in testnet (not supported by testnet API keys)
            if config.BINANCE_TESTNET:
                futures_balances = {}
                futures_note = "\n(Futures no disponible en testnet)"
            else:
                try:
                    futures_balances = await asyncio.to_thread(self.binance_api.get_futures_balances)
                    futures_note = ""
                except Exception as e:
                    logger.warning(f"Could not fetch futures balances: {e}")
                    futures_balances = {}
                    futures_note = "\n(Futures: error al consultar)"
            
            total_usdt = await asyncio.to_thread(self.binance_api.get_total_account_value_usdt)
            
            response = f"--- Spot ---\n"
            for asset, amount in spot_balances.items():
                response += f"{asset}: {amount}\n"
            if not spot_balances:
                response += "Sin balances Spot.\n"
            
            response += f"\n--- Futures ---{futures_note}\n"
            for asset, amount in futures_balances.items():
                response += f"{asset}: {amount}\n"
            if not futures_balances:
                response += "Sin balances Futures.\n"
            
            response += f"\n💰 Valor total cuenta: ~{total_usdt:.2f} USDT"
            
            await send_message(update, response)
        except BinanceDataError as e:
            await send_message(update, 
                f"⚠️ No se pudo consultar Binance ({e.error_type} código {e.code}). "
                f"Esto NO significa saldo 0."
            )
        except Exception as e:
            await send_message(update, f"Error al obtener balances: {e}")
        
        self._audit_log_event("BALANCE_CHECK", f"user={update.effective_user.id}")

    @admin_only
    async def stocks(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        symbols = config.FUTURES_MARKETS
        message = "📊 Acciones Tokenizadas (Futures - Solo lectura):\n"
        
        for symbol in symbols:
            try:
                ticker = await asyncio.to_thread(self.binance_api.get_symbol_ticker, symbol)
                if not ticker or "price" not in ticker:
                    message += f"{symbol}: ❌ No disponible\n"
                else:
                    message += f"{symbol}: {ticker['price']} USDT\n"
            except Exception:
                message += f"{symbol}: ❌ No disponible\n"
        
        message += "\n⚠️ Los futures son SOLO LECTURA. No se pueden operar."
        await update.message.reply_text(message)
        
        self._audit_log_event("STOCKS_CHECK", f"user={update.effective_user.id}")

    @admin_only
    async def market(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Multi-timeframe technical analysis (read-only)."""
        symbols_spot = config.SPOT_MARKETS
        symbols_futures = config.FUTURES_MARKETS
        
        msg = "📊 Reporte técnico multi-timeframe:\n\n"
        buy_candidates = []
        market_data_spot = []
        market_data_futures = []
        
        # Helper to check if symbol exists on the exchange
        async def check_symbol_available(symbol: str, market: str) -> bool:
            try:
                info = await asyncio.to_thread(
                    self.binance_api.client.get_symbol_info, symbol
                )
                return info is not None and info.get('status') == 'TRADING'
            except Exception:
                return False
        
        # Spot analysis
        msg += "--- Criptomonedas (Spot) ---\n"
        for symbol in set(symbols_spot):
            if not await check_symbol_available(symbol, "spot"):
                msg += f"{symbol}: ❌ No disponible en testnet\n"
                continue
                
            try:
                df_1h = await asyncio.to_thread(
                    self.binance_api.get_historical_data,
                    symbol, interval="1h", market="spot", limit=config.SPOT_CANDLE_LIMIT
                )
                df_4h = await asyncio.to_thread(
                    self.binance_api.get_historical_data,
                    symbol, interval="4h", market="spot", limit=config.SPOT_CANDLE_LIMIT
                )
                
                if df_1h is not None and df_4h is not None and not df_1h.empty and not df_4h.empty:
                    if len(df_1h) < config.MIN_CANDLES_EMA200 or len(df_4h) < config.MIN_CANDLES_EMA200:
                        msg += f"{symbol}: Datos insuficientes para EMA200\n"
                        continue
                    
                    result_text, result_data = kronos_small.analyze_symbol_multi(
                        df_1h=df_1h, df_4h=df_4h, symbol=symbol
                    )
                    msg += result_text + "\n"
                    
                    if SIGNAL_BUY in result_text:
                        buy_candidates.append(result_text)
                else:
                    msg += f"{symbol}: Error, DataFrame vacío\n"
            except Exception as e:
                msg += f"{symbol}: Error ({e})\n"
        
        # Futures (read-only)
        msg += "\n--- Acciones Tokenizadas (Futures - Solo lectura) ---\n"
        for symbol in set(config.FUTURES_MARKETS):
            if not await check_symbol_available(symbol, "futures"):
                msg += f"{symbol}: ❌ No disponible en testnet\n"
                continue
            
            try:
                df_15m = await asyncio.to_thread(
                    self.binance_api.get_historical_data,
                    symbol, interval="15m", market="futures", limit=config.FUTURES_CANDLE_LIMIT
                )
                df_1h = await asyncio.to_thread(
                    self.binance_api.get_historical_data,
                    symbol, interval="1h", market="futures", limit=config.FUTURES_CANDLE_LIMIT
                )
                df_4h = await asyncio.to_thread(
                    self.binance_api.get_historical_data,
                    symbol, interval="4h", market="futures", limit=config.FUTURES_CANDLE_LIMIT
                )
                
                if df_15m is not None and df_1h is not None and df_4h is not None:
                    if len(df_1h) < config.MIN_CANDLES_EMA200:
                        msg += f"{symbol}: Datos insuficientes\n"
                        continue
                    
                    result_text, result_data = kronos_small.analyze_symbol_multi(
                        df_15m, df_1h, df_4h, symbol
                    )
                    msg += result_text + "\n"
                else:
                    msg += f"{symbol}: Error al obtener datos\n"
            except Exception as e:
                msg += f"{symbol}: Error ({e})\n"
        
        # Buy candidates
        if buy_candidates:
            msg += "\n🔥 Señales BUY detectadas:\n"
            for c in buy_candidates:
                msg += f"{c}\n"
        else:
            msg += "\n⚠️ Sin señales BUY actuales."
        
        await send_message(update, msg)
        
        self._audit_log_event("MARKET_CHECK", f"user={update.effective_user.id}")

    # ==================== TRADING COMMANDS (PROTECTED) ====================
    
    @admin_only
    async def buy_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Start buy order flow with confirmation."""
        await self._start_order_flow(update, context, "BUY")

    @admin_only
    async def sell_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Start sell order flow with confirmation."""
        await self._start_order_flow(update, context, "SELL")

    async def _start_order_flow(self, update: Update, context: ContextTypes.DEFAULT_TYPE, side: str) -> None:
        """Start the order confirmation flow."""
        if not self.trading_enabled:
            await send_message(update, "🛑 Trading desactivado. Envía /reanudar para activar.")
            self._audit_log_event("ORDER_ATTEMPT_BLOCKED", f"side={side} trading_disabled")
            return
        
        if not context.args or len(context.args) < 2:
            await send_message(update, 
                f"Uso: /{('buy' if side == 'BUY' else 'sell').lower()} <SYMBOL> <CANTIDAD>\n"
                f"Ejemplo: /{'buy' if side == 'BUY' else 'sell'} BTCUSDT 0.001"
            )
            return
        
        symbol = context.args[0].upper()
        if not symbol.endswith("USDT"):
            symbol += "USDT"
        
        try:
            quantity = float(context.args[1])
            if quantity <= 0:
                raise ValueError
        except ValueError:
            await send_message(update, "Cantidad inválida. Debe ser un número positivo.")
            return
        
        # Check cooldown (from stop loss fills)
        if symbol in self.cooldowns:
            if time.time() < self.cooldowns[symbol]:
                remaining = int(self.cooldowns[symbol] - time.time())
                await send_message(update, 
                    f"⏳ {symbol} en enfriamiento por stop loss. Intenta en {remaining}s."
                )
                self._audit_log("ORDER_BLOCKED", symbol, side, quantity, "REJECTED", "cooldown_active")
                return
            else:
                del self.cooldowns[symbol]
        
        # Check risk limits BEFORE confirmation
        risk_check = await self._check_risk_limits(side, symbol, quantity)
        if not risk_check[0]:
            await send_message(update, f"🚫 Límite de riesgo: {risk_check[1]}")
            self._audit_log("ORDER_BLOCKED", symbol, side, quantity, "REJECTED", risk_check[1])
            return
        
        # Get current price for estimation
        current_price = await asyncio.to_thread(self.binance_api.get_current_price, symbol)
        if not current_price:
            await send_message(update, f"No se pudo obtener precio para {symbol}")
            self._audit_log("ORDER_BLOCKED", symbol, side, quantity, "REJECTED", "no_price")
            return
        
        # Check for open OCO orders on SELL
        if side == "SELL":
            oco_orders = await asyncio.to_thread(self.binance_api.get_open_oco_orders, symbol)
            if oco_orders:
                # Store OCO info in pending order for confirmation message
                oco_info = {
                    'has_oco': True,
                    'oco_orders': oco_orders,
                    'oco_count': len(oco_orders)
                }
                # Log the OCO detection
                logger.warning(f"SELL order for {symbol} with {len(oco_orders)} open OCO order(s)")
                self._audit_log_event("OCO_DETECTED_ON_SELL", f"symbol={symbol} oco_count={len(oco_orders)}")
            else:
                oco_info = {'has_oco': False} # <-- Asegúrate de que esta línea exista y tenga 4 espacios de indentación desde el 'else:'
        else:
            oco_info = {'has_oco': False}
        
        estimated_cost = quantity * current_price
        
        # Calculate default SL/TP only for BUY orders
        if side == "BUY":
            sl_pct = config.STOP_LOSS_PCT
            tp_pct = config.TAKE_PROFIT_PCT
            default_sl = round(current_price * (1 - sl_pct), 4)
            default_tp = round(current_price * (1 + tp_pct), 4)
        else:
            # SELL in spot: no SL/TP (no shorts in spot)
            default_sl = None
            default_tp = None
        
        # Create pending order
        order_id = f"{int(time.time() * 1000)}_{side}_{symbol}"
        pending_orders[order_id] = {
            'side': side,
            'symbol': symbol,
            'quantity': quantity,
            'current_price': current_price,
            'estimated_cost': estimated_cost,
            'stop_loss': default_sl,
            'take_profit': default_tp,
            'expires_at': time.time() + CONFIRMATION_TIMEOUT,
            'message_id': None,
            'chat_id': update.effective_chat.id,
            'oco_info': oco_info # <-- Asegúrate de que esta línea esté aquí con la indentación correcta
        }
        
        # Send confirmation with inline buttons
        await self._send_confirmation(update, order_id)
        
        self._audit_log_event("ORDER_INITIATED", f"side={side} symbol={symbol} qty={quantity} user={update.effective_user.id}")
    async def _build_confirmation_message(self, order: Dict, order_id: str) -> Tuple[str, InlineKeyboardMarkup]:
        """Build confirmation message text and keyboard for order confirmation."""
        side_emoji = "✅" if order['side'] == "BUY" else "🔴"
        mode = "TESTNET" if not config.BINANCE_TESTNET else "REAL"
        
        if order['side'] == "BUY":
            text = (
                f"{side_emoji} Confirmar orden {order['side']}\n"
                f"Símbolo: {order['symbol']}\n"
                f"Cantidad: {order['quantity']}\n"
                f"Precio estimado: {order['current_price']} USDT\n"
                f"Costo estimado: {order['estimated_cost']:.2f} USDT\n"
                f"Stop Loss: {order['stop_loss']} USDT\n"
                f"Take Profit: {order['take_profit']} USDT\n"
                f"Modo: {mode}\n"
                f"⏱ Expira en {max(0, int(order['expires_at'] - time.time()))}s\n\n"
                f"Usa los botones para ajustar SL/TP y confirmar."
            )
            
            # BUY orders: show SL/TP buttons
            keyboard = [
                [
                    InlineKeyboardButton("✅ Confirmar", callback_data=f"confirm|{order_id}"),
                    InlineKeyboardButton("❌ Cancelar", callback_data=f"cancel|{order_id}")
                ],
                [
                    InlineKeyboardButton("🔻 SL -1%", callback_data=f"sl|down|{order_id}"),
                    InlineKeyboardButton("🔺 SL +1%", callback_data=f"sl|up|{order_id}")
                ],
                [
                    InlineKeyboardButton("🔻 TP -1%", callback_data=f"tp|down|{order_id}"),
                    InlineKeyboardButton("🔺 TP +1%", callback_data=f"tp|up|{order_id}")
                ]
            ]
        else:
            # SELL orders: only confirm/cancel
            text = (
                f"{side_emoji} Confirmar orden {order['side']}\n"
                f"Símbolo: {order['symbol']}\n"
                f"Cantidad: {order['quantity']}\n"
                f"Precio estimado: {order['current_price']} USDT\n"
                f"Costo estimado: {order['estimated_cost']:.2f} USDT\n"
                f"Modo: {mode}\n"
                f"⏱ Expira en {max(0, int(order['expires_at'] - time.time()))}s\n\n"
                f"ℹ️ Las ventas en spot no tienen Stop Loss ni Take Profit."
            )
            
            # SELL orders: only confirm/cancel
            keyboard = [
                [
                    InlineKeyboardButton("✅ Confirmar", callback_data=f"confirm|{order_id}"),
                    InlineKeyboardButton("❌ Cancelar", callback_data=f"cancel|{order_id}")
                ]
            ]
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        return text, reply_markup

    async def _send_confirmation(self, update: Update, order_id: str) -> None:
        """Send confirmation message with inline buttons for SL/TP editing (BUY only)."""
        order = pending_orders.get(order_id)
        if not order:
            return
        
        side_emoji = "🟢" if order['side'] == "BUY" else "🔴"
        mode = "TESTNET" if not self.mode_real else "REAL"
        
        if order['side'] == "BUY":
            text = (
                f"{side_emoji} Confirmar orden {order['side']}\n"
                f"Símbolo: {order['symbol']}\n"
                f"Cantidad: {order['quantity']}\n"
                f"Precio estimado: {order['current_price']} USDT\n"
                f"Costo estimado: {order['estimated_cost']:.2f} USDT\n"
                f"Stop Loss: {order['stop_loss']} USDT\n"
                f"Take Profit: {order['take_profit']} USDT\n"
                f"Modo: {mode}\n"
                f"⏱ Expira en {CONFIRMATION_TIMEOUT}s\n\n"
                f"Usa los botones para ajustar SL/TP y confirmar."
            )
            
            # BUY orders: show SL/TP buttons
            keyboard = [
                [
                    InlineKeyboardButton("✅ Confirmar", callback_data=f"confirm|{order_id}"),
                    InlineKeyboardButton("❌ Cancelar", callback_data=f"cancel|{order_id}")
                ],
                [
                    InlineKeyboardButton("🔻 SL -1%", callback_data=f"sl|down|{order_id}"),
                    InlineKeyboardButton("🔺 SL +1%", callback_data=f"sl|up|{order_id}")
                ],
                [
                    InlineKeyboardButton("🔻 TP -1%", callback_data=f"tp|down|{order_id}"),
                    InlineKeyboardButton("🔺 TP +1%", callback_data=f"tp|up|{order_id}")
                ]
            ]
        else:
            # SELL orders: no SL/TP, no buttons for them
            oco_info = order.get('oco_info', {})
            
            if oco_info.get('has_oco'):
                oco_count = oco_info.get('oco_count', 0)
                text = (
                    f"{side_emoji} Confirmar orden {order['side']}\n"
                    f"Símbolo: {order['symbol']}\n"
                    f"Cantidad: {order['quantity']}\n"
                    f"Precio estimado: {order['current_price']} USDT\n"
                    f"Costo estimado: {order['estimated_cost']:.2f} USDT\n"
                    f"Modo: {mode}\n"
                    f"⏱ Expira en {CONFIRMATION_TIMEOUT}s\n\n"
                    f"⚠️ <b>ADVERTENCIA: OCO ACTIVO DETECTADO</b>\n"
                    f"Hay {oco_count} orden(es) OCO protectoras abiertas para {order['symbol']}.\n"
                    f"Si vendes, los stops quedarán huérfanos y podrían ejecutarse duplicando la venta.\n\n"
                    f"¿Deseas continuar? Se recomienda cancelar el OCO primero con /stop."
                )
                
                # SELL with OCO: show warning + option to cancel OCO first
                keyboard = [
                    [
                        InlineKeyboardButton("✅ Confirmar venta (entiendo el riesgo)", callback_data=f"confirm|{order_id}"),
                        InlineKeyboardButton("❌ Cancelar", callback_data=f"cancel|{order_id}")
                    ],
                    [
                        InlineKeyboardButton("🛑 Cancelar OCO primero (/stop)", callback_data=f"cancel_oco_first|{order_id}")
                    ]
                ]
            else:
                text = (
                    f"{side_emoji} Confirmar orden {order['side']}\n"
                    f"Símbolo: {order['symbol']}\n"
                    f"Cantidad: {order['quantity']}\n"
                    f"Precio estimado: {order['current_price']} USDT\n"
                    f"Costo estimado: {order['estimated_cost']:.2f} USDT\n"
                    f"Modo: {mode}\n"
                    f"⏱ Expira en {CONFIRMATION_TIMEOUT}s\n\n"
                    f"ℹ️ Las ventas en spot no tienen Stop Loss ni Take Profit."
                )
                
                # SELL orders: only confirm/cancel
                keyboard = [
                    [
                        InlineKeyboardButton("✅ Confirmar", callback_data=f"confirm|{order_id}"),
                        InlineKeyboardButton("❌ Cancelar", callback_data=f"cancel|{order_id}")
                    ]
                ]
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        sent = await update.message.reply_text(text, reply_markup=reply_markup)
        pending_orders[order_id]['message_id'] = sent.message_id
        pending_orders[order_id]['chat_id'] = update.effective_chat.id
        
        # Schedule expiration cleanup
        self.application.create_task(self._expire_order(order_id))
    
    async def _expire_order(self, order_id: str) -> None:
        """Clean up expired order."""
        await asyncio.sleep(CONFIRMATION_TIMEOUT)
        order = pending_orders.pop(order_id, None)
        if order:
            try:
                await self.application.bot.edit_message_text(
                    chat_id=order['chat_id'],
                    message_id=order['message_id'],
                    text=f"⏰ Orden expirada: {order['side']} {order['symbol']}"
                )
            except Exception:
                pass
            self._audit_log("ORDER_EXPIRED", order['symbol'], order['side'], order['quantity'], "EXPIRED")

    # ==================== CALLBACK HANDLER ====================

    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle inline button callbacks for order confirmation."""
        query = update.callback_query
        
        user_id = query.from_user.id
        if user_id != self.admin_id:
            await query.answer("🚫 Solo el administrador", show_alert=True)
            self._audit_log("UNAUTHORIZED_CALLBACK", "", "", 0, "REJECTED", f"user={user_id}")
            return
        
        data = query.data
        if not data:
            return
        
        # Parse callback data: action|direction|order_id for SL/TP, action|order_id for confirm/cancel
        if '|' not in data:
            await query.answer("❌ Formato inválido", show_alert=True)
            return
        
        parts = data.split('|')
        action = parts[0]
        
        if action in ("confirm", "cancel", "cancel_oco_first"):
            # Format: confirm|order_id or cancel|order_id or cancel_oco_first|order_id
            if len(parts) != 2:
                await query.answer("❌ Formato inválido", show_alert=True)
                return
            order_id = parts[1]
            extra = None
        elif action in ("sl", "tp"):
            # Format: sl|up|order_id or tp|down|order_id
            if len(parts) != 3:
                await query.answer("❌ Formato inválido", show_alert=True)
                return
            direction = parts[1]
            order_id = parts[2]
            extra = direction  # Store direction in extra for SL/TP handling
        else:
            await query.answer("❌ Acción desconocida", show_alert=True)
            return
        
        # For SL/TP adjustments, we need to GET the order (not pop) since it's not terminal
        # For confirm/cancel/cancel_oco_first/expire, we POP to prevent race conditions
        is_terminal = action in ("confirm", "cancel", "cancel_oco_first")
        
        if is_terminal:
            # Use pop() to prevent race conditions (double-click protection)
            # DO NOT answer here - each exit path will answer once
            order = pending_orders.pop(order_id, None)
        else:
            # For SL/TP adjustments, just get the order (don't answer yet)
            order = pending_orders.get(order_id)
        
        if not order:
            await query.answer("❌ Orden no encontrada", show_alert=True)
            return
        
        if time.time() > order['expires_at']:
            await query.answer("⏰ Expirada", show_alert=True)
            # Pop expired order
            pending_orders.pop(order_id, None)
            self._audit_log("ORDER_EXPIRED", order['symbol'], order['side'], order['quantity'], "EXPIRED")
            return
        
        if action == "cancel":
            self._audit_log("ORDER_CANCELLED", order['symbol'], order['side'], order['quantity'], "CANCELLED")
            await query.answer()
            await query.edit_message_text("❌ Cancelada")
            return
        
        if action == "confirm":
            await query.answer()
            await query.edit_message_text("⏳ Ejecutando...")
            await self._execute_order_callback(query, order)
            return
        
        if action == "cancel_oco_first":
            # User wants to cancel OCO first - we need to run /stop for this symbol
            await query.answer("🛑 Cancelando OCO...")
            await query.edit_message_text("🛑 Cancelando OCO protector...\n\nPor favor, ejecuta /stop para cancelar las órdenes OCO abiertas y luego intenta la venta de nuevo.")
            self._audit_log_event("OCO_CANCEL_REQUESTED", f"symbol={order['symbol']} user_chooses_cancel_oco")
            return
        
        # SL/TP adjustments: action is "sl" or "tp", extra contains direction ("up" or "down")
        if action in ("sl", "tp"):
            # SELL orders in spot don't have SL/TP
            if order['side'] != "BUY":
                await query.answer("ℹ️ SL/TP no aplica a ventas", show_alert=True)
                return
            
            adj_type = action
            direction = extra
            
            if not adj_type or not direction or direction not in ("up", "down"):
                await query.answer("❌ Formato inválido", show_alert=True)
                return
            
            # For SL/TP adjustments, we GET the order (not pop) since it's not terminal
            order = pending_orders.get(order_id)
            if not order:
                await query.answer("❌ No encontrada", show_alert=True)
                return
            
            step = 0.01  # 1%
            if adj_type == 'sl':
                if direction == 'up':
                    order['stop_loss'] = round(order['stop_loss'] * 1.01, 4)
                else:
                    order['stop_loss'] = round(order['stop_loss'] * 0.99, 4)
            elif adj_type == 'tp':
                if direction == 'up':
                    order['take_profit'] = round(order['take_profit'] * 1.01, 4)
                else:
                    order['take_profit'] = round(order['take_profit'] * 0.99, 4)
            
            # Validate SL/TP relative to current price - accumulate corrections
            corrections = []
            price = order['current_price']
            # Only BUY orders have SL/TP
            if order['stop_loss'] >= price:
                old_sl = order['stop_loss']
                order['stop_loss'] = round(price * 0.98, 4)
                logger.warning(f"SL auto-corrected for BUY {order['symbol']}: {old_sl} -> {order['stop_loss']} (must be < price {price})")
                corrections.append(f"SL autocorregido: {old_sl} -> {order['stop_loss']} (debe ser < precio {price})")
            if order['take_profit'] <= price:
                old_tp = order['take_profit']
                order['take_profit'] = round(price * 1.04, 4)
                logger.warning(f"TP auto-corrected for BUY {order['symbol']}: {old_tp} -> {order['take_profit']} (must be > price {price})")
                corrections.append(f"TP autocorregido: {old_tp} -> {order['take_profit']} (debe ser > precio {price})")
            
            # Answer callback ONCE with all corrections
            if corrections:
                await query.answer("\n".join(["⚠️ " + c for c in corrections]), show_alert=True)
            else:
                await query.answer()
            
            # Update message
            await self._update_confirmation_message(query, order_id)
            return
        
        # Unknown action
        await query.answer("❌ Acción desconocida", show_alert=True)

    async def _update_confirmation_message(self, query, order_id: str) -> None:
        """Update the confirmation message with new SL/TP (BUY only)."""
        order = pending_orders[order_id]
        
        side_emoji = "🟢" if order['side'] == "BUY" else "🔴"
        mode = "TESTNET" if not self.mode_real else "REAL"
        
        if order['side'] == "BUY":
            text = (
                f"{side_emoji} Confirmar orden {order['side']}\n"
                f"Símbolo: {order['symbol']}\n"
                f"Cantidad: {order['quantity']}\n"
                f"Precio estimado: {order['current_price']} USDT\n"
                f"Costo estimado: {order['estimated_cost']:.2f} USDT\n"
                f"Stop Loss: {order['stop_loss']} USDT\n"
                f"Take Profit: {order['take_profit']} USDT\n"
                f"Modo: {mode}\n"
                f"⏱ Expira en {max(0, int(order['expires_at'] - time.time()))}s"
            )
            
            # BUY orders: show SL/TP buttons
            keyboard = [
                [
                    InlineKeyboardButton("✅ Confirmar", callback_data=f"confirm|{order_id}"),
                    InlineKeyboardButton("❌ Cancelar", callback_data=f"cancel|{order_id}")
                ],
                [
                    InlineKeyboardButton("🔻 SL -1%", callback_data=f"sl|down|{order_id}"),
                    InlineKeyboardButton("🔺 SL +1%", callback_data=f"sl|up|{order_id}")
                ],
                [
                    InlineKeyboardButton("🔻 TP -1%", callback_data=f"tp|down|{order_id}"),
                    InlineKeyboardButton("🔺 TP +1%", callback_data=f"tp|up|{order_id}")
                ]
            ]
        else:
            # SELL orders: no SL/TP, no buttons for them
            text = (
                f"{side_emoji} Confirmar orden {order['side']}\n"
                f"Símbolo: {order['symbol']}\n"
                f"Cantidad: {order['quantity']}\n"
                f"Precio estimado: {order['current_price']} USDT\n"
                f"Costo estimado: {order['estimated_cost']:.2f} USDT\n"
                f"Modo: {mode}\n"
                f"⏱ Expira en {max(0, int(order['expires_at'] - time.time()))}s\n\n"
                f"ℹ️ Las ventas en spot no tienen Stop Loss ni Take Profit."
            )
            
            # SELL orders: only confirm/cancel
            keyboard = [
                [
                    InlineKeyboardButton("✅ Confirmar", callback_data=f"confirm|{order_id}"),
                    InlineKeyboardButton("❌ Cancelar", callback_data=f"cancel|{order_id}")
                ]
            ]
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        try:
            await query.edit_message_text(text, reply_markup=reply_markup)
        except Exception:
            pass
    
    async def _execute_order_callback(self, query, order: Dict) -> None:
        """Execute the confirmed order with re-validation of all limits.
        Receives the order dict (already popped from pending_orders)."""
        try:
            # RE-VALIDATE ALL LIMITS JUST BEFORE EXECUTION
            risk_check = await self._check_risk_limits(order['side'], order['symbol'], order['quantity'])
            if not risk_check[0]:
                await query.edit_message_text(f"🚫 Límite de riesgo (re-validación): {risk_check[1]}")
                self._audit_log("ORDER_BLOCKED_REVALIDATE", order['symbol'], order['side'], order['quantity'], "REJECTED", risk_check[1])
                return
            
            # Re-check price for slippage
            current_price = await asyncio.to_thread(self.binance_api.get_current_price, order['symbol'])
            if not current_price:
                await query.edit_message_text("❌ No se pudo obtener precio actual")
                self._audit_log("ORDER_BLOCKED_REVALIDATE", order['symbol'], order['side'], order['quantity'], "REJECTED", "no_price_revalidate")
                return
            
            # Slippage check
            change_pct = abs(current_price - order['current_price']) / order['current_price'] * 100
            if change_pct > config.PRICE_SLIPPAGE_PCT:
                await query.edit_message_text(
                    f"🚫 Precio cambió {change_pct:.2f}% > {config.PRICE_SLIPPAGE_PCT}%. Cancelado."
                )
                self._audit_log("ORDER_BLOCKED_REVALIDATE", order['symbol'], order['side'], order['quantity'], "REJECTED", f"slippage_{change_pct:.2f}%")
                return
            
            # Execute order
            # Check trading_enabled flag
            if not self.trading_enabled:
                await query.edit_message_text("🛑 Trading desactivado. Envía /reanudar para activar.")
                self._audit_log("ORDER_BLOCKED_REVALIDATE", order['symbol'], order['side'], order['quantity'], "REJECTED", "trading_disabled")
                return
            
            await query.edit_message_text("⏳ Ejecutando orden...")
            
            # place_order is synchronous, run in thread pool
            def place_order_wrapper(*args, **kwargs):
                return self.binance_api.place_order(*args, **kwargs)
            
            result = await asyncio.to_thread(
                place_order_wrapper,
                symbol=order['symbol'],
                side=order['side'],
                quantity=order['quantity'],
                order_type="MARKET",
                stop_loss=order['stop_loss'],
                take_profit=order['take_profit'],
                market="spot"
            )
            
            if result and 'error' not in result:
                # Success - check OCO status
                self.orders_today += 1
                self._save_state()
                
                # Check for stop loss fill to set cooldown
                await self._check_and_set_cooldown(order['symbol'])
                
                # Check if OCO was placed successfully
                oco_error = result.get('oco_error')
                oco_placed = result.get('oco_placed', False)
                
                if oco_error:
                    # Order executed but OCO failed
                    self._audit_log("ORDER_EXECUTED", order['symbol'], order['side'], order['quantity'], "SUCCESS")
                    self._audit_log_event("OCO_FAILED", f"symbol={order['symbol']} error={oco_error}")
                    
                    await query.edit_message_text(
                        f"⚠️ {order['side']} EJECUTADO PERO SIN STOPS\n"
                        f"{order['symbol']} | {order['quantity']}\n"
                        f"SL/TP solicitados: SL={order['stop_loss']} TP={order['take_profit']}\n"
                        f"❌ Los stops NO se colocaron en Binance: {oco_error}\n"
                        f"⚠️ Revisa la posición manualmente."
                    )
                elif oco_placed:
                    # Order executed with OCO
                    self._audit_log("ORDER_EXECUTED", order['symbol'], order['side'], order['quantity'], "SUCCESS")
                    
                    await query.edit_message_text(
                        f"✅ {order['side']} EJECUTADO\n"
                        f"{order['symbol']} | {order['quantity']}\n"
                        f"SL: {order['stop_loss']} | TP: {order['take_profit']}"
                    )
                else:
                    # Order executed without SL/TP (no OCO requested)
                    self._audit_log("ORDER_EXECUTED", order['symbol'], order['side'], order['quantity'], "SUCCESS")
                    
                    await query.edit_message_text(
                        f"✅ {order['side']} EJECUTADO\n"
                        f"{order['symbol']} | {order['quantity']}\n"
                        f"SL: {order['stop_loss']} | TP: {order['take_profit']}"
                    )
            else:
                err = result.get('error', 'Error') if result else 'Error'
                await query.edit_message_text(f"❌ Error: {err}")
                self._audit_log("ORDER_FAILED", order['symbol'], order['side'], order['quantity'], "FAILED", err)
        except Exception as e:
            logger.exception("Error en _execute_order_callback")
    
    async def _check_and_set_cooldown(self, symbol: str) -> None:
        """Check if a stop loss was filled recently and set cooldown if so."""
        try:
            cooldown_hours = config.COOLDOWN_HOURS_AFTER_STOP
            if cooldown_hours <= 0:
                return
            
            # Check if stop loss was filled recently
            stop_filled = await asyncio.to_thread(
                self.binance_api.check_stop_loss_filled_recently, symbol, cooldown_hours
            )
            
            if stop_filled:
                cooldown_until = time.time() + int(cooldown_hours * 3600)
                self.cooldowns[symbol] = cooldown_until
                self._save_state()
                logger.info(f"Cooldown set for {symbol} until {datetime.fromtimestamp(cooldown_until)}")
                self._audit_log_event("COOLDOWN_SET", f"symbol={symbol} hours={cooldown_hours}")
        except Exception as e:
            logger.error(f"Error checking/setting cooldown for {symbol}: {e}")

    # ==================== RISK LIMITS ====================
    
    async def _check_risk_limits(self, side: str, symbol: str, quantity: float) -> Tuple[bool, str]:
        """Check all risk limits before allowing order. Fail-closed on errors."""
        
        try:
            # 1. Check daily loss limit
            await self._update_daily_loss()
            if self.daily_loss_pct >= config.MAX_DAILY_LOSS_PCT:
                return False, f"Pérdida diaria {self.daily_loss_pct:.2f}% ≥ límite {config.MAX_DAILY_LOSS_PCT}%"
            
            # 2. Check max order size
            current_price = await asyncio.to_thread(self.binance_api.get_current_price, symbol)
            if not current_price:
                return False, "No se pudo obtener precio actual"
            
            estimated_cost = quantity * current_price
            if estimated_cost > config.MAX_ORDER_USDT:
                return False, f"Costo estimado {estimated_cost:.2f} > máx {config.MAX_ORDER_USDT} USDT"
            
            # 3. Check max orders per day
            await self._reset_daily_counters()
            if self.orders_today >= config.MAX_ORDERS_PER_DAY:
                return False, f"Límite diario de órdenes alcanzado ({config.MAX_ORDERS_PER_DAY})"
            
            # 4. Check max open positions
            try:
                positions = await asyncio.to_thread(
                    self.binance_api.get_open_positions, config.MIN_POSITION_VALUE_USDT
                )
            except BinanceDataError as e:
                logger.error(f"Binance data error getting open positions: {e}")
                return False, f"⚠️ No se pudo consultar posiciones en Binance ({e.error_type} código {e.code}). La orden se rechaza por seguridad."
            
            if len(positions) >= config.MAX_OPEN_POSITIONS:
                return False, f"Máx posiciones abiertas alcanzado ({config.MAX_OPEN_POSITIONS})"
            
            # 5. Check cooldown
            if symbol in self.cooldowns:
                if time.time() < self.cooldowns[symbol]:
                    return False, f"{symbol} en enfriamiento por stop loss"
            
            return True, ""
            
        except Exception as e:
            logger.error(f"Error checking risk limits: {e}")
            return False, f"Error validando límites: {e}"
    
    async def _reset_daily_counters(self) -> None:
        """Reset daily counters if new day (using configured timezone)."""
        try:
            tz = get_configured_timezone()
            today = datetime.now(tz).date()
            
            if self.orders_date != today.isoformat():
                self.orders_today = 0
                self.orders_date = today.isoformat()
                self._save_state()
        except Exception as e:
            logger.error(f"Error resetting daily counters: {e}")
            raise
    
    async def _update_daily_loss(self) -> None:
        """Calculate daily loss percentage with deposit/withdrawal adjustment."""
        try:
            tz = get_configured_timezone()
            today = datetime.now(tz).date()
            today_str = today.isoformat()
            
            # Reset if new day
            if self.daily_loss_date != today_str:
                self.daily_loss_base = None
                self.daily_loss_date = today_str
                self.daily_loss_pct = 0.0
            
            # Get current total value
            current_value = await asyncio.to_thread(self.binance_api.get_total_account_value_usdt)
            
            # Get deposits/withdrawals for today
            start_of_day = int(datetime.combine(today, datetime.min.time(), tzinfo=tz).timestamp() * 1000)
            end_of_day = int(datetime.combine(today, datetime.max.time(), tzinfo=tz).timestamp() * 1000)
            
            dw_records = await asyncio.to_thread(
                self.binance_api.get_deposit_withdraw_history,
                start_time=start_of_day, end_time=end_of_day
            )
            
            # Calculate net cash flow (deposits - withdrawals)
            net_cash_flow = Decimal('0')
            for record in dw_records:
                if record.get('status') == 'success' or record.get('status') == 1:
                    if record.get('type') == 'deposit':
                        net_cash_flow += record.get('amount', Decimal('0'))
                    elif record.get('type') == 'withdraw':
                        net_cash_flow -= record.get('amount', Decimal('0'))
            
            if config.BINANCE_TESTNET and net_cash_flow == 0:
                # In testnet, warn if no history
                logger.warning("Testnet: No deposit/withdrawal history available for daily loss adjustment")
            
            if self.daily_loss_base is None:
                # First measurement of the day: base = current_value - net_cash_flow
                # CRITICAL: If total account value is 0 or query fails, do NOT save 0 as base.
                # Block new entries (fail-closed) and alert.
                if float(current_value) <= 0:
                    logger.error("Total account value is 0 or negative - cannot establish daily loss base")
                    self.daily_loss_pct = config.MAX_DAILY_LOSS_PCT
                    self._save_state()
                    return
                self.daily_loss_base = float(current_value) - float(net_cash_flow)
                self.daily_loss_pct = 0.0
            else:
                # Adjust for cash flows: effective_start = base + deposits - withdrawals
                effective_start = self.daily_loss_base + float(net_cash_flow)
                # Guard against division by zero
                if effective_start <= 0:
                    logger.error("Effective start value is 0 or negative - fail closed")
                    self.daily_loss_pct = config.MAX_DAILY_LOSS_PCT
                    self._save_state()
                    return
                self.daily_loss_pct = max(0, (effective_start - float(current_value)) / effective_start * 100)
            
            self.daily_loss_pct = max(0, self.daily_loss_pct)
            self._save_state()
            
        except Exception as e:
            logger.error(f"Error updating daily loss: {e}")
            # Fail-closed: on error, assume worst case
            self.daily_loss_pct = config.MAX_DAILY_LOSS_PCT
            self._save_state()
            raise
    
    async def _calculate_daily_loss_pct(self) -> float:
        """Calculate current daily loss percentage for status display."""
        try:
            await self._update_daily_loss()
            return self.daily_loss_pct
        except Exception:
            return config.MAX_DAILY_LOSS_PCT
    
    # ==================== EMERGENCY STOP / RESUME ====================
    
    @admin_only
    async def stop_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Emergency stop - cancels ENTRY orders only, keeps SL/TP."""
        # Cancel pending confirmations
        for oid in list(pending_orders.keys()):
            del pending_orders[oid]
        
        # Cancel entry orders on exchange
        cancelled = await asyncio.to_thread(self.binance_api.cancel_open_entry_orders)
        
        self.trading_enabled = False
        self._save_state()
        
        msg = "🛑 TRADING DETENIDO\n"
        msg += f"Órdenes de entrada canceladas: {len(cancelled)}\n"
        msg += "Stop Loss y Take Profit de posiciones abiertas NO tocados.\n"
        msg += "Envía /reanudar para reactivar."
        
        await update.message.reply_text(msg)
        logger.warning(f"Emergency stop by admin. Cancelled {len(cancelled)} entry orders.")
        self._audit_log_event("EMERGENCY_STOP", f"cancelled_entry_orders={len(cancelled)}")
    
    @admin_only
    async def resume_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Resume trading after stop."""
        self.trading_enabled = True
        self._save_state()
        await update.message.reply_text("▶️ Trading REACTIVADO. Los comandos /buy y /sell ya funcionan.")
        self._audit_log_event("TRADING_RESUMED", "")
    
    # ==================== MODE REAL ====================
    
    @admin_only
    async def mode_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle /mode real and /mode testnet."""
        if not context.args:
            server_mode = "REAL" if not config.BINANCE_TESTNET else "TESTNET"
            await update.message.reply_text(
                f"Modo actual: {server_mode}\n"
                f"Uso: /mode real  (requiere frase de confirmación)\n"
                f"     /mode testnet"
            )
            return
        
        arg = context.args[0].lower()
        
        if arg == "testnet":
            # Switch to testnet: update config and recreate API
            config.BINANCE_TESTNET = True
            config.settings.binance.testnet = True
            self.binance_api = BinanceAPI()
            self.mode_real = False  # Internal mode matches server mode
            await update.message.reply_text("🔵 Modo TESTNET activado. Trading seguro.")
            self._audit_log_event("MODE_CHANGE", "mode=TESTNET")
        
        elif arg == "real":
            if not context.args or len(context.args) < 2:
                await update.message.reply_text(
                    "⚠️ Para activar modo REAL debes escribir la frase exacta:\n\n"
                    f"<code>/mode real {config.CONFIRMATION_PHRASE_REAL}</code>\n\n"
                    "Copia y pega la frase completa.",
                    parse_mode="HTML"
                )
                return
            
            phrase = ' '.join(context.args[1:])
            if phrase != config.CONFIRMATION_PHRASE_REAL:
                await update.message.reply_text("❌ Frase incorrecta. Modo REAL no activado.")
                self._audit_log_event("MODE_REAL_ATTEMPT_FAILED", "wrong_phrase")
                return
            
            # Switch to real: update config and recreate API
            config.BINANCE_TESTNET = False
            config.settings.binance.testnet = False
            self.binance_api = BinanceAPI()
            self.mode_real = True  # Internal mode matches server mode
            await update.message.reply_text(
                "🔴 MODO REAL ACTIVADO. ¡CUIDADO! Dinero real en juego.\n"
                "El modo vuelve a TESTNET al reiniciar el bot."
            )
            logger.warning("MODO REAL ACTIVADO por administrador")
            self._audit_log_event("MODE_CHANGE", "mode=REAL")
        
        else:
            await update.message.reply_text("Uso: /mode real|testnet")

    # ==================== OTHER COMMANDS ====================
    
    @admin_only
    async def run_backtest(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        import subprocess
        result = subprocess.run(
            [sys.executable, "backtest_rsi_ema.py"],
            capture_output=True, text=True
        )
        if result.stdout.strip():
            await update.message.reply_text(f"📊 Backtest:\n{result.stdout}")
        else:
            await update.message.reply_text(f"⚠️ Sin salida:\n{result.stderr}")

    # /invest removed (alias of /buy)
    # /withdraw removed