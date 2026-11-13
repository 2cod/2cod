import os
import sys
import json
import time
import asyncio
import logging
import tempfile
from typing import List, Optional, Dict, Any, Callable, Tuple
from decimal import Decimal
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pandas as pd

# telegram bot library
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, ContextTypes, CallbackQueryHandler

# Project imports
import config
from binance_api import BinanceAPI
from kronos import kronos_small

# Configure logging
logging.basicConfig(level=config.LOG_LEVEL, format=config.LOG_FORMAT)
logger = logging.getLogger(__name__)

# Audit logger (no secrets)
audit_logger = logging.getLogger("audit")
audit_logger.setLevel(logging.INFO)
audit_handler = logging.FileHandler("audit.log")
audit_handler.setFormatter(logging.Formatter('%(asctime)s - %(message)s'))
audit_logger.addHandler(audit_handler)
audit_logger.propagate = False

# Signal constants
SIGNAL_BUY = "BUY ✅"
SIGNAL_SELL = "SELL ❌"
SIGNAL_HOLD = "⚠️ Observación"

# Order confirmation timeout (seconds)
CONFIRMATION_TIMEOUT = 60

# Global state for pending orders (in-memory, also persisted)
pending_orders: Dict[str, Dict] = {}


def admin_only(handler: Callable) -> Callable:
    """Decorator to restrict command/callback to admin only."""
    async def wrapper(self: 'TelegramBot', update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user_id = update.effective_user.id if update.effective_user else None
        if user_id != self.admin_id:
            logger.warning(f"Acceso denegado: user={user_id} cmd={getattr(update.message, 'text', getattr(update.callback_query, 'data', 'callback'))}")
            if update.message:
                await update.message.reply_text("🚫 Acceso denegado. Solo el administrador puede usar este bot.")
            elif update.callback_query:
                await update.callback_query.answer("🚫 Acceso denegado", show_alert=True)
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
        
        self.binance_api = BinanceAPI()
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
        
        logger.info(f"Telegram Bot initialized. Mode: {'REAL' if self.mode_real else 'TESTNET'}. Trading: {'ON' if self.trading_enabled else 'OFF'}.")

    # ==================== STATE PERSISTENCE ====================
    
    def _load_state(self) -> None:
        """Load persistent state from JSON file (atomic read)."""
        if self.state_file.exists():
            try:
                with open(self.state_file, 'r') as f:
                    data = json.load(f)
                
                # Restore state
                self.trading_enabled = data.get('trading_enabled', False)
                self.mode_real = False  # Never persist real mode across restarts
                self.daily_loss_base = data.get('daily_loss_base')
                self.daily_loss_date = data.get('daily_loss_date')
                self.orders_today = data.get('orders_today', 0)
                self.orders_date = data.get('orders_date')
                self.cooldowns = data.get('cooldowns', {})  # symbol -> timestamp
                self.daily_loss_pct = data.get('daily_loss_pct', 0.0)
                
                logger.info(f"State loaded: trading={'ON' if self.trading_enabled else 'OFF'}")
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
        """Log audit entry without secrets."""
        audit_logger.info(
            f"action={action} symbol={symbol} side={side} qty={quantity} "
            f"result={result} error={error or 'none'} user={self.admin_id}"
        )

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

    # ==================== DECORATOR HELPER ====================
    
    def _require_admin_and_trading(self, handler):
        """Decorator that checks admin + trading enabled."""
        @admin_only
        async def wrapper(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
            if not self.trading_enabled:
                await update.message.reply_text("🛑 Trading desactivado. Envía /reanudar para activar.")
                return
            return await handler(self, update, context)
        return wrapper

    # ==================== CORE COMMANDS ====================
    
    @admin_only
    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handles the /start command."""
        if update.message:
            mode = "TESTNET" if not self.mode_real else "REAL"
            trading = "ACTIVADO" if self.trading_enabled else "DESACTIVADO"
            await update.message.reply_text(
                f"🤖 Binance Trading Bot\n"
                f"Modo: {mode}\n"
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

    @admin_only
    async def status_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Show bot status."""
        mode = "TESTNET" if not self.mode_real else "REAL"
        trading = "ACTIVADO" if self.trading_enabled else "DESACTIVADO"
        
        # Calculate current daily loss
        loss_pct = await self._calculate_daily_loss_pct()
        
        msg = (
            f"📊 Estado del Bot\n"
            f"Modo: {mode}\n"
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
            ticker = self.binance_api.get_symbol_ticker(symbol)
            if not ticker or "price" not in ticker:
                await update.message.reply_text(f"No encontré la moneda {symbol}.")
                return
            await update.message.reply_text(f"Precio actual de {symbol}: {ticker['price']} USDT")
        except Exception as e:
            await update.message.reply_text(f"Error al obtener precio de {symbol}: {e}")

    @admin_only
    async def balance(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        try:
            spot_balances = self.binance_api.get_all_balances()
            futures_balances = self.binance_api.get_futures_balances()
            total_usdt = self.binance_api.get_total_account_value_usdt()
            
            response = f"--- Spot ---\n"
            for asset, amount in spot_balances.items():
                response += f"{asset}: {amount}\n"
            if not spot_balances:
                response += "Sin balances Spot.\n"
            
            response += f"\n--- Futures ---\n"
            for asset, amount in futures_balances.items():
                response += f"{asset}: {amount}\n"
            if not futures_balances:
                response += "Sin balances Futures.\n"
            
            response += f"\n💰 Valor total cuenta: ~{total_usdt:.2f} USDT"
            
            await update.message.reply_text(response)
        except Exception as e:
            await update.message.reply_text(f"Error al obtener balances: {e}")

    @admin_only
    async def stocks(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        symbols = config.FUTURES_MARKETS
        message = "📊 Acciones Tokenizadas (Futures - Solo lectura):\n"
        
        for symbol in symbols:
            try:
                ticker = self.binance_api.get_symbol_ticker(symbol)
                if not ticker or "price" not in ticker:
                    message += f"{symbol}: ❌ No disponible\n"
                else:
                    message += f"{symbol}: {ticker['price']} USDT\n"
            except Exception:
                message += f"{symbol}: ❌ No disponible\n"
        
        message += "\n⚠️ Los futures son SOLO LECTURA. No se pueden operar."
        await update.message.reply_text(message)

    @admin_only
    async def market(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Multi-timeframe technical analysis (read-only)."""
        symbols_spot = config.SPOT_MARKETS
        symbols_futures = config.FUTURES_MARKETS
        
        msg = "📊 Reporte técnico multi-timeframe:\n\n"
        buy_candidates = []
        market_data_spot = []
        market_data_futures = []
        
        # Spot analysis
        msg += "--- Criptomonedas (Spot) ---\n"
        for symbol in set(symbols_spot):
            try:
                df_1h = self.binance_api.get_historical_data(
                    symbol, interval="1h", market="spot", limit=config.SPOT_CANDLE_LIMIT
                )
                df_4h = self.binance_api.get_historical_data(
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
            try:
                df_15m = self.binance_api.get_historical_data(
                    symbol, interval="15m", market="futures", limit=config.FUTURES_CANDLE_LIMIT
                )
                df_1h = self.binance_api.get_historical_data(
                    symbol, interval="1h", market="futures", limit=config.FUTURES_CANDLE_LIMIT
                )
                df_4h = self.binance_api.get_historical_data(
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
        
        await update.message.reply_text(msg)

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
            await update.message.reply_text("🛑 Trading desactivado. Envía /reanudar para activar.")
            return
        
        if not context.args or len(context.args) < 2:
            await update.message.reply_text(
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
            await update.message.reply_text("Cantidad inválida. Debe ser un número positivo.")
            return
        
        # Check cooldown
        if symbol in self.cooldowns:
            cooldown_until = datetime.fromtimestamp(self.cooldowns[symbol], tz=timezone.utc)
            if datetime.now(timezone.utc) < self.cooldowns[symbol]:
                remaining = int(self.cooldowns[symbol] - time.time())
                await update.message.reply_text(
                    f"⏳ {symbol} en enfriamiento. Intenta en {remaining}s."
                )
                return
            else:
                del self.cooldowns[symbol]
        
        # Check risk limits BEFORE confirmation
        risk_check = await self._check_risk_limits(side, symbol, quantity)
        if not risk_check[0]:
            await update.message.reply_text(f"🚫 Límite de riesgo: {risk_check[1]}")
            return
        
        # Get current price for estimation
        current_price = self.binance_api.get_current_price(symbol)
        if not current_price:
            await update.message.reply_text(f"No se pudo obtener precio para {symbol}")
            return
        
        estimated_cost = quantity * current_price
        
        # Calculate default SL/TP
        sl_pct = config.STOP_LOSS_PCT
        tp_pct = config.TAKE_PROFIT_PCT
        
        if side == "BUY":
            default_sl = round(current_price * (1 - sl_pct), 4)
            default_tp = round(current_price * (1 + tp_pct), 4)
        else:
            default_sl = round(current_price * (1 + sl_pct), 4)
            default_tp = round(current_price * (1 - tp_pct), 4)
        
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
            'chat_id': update.effective_chat.id
        }
        
        # Send confirmation with inline buttons
        await self._send_confirmation(update, order_id)
    
    async def _send_confirmation(self, update: Update, order_id: str) -> None:
        """Send confirmation message with inline buttons for SL/TP editing."""
        order = pending_orders.get(order_id)
        if not order:
            return
        
        side_emoji = "🟢" if order['side'] == "BUY" else "🔴"
        mode = "TESTNET" if not self.mode_real else "REAL"
        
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
        
        keyboard = [
            [
                InlineKeyboardButton("✅ Confirmar", callback_data=f"confirm_{order_id}"),
                InlineKeyboardButton("❌ Cancelar", callback_data=f"cancel_{order_id}")
            ],
            [
                InlineKeyboardButton("🔻 SL -1%", callback_data=f"sl_down_{order_id}"),
                InlineKeyboardButton("🔺 SL +1%", callback_data=f"sl_up_{order_id}")
            ],
            [
                InlineKeyboardButton("🔻 TP -1%", callback_data=f"tp_down_{order_id}"),
                InlineKeyboardButton("🔺 TP +1%", callback_data=f"tp_up_{order_id}")
            ]
        ]
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        sent = await update.message.reply_text(text, reply_markup=reply_markup)
        pending_orders[order_id]['message_id'] = sent.message_id
        pending_orders[order_id]['chat_id'] = update.effective_chat.id
        
        # Schedule expiration cleanup
        self.application.create_task(self._expire_order(order_id), update)
    
    async def _expire_order(self, order_id: str) -> None:
        """Clean up expired order."""
        await asyncio.sleep(CONFIRMATION_TIMEOUT)
        if order_id in pending_orders:
            order = pending_orders[order_id]
            try:
                await self.application.bot.edit_message_text(
                    chat_id=order['chat_id'],
                    message_id=order['message_id'],
                    text=f"⏰ Orden expirada: {order['side']} {order['symbol']}"
                )
            except Exception:
                pass
            del pending_orders[order_id]
    
    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle inline button callbacks."""
        query = update.callback_query
        await query.answer()
        
        user_id = query.from_user.id
        if user_id != self.admin_id:
            await query.answer("🚫 Solo el administrador puede confirmar", show_alert=True)
            return
        
        data = query.data
        if not data:
            return
        
        parts = data.split('_')
        action = parts[0]
        order_id = '_'.join(parts[1:])
        
        order = pending_orders.get(order_id)
        if not order:
            await query.answer("❌ Orden no encontrada o expirada", show_alert=True)
            return
        
        if time.time() > order['expires_at']:
            await query.answer("⏰ Orden expirada", show_alert=True)
            del pending_orders[order_id]
            return
        
        if action == "cancel":
            await query.edit_message_text(f"❌ Orden cancelada: {order['side']} {order['symbol']}")
            del pending_orders[order_id]
            return
        
        if action == "confirm":
            await self._execute_order(query, order_id)
            return
        
        # SL/TP adjustments
        if action == "sl":
            if parts[1] == "down":
                order['stop_loss'] = round(order['stop_loss'] * 0.99, 4)
            elif parts[1] == "up":
                order['stop_loss'] = round(order['stop_loss'] * 1.01, 4)
        elif action == "tp":
            if parts[1] == "down":
                order['take_profit'] = round(order['take_profit'] * 0.99, 4)
            elif parts[1] == "up":
                order['take_profit'] = round(order['take_profit'] * 1.01, 4)
        
        # Validate SL/TP
        if order['side'] == "BUY":
            if order['stop_loss'] >= order['current_price']:
                order['stop_loss'] = round(order['current_price'] * 0.98, 4)
            if order['take_profit'] <= order['current_price']:
                order['take_profit'] = round(order['current_price'] * 1.04, 4)
        else:
            if order['stop_loss'] <= order['current_price']:
                order['stop_loss'] = round(order['current_price'] * 1.02, 4)
            if order['take_profit'] >= order['current_price']:
                order['take_profit'] = round(order['current_price'] * 0.96, 4)
        
        await self._update_confirmation_message(query, order_id)
    
    async def _update_confirmation_message(self, query, order_id: str) -> None:
        """Update the confirmation message with new SL/TP."""
        order = pending_orders[order_id]
        
        side_emoji = "🟢" if order['side'] == "BUY" else "🔴"
        mode = "TESTNET" if not self.mode_real else "REAL"
        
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
        
        keyboard = [
            [
                InlineKeyboardButton("✅ Confirmar", callback_data=f"confirm_{order_id}"),
                InlineKeyboardButton("❌ Cancelar", callback_data=f"cancel_{order_id}")
            ],
            [
                InlineKeyboardButton("🔻 SL -1%", callback_data=f"sl_down_{order_id}"),
                InlineKeyboardButton("🔺 SL +1%", callback_data=f"sl_up_{order_id}")
            ],
            [
                InlineKeyboardButton("🔻 TP -1%", callback_data=f"tp_down_{order_id}"),
                InlineKeyboardButton("🔺 TP +1%", callback_data=f"tp_up_{order_id}")
            ]
        ]
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        try:
            await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
        except Exception:
            pass
    
    async def _execute_order(self, query, order_id: str) -> None:
        """Execute the confirmed order with price re-check."""
        order = pending_orders.get(order_id)
        if not order:
            await query.answer("❌ Orden no encontrada", show_alert=True)
            return
        
        # Re-check price
        current_price = self.binance_api.get_current_price(order['symbol'])
        if not current_price:
            await query.edit_message_text("❌ No se pudo obtener precio actual")
            del pending_orders[order_id]
            return
        
        # Check slippage
        price_change_pct = abs(current_price - order['current_price']) / order['current_price'] * 100
        if price_change_pct > config.PRICE_SLIPPAGE_PCT:
            await query.edit_message_text(
                f"🚫 Precio cambió {price_change_pct:.2f}% (límite: {config.PRICE_SLIPPAGE_PCT}%). "
                f"Orden cancelada por seguridad."
            )
            del pending_orders[order_id]
            return
        
        # Execute order via central function
        result = self.binance_api.place_order(
            symbol=order['symbol'],
            side=order['side'],
            quantity=order['quantity'],
            order_type="MARKET",
            stop_loss=order['stop_loss'],
            take_profit=order['take_profit'],
            market="spot"
        )
        
        if result and 'error' not in result:
            # Success
            self._audit_log(
                f"{order['side']}_EXECUTED", order['symbol'], order['side'], 
                order['quantity'], "SUCCESS"
            )
            
            # Update state
            self.orders_today += 1
            self._save_state()
            
            await query.edit_message_text(
                f"✅ Orden {order['side']} EJECUTADA\n"
                f"Símbolo: {order['symbol']}\n"
                f"Cantidad: {order['quantity']}\n"
                f"Stop Loss: {order['stop_loss']}\n"
                f"Take Profit: {order['take_profit']}"
            )
        else:
            error = result.get('error', 'Error desconocido') if result else 'Error desconocido'
            self._audit_log(
                f"{order['side']}_FAILED", order['symbol'], order['side'],
                order['quantity'], "FAILED", error
            )
            await query.edit_message_text(f"❌ Error al ejecutar: {error}")
        
        del pending_orders[order_id]

    # ==================== RISK LIMITS ====================
    
    async def _check_risk_limits(self, side: str, symbol: str, quantity: float) -> Tuple[bool, str]:
        """Check all risk limits before allowing order."""
        
        # 1. Check daily loss limit
        await self._update_daily_loss()
        if self.daily_loss_pct >= config.MAX_DAILY_LOSS_PCT:
            return False, f"Pérdida diaria {self.daily_loss_pct:.2f}% ≥ límite {config.MAX_DAILY_LOSS_PCT}%"
        
        # 2. Check max order size
        current_price = self.binance_api.get_current_price(symbol)
        if current_price:
            estimated_cost = quantity * current_price
            if estimated_cost > config.MAX_ORDER_USDT:
                return False, f"Costo estimado {estimated_cost:.2f} > máx {config.MAX_ORDER_USDT} USDT"
        
        # 3. Check max orders per day
        await self._reset_daily_counters()
        if self.orders_today >= config.MAX_ORDERS_PER_DAY:
            return False, f"Límite diario de órdenes alcanzado ({config.MAX_ORDERS_PER_DAY})"
        
        # 3. Check cooldown
        if symbol in self.cooldowns:
            if time.time() < self.cooldowns[symbol]:
                return False, f"{symbol} en enfriamiento"
        
        # 4. Check max open positions (simplified)
        # Would need position tracking - placeholder
        
        return True, ""
    
    async def _reset_daily_counters(self) -> None:
        """Reset daily counters if new day (using configured timezone)."""
        tz = timezone(timedelta(hours=-7))  # America/Tijuana = UTC-7
        today = datetime.now(tz).date()
        
        if self.orders_date != today.isoformat():
            self.orders_today = 0
            self.orders_date = today.isoformat()
            self._save_state()
    
    async def _update_daily_loss(self) -> None:
        """Calculate daily loss percentage with deposit/withdrawal adjustment."""
        tz = timezone(timedelta(hours=-7))  # America/Tijuana
        today = datetime.now(tz).date()
        today_str = today.isoformat()
        
        # Reset if new day
        if self.daily_loss_date != today_str:
            self.daily_loss_base = None
            self.daily_loss_date = today_str
            self.daily_loss_pct = 0.0
        
        # Get current total value
        current_value = self.binance_api.get_total_account_value_usdt()
        
        if self.daily_loss_base is None:
            self.daily_loss_base = float(current_value)
            self.daily_loss_pct = 0.0
        else:
            # TODO: Adjust for deposits/withdrawals during day
            # For now, simple calculation
            self.daily_loss_pct = max(0, (self.daily_loss_base - float(current_value)) / self.daily_loss_base * 100)
        
        self.daily_loss_pct = max(0, self.daily_loss_pct)
        self._save_state()
    
    # ==================== EMERGENCY STOP / RESUME ====================
    
    @admin_only
    async def stop_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Emergency stop - cancels ENTRY orders only, keeps SL/TP."""
        # Cancel pending confirmations
        for oid in list(pending_orders.keys()):
            del pending_orders[oid]
        
        # Cancel entry orders on exchange
        cancelled = self.binance_api.cancel_open_entry_orders()
        
        self.trading_enabled = False
        self._save_state()
        
        msg = "🛑 TRADING DETENIDO\n"
        msg += f"Órdenes de entrada canceladas: {len(cancelled)}\n"
        msg += "Stop Loss y Take Profit de posiciones abiertas NO tocados.\n"
        msg += "Envía /reanudar para reactivar."
        
        await update.message.reply_text(msg)
        logger.warning(f"Emergency stop by admin. Cancelled {len(cancelled)} entry orders.")
    
    @admin_only
    async def resume_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Resume trading after stop."""
        self.trading_enabled = True
        self._save_state()
        await update.message.reply_text("▶️ Trading REACTIVADO. Los comandos /buy y /sell ya funcionan.")

    # ==================== MODE REAL ====================
    
    @admin_only
    async def mode_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle /mode real and /mode testnet."""
        if not context.args:
            mode = "TESTNET" if not self.mode_real else "REAL"
            await update.message.reply_text(
                f"Modo actual: {mode}\n"
                f"Uso: /mode real  (requiere frase de confirmación)\n"
                f"     /mode testnet"
            )
            return
        
        arg = context.args[0].lower()
        
        if arg == "testnet":
            self.mode_real = False
            await update.message.reply_text("🔵 Modo TESTNET activado. Trading seguro.")
        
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
                return
            
            self.mode_real = True
            # Recreate BinanceAPI with real mode
            self.binance_api = BinanceAPI()  # Will use updated config.BINANCE_TESTNET
            await update.message.reply_text(
                "🔴 MODO REAL ACTIVADO. ¡CUIDADO! Dinero real en juego.\n"
                "El modo vuelve a TESTNET al reiniciar el bot."
            )
            logger.warning("MODO REAL ACTIVADO por administrador")
        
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

    # ==================== PROTECTED - BLOCKED ====================
    
    async def buy_asset(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Legacy /buy - redirect to new flow."""
        await update.message.reply_text("Usa /buy <SYMBOL> <CANTIDAD> para el nuevo flujo con confirmación.")

    async def sell_asset(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Legacy /sell - redirect to new flow."""
        await update.message.reply_text("Usa /sell <SYMBOL> <CANTIDAD> para el nuevo flujo con confirmación.")

    # /invest removed (alias of /buy)
    # /withdraw removed

    # ==================== CALLBACK HANDLER ====================
    
    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle inline button callbacks for order confirmation."""
        query = update.callback_query
        await query.answer()
        
        user_id = query.from_user.id
        if user_id != self.admin_id:
            await query.answer("🚫 Solo el administrador", show_alert=True)
            return
        
        data = query.data
        if not data:
            return
        
        # Parse callback data: action_orderid
        if '_' not in data:
            return
        
        action, order_id = data.split('_', 1)
        order = pending_orders.get(order_id)
        
        if not order:
            await query.answer("❌ Orden no encontrada", show_alert=True)
            return
        
        if time.time() > order['expires_at']:
            await query.answer("⏰ Expirada", show_alert=True)
            del pending_orders[order_id]
            return
        
        if action == "cancel":
            del pending_orders[order_id]
            await query.edit_message_text("❌ Cancelada")
            return
        
        if action == "confirm":
            await query.edit_message_text("⏳ Ejecutando...")
            await self._execute_order_callback(query, order_id)
            return
        
        # SL/TP adjustments
        if data.startswith(('sl_', 'tp_')):
            parts = data.split('_')
            adj_type = parts[0]  # sl or tp
            direction = parts[1]  # up or down
            oid = '_'.join(parts[2:])
            
            order = pending_orders.get(oid)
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
            
            # Validate SL/TP relative to current price
            price = order['current_price']
            if order['side'] == 'BUY':
                if order['stop_loss'] >= price:
                    order['stop_loss'] = round(price * 0.98, 4)
                if order['take_profit'] <= price:
                    order['take_profit'] = round(price * 1.04, 4)
            else:
                if order['stop_loss'] <= price:
                    order['stop_loss'] = round(price * 1.02, 4)
                if order['take_profit'] >= price:
                    order['take_profit'] = round(price * 0.96, 4)
            
            # Update message
            await self._update_confirmation_display(query, order_id)
    
    async def _execute_order_callback(self, query, order_id: str) -> None:
        """Execute order from callback."""
        order = pending_orders.get(order_id)
        if not order:
            await query.edit_message_text("❌ Orden no encontrada")
            return
        
        # Re-check price
        current_price = self.binance_api.get_current_price(order['symbol'])
        if not current_price:
            await query.edit_message_text("❌ Sin precio actual")
            del pending_orders[order_id]
            return
        
        # Slippage check
        change_pct = abs(current_price - order['current_price']) / order['current_price'] * 100
        if change_pct > config.PRICE_SLIPPAGE_PCT:
            await query.edit_message_text(
                f"🚫 Precio cambió {change_pct:.2f}% > {config.PRICE_SLIPPAGE_PCT}%. Cancelado."
            )
            del pending_orders[order_id]
            return
        
        # Execute
        await query.edit_message_text("⏳ Ejecutando orden...")
        
        result = self.binance_api.place_order(
            symbol=order['symbol'],
            side=order['side'],
            quantity=order['quantity'],
            order_type="MARKET",
            stop_loss=order['stop_loss'],
            take_profit=order['take_profit'],
            market="spot"
        )
        
        if result and 'error' not in result:
            self.orders_today += 1
            self._save_state()
            self._audit_log("EXECUTED", order['symbol'], order['side'], 
                          order['quantity'], "SUCCESS")
            
            await query.edit_message_text(
                f"✅ {order['side']} EJECUTADO\n"
                f"{order['symbol']} | {order['quantity']}\n"
                f"SL: {order['stop_loss']} | TP: {order['take_profit']}"
            )
        else:
            err = result.get('error', 'Error') if result else 'Error'
            await query.edit_message_text(f"❌ Error: {err}")
        
        del pending_orders[order_id]


if __name__ == "__main__":
    bot = TelegramBot(trading_enabled=False)
    bot.application.run_polling()