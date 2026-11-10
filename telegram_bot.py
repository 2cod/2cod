import os
import sys
import subprocess
import logging
from typing import List, Optional
from decimal import Decimal
import pandas as pd     # necesario para RSI y EMA

# telegram bot library
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

# Project imports
import config
from binance_api import BinanceAPI
from kronos import kronos_small
from kronos.kronos_small import plot_candles
import matplotlib.pyplot as plt

# 👉 Aquí agregas las funciones auxiliares
def calculate_rsi(df, period= 14):
    delta = df["close"].diff()
    gain = delta.where(delta > 0, 0)
    loss = -delta.where(delta < 0, 0)

    avg_gain = gain.rolling(period).mean()
    avg_loss = loss.rolling(period).mean()

    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    return rsi

def calculate_ema(df, span):
    return df["close"].ewm(span=span, adjust=False).mean()

# 👉 Nueva función auxiliar para Spot
def to_dicts(raw):
    return [
        {
            "timestamp": r[0], "open": r[1], "high": r[2], "low": r[3],
            "close": r[4], "volume": r[5], "close_time": r[6],
            "quote_asset_volume": r[7], "trades": r[8],
            "taker_buy_base": r[9], "taker_buy_quote": r[10], "ignore": r[11]
        }
        for r in raw
    ] if raw else []

