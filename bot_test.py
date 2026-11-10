import os
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes
from binance.client import Client

# Cargar variables del archivo .env
load_dotenv()

API_KEY = os.getenv("API_KEY")
API_SECRET = os.getenv("API_SECRET")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")

# Validación opcional
if not API_KEY or not API_SECRET or not TELEGRAM_TOKEN:
    raise ValueError("⚠️ Faltan claves en el archivo .env. Revisa API_KEY, API_SECRET y TELEGRAM_TOKEN.")

client = Client(API_KEY, API_SECRET)

# 👋 Saludo inicial
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("¡Hola Rosa! Tu bot ya está vivo 🚀")

async def btc(update: Update, context: ContextTypes.DEFAULT_TYPE):
    price = client.get_symbol_ticker(symbol="BTCUSDT")
    await update.message.reply_text(f"Precio actual de BTC: {price['price']} USDT")

async def xrp(update: Update, context: ContextTypes.DEFAULT_TYPE):
    price = client.get_symbol_ticker(symbol="XRPUSDT")
    await update.message.reply_text(f"Precio actual de XRP: {price['price']} USDT")

async def balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    account = client.get_account()
    balances = account['balances']
    non_zero = [b for b in balances if float(b['free']) > 0 or float(b['locked']) > 0]
    if non_zero:
        msg = "Tus balances:\n"
        for b in non_zero:
            msg += f"{b['asset']}: {b['free']} libres, {b['locked']} bloqueados\n"
    else:
        msg = "No tienes fondos en tu cuenta Binance."
    await update.message.reply_text(msg)

async def price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Por favor escribe la moneda. Ejemplo: /price BTC")
        return
    
    symbol = context.args[0].upper() + "USDT"
    try:
        ticker = client.get_symbol_ticker(symbol=symbol)
        await update.message.reply_text(f"Precio actual de {symbol}: {ticker['price']} USDT")
    except Exception:
        await update.message.reply_text(f"No encontré la moneda {symbol}. Verifica el nombre.")

# 📊 Nuevo comando de reporte de mercado
async def market(update: Update, context: ContextTypes.DEFAULT_TYPE):
    symbols_spot = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "XRPUSDT", "ADAUSDT", "SOLUSDT", "DOGEUSDT", "DOTUSDT", "MATICUSDT", "LTCUSDT"]
    symbols_futures = ["AAPLUSDT", "TSLAUSDT", "AMZNUSDT", "MSFTUSDT", "GOOGLUSDT", "NFLXUSDT", "METAUSDT", "NVDAUSDT"]

    msg = "📊 Reporte de mercado:\n\n"

    # Spot (Criptos)
    msg += "--- Criptomonedas (Spot) ---\n"
    for symbol in symbols_spot:
        try:
            klines = client.get_klines(symbol=symbol, interval="1h", limit=50)
            df = pd.DataFrame(klines, columns=[
                "timestamp","open","high","low","close","volume",
                "close_time","quote_asset_volume","trades",
                "taker_buy_base","taker_buy_quote","ignore"
            ])
            df["close"] = df["close"].astype(float)
            df["rsi"] = ta.rsi(df["close"], length=14)
            df["ema_fast"] = ta.ema(df["close"], length=9)
            df["ema_slow"] = ta.ema(df["close"], length=21)

            latest = df.iloc[-1]
            signal = "HOLD"
            if latest["ema_fast"] > latest["ema_slow"] and latest["rsi"] < 70:
                signal = "BUY"
            elif latest["ema_fast"] < latest["ema_slow"] and latest["rsi"] > 30:
                signal = "SELL"

            msg += f"{symbol}: {latest['close']} USDT | Señal: {signal}\n"
        except Exception:
            msg += f"{symbol}: Error al obtener precio\n"

# Futures (Acciones tokenizadas)
msg += "\n--- Acciones Tokenizadas (Futures) ---\n"
for symbol in symbols_futures:
    try:
        klines = client.futures_klines(symbol=symbol, interval="1h", limit=50)
        df = pd.DataFrame(klines, columns=[
            "timestamp","open","high","low","close","volume",
            "close_time","quote_asset_volume","trades",
            "taker_buy_base","taker_buy_quote","ignore"
        ])
        df["close"] = df["close"].astype(float)
        df["rsi"] = ta.rsi(df["close"], length=14)
        df["ema_fast"] = ta.ema(df["close"], length=9)
        df["ema_slow"] = ta.ema(df["close"], length=21)

        latest = df.iloc[-1]
        signal = "HOLD"
        if latest["ema_fast"] > latest["ema_slow"] and latest["rsi"] < 70:
            signal = "BUY"
        elif latest["ema_fast"] < latest["ema_slow"] and latest["rsi"] > 30:
            signal = "SELL"

        msg += f"{symbol}: {latest['close']} USDT | Señal: {signal}\n"
    except Exception:
        msg += f"{symbol}: Error al analizar\n"

await update.message.reply_text(msg)

# 🚀 Configuración del bot
app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
app.add_handler(CommandHandler("start", start))
app.add_handler(CommandHandler("btc", btc))
app.add_handler(CommandHandler("xrp", xrp))
app.add_handler(CommandHandler("xlm", xlm))
app.add_handler(CommandHandler("balance", balance))
app.add_handler(CommandHandler("price", price))
app.add_handler(CommandHandler("market", market))

app.run_polling()