# Configure logging
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class TelegramBot:
    """
    Initializes the Telegram bot, defines command handlers (e.g., /balance, /invest, /withdraw, /price),
    and orchestrates calls to `binance_api` based on user input.
    """

    def __init__(self):
        """
        Initializes the Telegram bot with the bot token and sets up command handlers.
        Initializes the Binance API client.
        Raises ValueError if Telegram bot token or admin ID are not configured.
        """
        if not config.TELEGRAM_TOKEN:
            raise ValueError("Telegram bot token (TELEGRAM_BOT_TOKEN) must be set in config.")
        if not config.TELEGRAM_ADMIN_ID:
            raise ValueError("Telegram admin ID (TELEGRAM_ADMIN_ID) must be set in config for security.")

        self.binance_api = BinanceAPI()
        # Ensure admin ID is an integer for direct comparison
        try:
            self.admin_id = int(config.TELEGRAM_ADMIN_ID)
        except ValueError:
            raise ValueError("TELEGRAM_ADMIN_ID must be a valid integer representing the Telegram user ID.")

        self.application=Application.builder().token(config.TELEGRAM_TOKEN).build()  
        # Registro de comandos
        self.application.add_handler(CommandHandler("start", self.start))
        self.application.add_handler(CommandHandler("balance", self.balance))
        self.application.add_handler(CommandHandler("invest", self.invest))
        self.application.add_handler(CommandHandler("withdraw", self.withdraw))
        self.application.add_handler(CommandHandler("price", self.price))
        self.application.add_handler(CommandHandler("stocks", self.stocks))
        self.application.add_handler(CommandHandler("market", self.market))
        self.application.add_handler(CommandHandler("backtest", self.run_backtest))
        self.application.add_handler(CommandHandler("buy", self.buy_asset))
        self.application.add_handler(CommandHandler("sell", self.sell_asset))

        logger.info("Telegram Bot initialized with command handlers.")

    def _is_admin(self, user_id: int) -> bool:
        """Checks if the given user ID is the configured Telegram admin ID."""
        return user_id == self.admin_id

    async def _send_unauthorized_message(self, update: Update) -> None:
        """Sends an unauthorized access message to the user and logs the attempt."""
        if update.message:
            await update.message.reply_text("🚫 Unauthorized access. This bot is restricted to its owner.")
        _uid = update.effective_user.id if update.effective_user else "unknown"
        logger.warning(f"Unauthorized access attempt by user ID: {_uid}")

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handles the /start command. Greets the user and explains available commands."""
        if update.message:
            await update.message.reply_text(
                "Welcome to your Binance Trading Bot! I can help you manage your funds securely.\n\n"
                "Available commands:\n"
                "/balance - Check your account balance for key assets.\n"
                "/invest <SYMBOL> <AMOUNT> - Place a market buy order (e.g., /invest BTCUSDT 0.001).\n"
                "/withdraw <ASSET> <AMOUNT> <ADDRESS> [NETWORK] - Withdraw assets (e.g., /withdraw USDT 100 <address> ERC20).\n"
                "/price <SYMBOL> - Get the current price of a coin (e.g., /price BTC).\n\n"
                "⚠️ This bot handles real funds. Use with extreme caution and only if you are the authorized admin."
            )
        logger.info(f"User {update.effective_user.id} initiated /start command.")

    async def price(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handles the /price command. Returns the current price of a given symbol."""
        if not context.args:
            await update.message.reply_text("Por favor escribe la moneda. Ejemplo: /price BTC o /price BTCUSDT")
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


    async def balance(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handles the /balance command. Shows balances for Spot and Futures."""
        if not update.effective_user or not self._is_admin(update.effective_user.id):
            await self._send_unauthorized_message(update)
            return
        try:
            spot_balances = self.binance_api.get_all_balances()
            futures_balances = self.binance_api.get_futures_balances()

            response = "--- Spot ---\n"
            for asset, amount in spot_balances.items():
                response += f"{asset}: {amount}\n"
            if not spot_balances:
                response += "No Spot balances found.\n"

            response += "\n--- Futures ---\n"
            for asset, amount in futures_balances.items():
                response += f"{asset}: {amount}\n"
            if not futures_balances:
                response += "No Futures balances found.\n"

            await update.message.reply_text(response)
        except Exception as e:
            await update.message.reply_text(f"Error al obtener balances: {e}")
       


    async def buy_asset(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Ejecuta una orden de compra en Binance."""
        try:
            # Validar que el usuario sea el admin
            if not self._is_admin(update.effective_user.id):
                await self._send_unauthorized_message(update)
                return

            # Argumentos: símbolo y cantidad
            if len(context.args) < 2:
                await update.message.reply_text("⚠️ Uso correcto: /buy <SYMBOL> <AMOUNT>\nEjemplo: /buy BTCUSDT 0.001")
                return

            symbol = context.args[0].upper()
            quantity = float(context.args[1])

            # Crear orden de compra en Binance
            order = self.binance_api.client.create_order(
                symbol=symbol,
                side="BUY",
                type="MARKET",
                quantity=quantity
            )

            if not order:
                await update.message.reply_text("⚠️ Error al ejecutar la compra: respuesta vacía de Binance.")
                return
            _fills = order.get("fills") if isinstance(order, dict) else None
            if _fills:
                _price = _fills[0].get("price", "-") if isinstance(_fills[0], dict) else "-"
            else:
                _price = order.get("price", "-") if isinstance(order, dict) else "-"
            await update.message.reply_text(
                f"✅ Orden de compra ejecutada:\n"
                f"Símbolo: {symbol}\n"
                f"Cantidad: {quantity}\n"
                f"Precio: {_price}"
            )
        except Exception as e:
            await update.message.reply_text(f"⚠️ Error al ejecutar la compra: {e}")
    
    async def sell_asset(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Ejecuta una orden de venta en Binance."""
        try:
            # Validar que el usuario sea el admin
            if not self._is_admin(update.effective_user.id):
                await self._send_unauthorized_message(update)
                return

            # Argumentos: símbolo y cantidad
            if len(context.args) < 2:
                await update.message.reply_text("⚠️ Uso correcto: /sell <SYMBOL> <AMOUNT>\nEjemplo: /sell BTCUSDT 0.001")
                return

            symbol = context.args[0].upper()
            quantity = float(context.args[1])

            # Crear orden de venta en Binance
            order = self.binance_api.client.create_order(
                symbol=symbol,
                side="SELL",
                type="MARKET",
                quantity=quantity
            )

            if not order:
                await update.message.reply_text("⚠️ Error al ejecutar la venta: respuesta vacía de Binance.")
                return
            _fills = order.get("fills") if isinstance(order, dict) else None
            if _fills:
                _price = _fills[0].get("price", "-") if isinstance(_fills[0], dict) else "-"
            else:
                _price = order.get("price", "-") if isinstance(order, dict) else "-"
            await update.message.reply_text(
                f"✅ Orden de venta ejecutada:\n"
                f"Símbolo: {symbol}\n"
                f"Cantidad: {quantity}\n"
                f"Precio: {_price}"
            )
        except Exception as e:
            await update.message.reply_text(f"⚠️ Error al ejecutar la venta: {e}")

    async def stocks(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """
        Muestra un listado amplio de acciones tokenizadas de Wall Street disponibles en Binance.
        """
        symbols = [
            "AAPLUSDT", "TSLAUSDT", "MSFTUSDT", "AMZNUSDT", "GOOGLUSDT",
            "NFLXUSDT", "NVDAUSDT", "METAUSDT", "BABAUSDT", "INTCUSDT",
            "ORCLUSDT", "IBMUSDT", "PYPLUSDT", "ADBEUSDT", "CSCOUSDT",
            "KOUSDT", "PEPUSDT", "MCDUSDT", "NKEUSDT", "WMTUSDT",
            "VUSDT", "JNJUSDT", "DISUSDT", "HDUSDT", "PGUSDT"
            # 👉 Aquí puedes seguir ampliando hasta 50 o 100 símbolos
        ]

        message = "📊 Acciones Tokenizadas en Binance:\n"
        for symbol in symbols:
            try:
                ticker = self.binance_api.get_symbol_ticker(symbol)
                if not ticker or "price" not in ticker:
                    message += f"{symbol}: ❌ No disponible\n"
                else:
                    message += f"{symbol}: {ticker['price']} USDT\n"
            except Exception:
                message += f"{symbol}: ❌ No disponible\n"

        await update.message.reply_text(message)

    async def market(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        symbols_spot = [
            "BTCUSDT", "ETHUSDT", "BNBUSDT", "XRPUSDT", "ADAUSDT",
            "SOLUSDT", "DOGEUSDT", "DOTUSDT", "MATICUSDT", "LTCUSDT"
        ]

        symbols_futures = [
            "AAPLUSDT", "TSLAUSDT", "AMZNUSDT", "MSFTUSDT", "GOOGLUSDT",
            "METAUSDT", "NFLXUSDT", "NVDAUSDT", "BABAUSDT", "ORCLUSDT"
        ]

        msg = "📊 Reporte de mercado con confirmación multi‑marco:\n\n"
        buy_candidates = []

        #   Aqui defines las listas para guardar los dicts
        market_data_spot = []
        market_data_futures = []
    
        # Spot
        msg += "--- Criptomonedas (Spot) ---\n"
        for symbol in set(symbols_spot):
            try:
                raw_1h = self.binance_api.get_historical_data(symbol, interval="1h", market="spot", limit=300)
                raw_4h = self.binance_api.get_historical_data(symbol, interval="4h", market="spot", limit=300)

                # Crear DataFrames con columnas explícitas (Spot devuelve 12 campos OHLCV)
                columns_binance = [
                    "timestamp","open","high","low","close","volume",
                    "close_time","quote_asset_volume","trades",
                    "taker_buy_base","taker_buy_quote","ignore"
                ]

                df_1h = raw_1h if raw_1h is not None else pd.DataFrame()
                df_4h = raw_4h if raw_4h is not None else pd.DataFrame()

                # Verificar que no estén vacíos
                print("DEBUG: df_1h type ->", type(df_1h))
                print("DEBUG: df_4h type ->", type(df_4h))

                if not df_1h.empty and not df_4h.empty:
                    # Convertir columnas numéricas principales
                    for col in ["open","high","low","close","volume"]:
                        df_1h[col] = pd.to_numeric(df_1h[col], errors="coerce")
                        df_4h[col] = pd.to_numeric(df_4h[col], errors="coerce")

                    # Convertir timestamps
                    df_1h["timestamp"] = pd.to_datetime(df_1h["timestamp"], unit="ms", errors="coerce")
                    df_4h["timestamp"] = pd.to_datetime(df_4h["timestamp"], unit="ms", errors="coerce")

                    # 🔎 Debug prints
                    print(f"DEBUG {symbol} df_1h shape: {df_1h.shape}")
                    print(f"DEBUG {symbol} df_4h shape: {df_4h.shape}")
                    print(df_1h.head(2))
                    print(df_4h.head(2))    
                          
                    # Analizar con tu función
                    result_text, result_data = kronos_small.analyze_symbol_multi(
                        df_1h=df_1h,
                        df_4h=df_4h,
                        symbol=symbol
                    )
                    msg += result_text + "\n"
                    market_data_spot.append(result_data)

                    if "BUY ✅" in result_text:
                        buy_candidates.append(result_text)
                else:
                    msg += f"{symbol}: Error, DataFrame vacío\n"
            except Exception as e:
                msg += f"{symbol}: Error ({e})\n"


        # Futures
        msg += "\n--- Acciones Tokenizadas (Futures) ---\n"
        for symbol in set(symbols_futures):
            try:
                raw_15m = self.binance_api.get_historical_data(symbol, interval="15m", market="futures", limit=300)
                raw_1h  = self.binance_api.get_historical_data(symbol, interval="1h",  market="futures", limit=300)
                raw_4h  = self.binance_api.get_historical_data(symbol, interval="4h",  market="futures", limit=300)

                # TEMP DEBUG for GOOGLUSDT
                if symbol == "GOOGLUSDT":
                    logger.warning(f"[DEBUG] {symbol} raw_15m: {'DataFrame' if raw_15m is not None and not raw_15m.empty else 'None/empty'} (type={type(raw_15m).__name__})")
                    logger.warning(f"[DEBUG] {symbol} raw_1h: {'DataFrame' if raw_1h is not None and not raw_1h.empty else 'None/empty'} (type={type(raw_1h).__name__})")
                    logger.warning(f"[DEBUG] {symbol} raw_4h: {'DataFrame' if raw_4h is not None and not raw_4h.empty else 'None/empty'} (type={type(raw_4h).__name__})")

                if raw_15m is not None and raw_1h is not None and raw_4h is not None:
                    df_15m = pd.DataFrame(raw_15m)
                    df_1h  = pd.DataFrame(raw_1h)
                    df_4h  = pd.DataFrame(raw_4h)

                    for col in ["open","high","low","close","volume"]:
                        df_15m[col] = pd.to_numeric(df_15m[col], errors="coerce")
                        df_1h[col]  = pd.to_numeric(df_1h[col], errors="coerce")
                        df_4h[col]  = pd.to_numeric(df_4h[col], errors="coerce")

                    df_15m["timestamp"] = pd.to_datetime(df_15m["timestamp"], unit="ms")
                    df_1h["timestamp"]  = pd.to_datetime(df_1h["timestamp"], unit="ms")
                    df_4h["timestamp"]  = pd.to_datetime(df_4h["timestamp"], unit="ms")

                    result_text, result_data = kronos_small.analyze_symbol_multi(df_15m, df_1h, df_4h, symbol)
                    msg += result_text + "\n"
                    market_data_futures.append(result_data)

                    if result_data.get("signal") in ["BUY ✅", "SELL ❌"]:
                        plot_candles(df_1h, symbol,
                                    signal=result_data.get("signal"),
                                    stop_loss=result_data.get("stop_loss"),
                                    take_profit=result_data.get("take_profit"))
                        plt.savefig("chart.png")
                        plt.close()
                        with open("chart.png", "rb") as photo:
                            await update.message.reply_photo(photo)

                    if "BUY ✅" in result_text:
                        buy_candidates.append(result_text)
                else:
                    msg += f"{symbol}: Error al obtener datos\n"
            except Exception as e:
                if symbol == "GOOGLUSDT":
                    logger.error(f"[DEBUG] {symbol} EXCEPTION: type={type(e).__name__}, msg={e}")
                msg += f"{symbol}: Error ({e})\n"

        # 👇 Aquí, justo después del bucle, insertas el resumen explicativo
        msg += "\n🤖 Resumen explicativo de JARVIS:\n"
        for data in market_data_futures:
            msg += (
                f"- {data.get('symbol','-')} (Futures):\n"
                f"   • Precio: {data.get('price','-')} USDT\n"
                f"   • RSI15m: {data.get('RSI_15m','-')} | RSI1h: {data.get('RSI_1h','-')} | RSI4h: {data.get('RSI_4h','-')}\n"
                f"   • EMA50: {data.get('EMA50','-')} | EMA200: {data.get('EMA200','-')}\n"
                f"   • Volumen promedio: -\n"
                f"   • ATR: - → estabilidad\n"
                f"   • Señal: {data.get('signal','-')}\n\n"
            )

        # Mostrar oportunidades de compra
        if buy_candidates:
            msg += "\n🔥 Entradas confirmadas de compra:\n"
            for candidate in buy_candidates:
                msg += f"{candidate}\n"
        else:
            msg += "\n⚠️ No se detectaron oportunidades de compra en este momento."

        

        # Resumen explicativo de JARVIS
        explanation = "\n🤖 Resumen explicativo de JARVIS:\n"

        for data in market_data_spot:
            explanation += (
                f"- {data.get('symbol','-')} (Spot):\n"
                f"   • Precio: {data.get('price','-')} USDT\n"
                f"   • RSI1h: {data.get('RSI_1h','-')} | RSI4h: {data.get('RSI_4h','-')}\n"
                f"   • EMA50: {data.get('EMA50','-')} | EMA200: {data.get('EMA200','-')}\n"
                f"   • Señal: {data.get('signal','-')}\n\n"
            )

        for data in market_data_futures:
            atr = data.get("ATR")
            vol = data.get("volume_avg")
            atr_text = "alta volatilidad" if atr is not None and atr > 5 else "estabilidad"
            vol_text = vol if vol is not None else "-"

            explanation += (
                f"- {data.get('symbol','-')} (Futures):\n"
                f"   • Precio: {data.get('price','-')} USDT\n"
                f"   • RSI15m: {data.get('RSI_15m','-')} | RSI1h: {data.get('RSI_1h','-')} | RSI4h: {data.get('RSI_4h','-')}\n"
                f"   • EMA50: {data.get('EMA50','-')} | EMA200: {data.get('EMA200','-')}\n"
                f"   • Volumen promedio: {vol_text}\n"
                f"   • ATR: {atr if atr is not None else '-'} → {atr_text}\n"
                f"   • Señal: {data.get('signal','-')}\n\n"
            )

        # 👉 Enviar reporte corto (Spot + Futures + Entradas confirmadas)
        MAX_LEN = 4000
        for i in range(0, len(msg), MAX_LEN):
            await update.message.reply_text(msg[i:i+MAX_LEN], parse_mode="Markdown")

        # Enviar resumen explicativo de Jarvis
        MAX_LEN = 4000
        for i in range(0, len(explanation), MAX_LEN):
            await update.message.reply_text(explanation[i:i+MAX_LEN], parse_mode="Markdown")   

        # 👉 Nueva función para backtest
    async def run_backtest(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        import subprocess
        result = subprocess.run(
            [sys.executable, "backtest_rsi_ema.py"],
            capture_output=True,
            text=True
        )
        if result.stdout.strip():
            await update.message.reply_text(f"📊 Resumen del backtest:\n{result.stdout}")
        else:
            await update.message.reply_text(f"⚠️ No hubo salida del script.\nError:\n{result.stderr}")

    async def invest(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handles the /invest command. Places a market buy order."""
        if not update.effective_user or not self._is_admin(update.effective_user.id):
            await self._send_unauthorized_message(update)
            return
        if len(context.args) < 2:
            await update.message.reply_text("Uso: /invest SYMBOL AMOUNT (ejemplo: /invest BTCUSDT 0.001)")
            return
        symbol = context.args[0].upper()
        amount = float(context.args[1])
        try:
            order = self.binance_api.place_market_order(symbol, amount)
            await update.message.reply_text(f"Orden de compra realizada: {order}")
        except Exception as e:
            await update.message.reply_text(f"Error al invertir: {e}")

    async def withdraw(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            """Handles the /withdraw command. Withdraws assets to a given address."""
            if not update.effective_user or not self._is_admin(update.effective_user.id):
                await self._send_unauthorized_message(update)
                return
            if len(context.args) < 3:
                await update.message.reply_text("Uso: /withdraw ASSET AMOUNT ADDRESS [NETWORK]")
                return
            asset = context.args[0].upper()
            amount = float(context.args[1])
            address = context.args[2]
            network = context.args[3] if len(context.args) > 3 else None
            try:
                result = self.binance_api.withdraw(asset, amount, address, network)
                await update.message.reply_text(f"Retiro realizado: {result}")
            except Exception as e:
                await update.message.reply_text(f"Error al retirar: {e}")

if __name__ == "__main__":
    bot = TelegramBot()              # crea una instancia de tu clase
    bot.application.run_polling()    # inicia el bot y lo pone a escuchar mensajes
