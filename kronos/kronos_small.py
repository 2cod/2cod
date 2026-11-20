import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

# Import config at module level to use config values
import config


def calculate_rsi(data, period=None):
    if period is None:
        period = config.RSI_PERIOD
    if "close" not in data.columns:
        # Si falta la columna, devuelve neutro
        return pd.Series([50] * len(data), index=data.index)

    if len(data) < period:
        # Si no hay suficientes velas, devuelve NaN
        return pd.Series([np.nan] * len(data), index=data.index)

    delta = data["close"].diff()
    gain = (delta.where(delta > 0, 0)).rolling(period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(period).mean()

    rs = gain / loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))

    # Devuelve NaN si no se puede calcular, o 50 como fallback
    return rsi.fillna(50)


def calculate_ema(data, period=None):
    if period is None:
        period = config.EMA_FAST  # default to fast EMA
    if "close" not in data.columns:
        return pd.Series([np.nan] * len(data), index=data.index)

    if len(data) < period:
        return pd.Series([np.nan] * len(data), index=data.index)

    return data["close"].ewm(span=period, adjust=False).mean()


def analyze_symbol_multi(df_15m=None, df_1h=None, df_4h=None, symbol=None):
    # --- Validaciones iniciales ---
    if df_1h is None or df_1h.empty:
        return f"{symbol}: Error, DataFrame 1h vacío", {}
    if df_4h is None or df_4h.empty:
        return f"{symbol}: Error, DataFrame 4h vacío", {}

    last_rsi_15m = None

    # --- Indicadores en 15m (si se pasa) ---
    if df_15m is not None and not df_15m.empty:
        df_15m["RSI"] = calculate_rsi(df_15m)
        df_15m["EMA_50"] = calculate_ema(df_15m, config.EMA_FAST)
        df_15m["EMA_200"] = calculate_ema(df_15m, config.EMA_SLOW)
        last_rsi_15m = df_15m.iloc[-1]["RSI"]

    # --- Indicadores en 1h ---
    df_1h["RSI"] = calculate_rsi(df_1h)
    df_1h["EMA_50"] = calculate_ema(df_1h, config.EMA_FAST)
    df_1h["EMA_200"] = calculate_ema(df_1h, config.EMA_SLOW)
    last_rsi_1h = df_1h.iloc[-1]["RSI"]
    last_price = df_1h.iloc[-1]["close"]

    # --- Indicadores en 4h ---
    df_4h["RSI"] = calculate_rsi(df_4h)
    df_4h["EMA_50"] = calculate_ema(df_4h, config.EMA_FAST)
    df_4h["EMA_200"] = calculate_ema(df_4h, config.EMA_SLOW)
    last_rsi_4h = df_4h.iloc[-1]["RSI"]

    # --- Señales básicas ---
    if any(pd.isna(val) for val in [last_rsi_1h, last_rsi_4h, last_price]):
        return f"{symbol}: Error, datos insuficientes", {}

    # Use config RSI thresholds instead of hardcoded values
    if last_rsi_1h < config.RSI_BUY_THRESHOLD_1H and last_rsi_4h < config.RSI_BUY_THRESHOLD_4H:
        signal = "BUY ✅"
        stop_loss = round(last_price * (1 - config.STOP_LOSS_PCT), 4)
        take_profit = round(last_price * (1 + config.TAKE_PROFIT_PCT), 4)
        result_text = (
            f"{symbol}: {last_price} USDT | RSI1h {last_rsi_1h:.2f} | "
            f"RSI4h {last_rsi_4h:.2f} | {signal}\n"
            f"Stop Loss: {stop_loss} | Take Profit: {take_profit}"
        )
    elif last_rsi_1h > config.RSI_SELL_THRESHOLD_1H and last_rsi_4h > config.RSI_SELL_THRESHOLD_4H:
        signal = "SELL ❌"
        result_text = (
            f"{symbol}: {last_price} USDT | RSI1h {last_rsi_1h:.2f} | "
            f"RSI4h {last_rsi_4h:.2f} | {signal}"
        )
    else:
        signal = "⚠️ Observación"
        result_text = (
            f"{symbol}: {last_price} USDT | RSI1h {last_rsi_1h:.2f} | "
            f"RSI4h {last_rsi_4h:.2f} | {signal}"
        )

    # --- Diccionario de salida ---
    result_data = {
        "symbol": symbol,
        "price": last_price,
        "RSI_15m": last_rsi_15m,
        "RSI_1h": last_rsi_1h,
        "RSI_4h": last_rsi_4h,
        "EMA50": df_1h.iloc[-1]["EMA_50"],
        "EMA200": df_1h.iloc[-1]["EMA_200"],
        "signal": signal,
        "stop_loss": stop_loss if signal == "BUY ✅" else None,
        "take_profit": take_profit if signal == "BUY ✅" else None 
    }

    return result_text, result_data


# --- Función de gráficos ---
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

def plot_candles(df, symbol, signal=None, stop_loss=None, take_profit=None):
    # Usamos las últimas 50 velas para que sea más claro
    df_plot = df.tail(50)

    fig, ax = plt.subplots(figsize=(12,6))

    # Dibujar velas (open, high, low, close)
    for idx, row in df_plot.iterrows():
        color = "green" if row["close"] >= row["open"] else "red"
        ax.plot([row["timestamp"], row["timestamp"]], [row["low"], row["high"]], color=color)
        ax.plot([row["timestamp"], row["timestamp"]], [row["open"], row["close"]], linewidth=6, color=color)

    # Dibujar EMA50 y EMA200
    df_plot["EMA50"] = df_plot["close"].rolling(window=config.EMA_FAST).mean()
    df_plot["EMA200"] = df_plot["close"].rolling(window=config.EMA_SLOW).mean()

    ax.plot(df_plot["timestamp"], df_plot["EMA50"], label="EMA50", color="orange", linewidth=2)
    ax.plot(df_plot["timestamp"], df_plot["EMA200"], label="EMA200", color="blue", linewidth=2)    

    # Señales
    if signal == "BUY ✅":
        ax.axhline(stop_loss, color="red", linestyle="--", label="Stop Loss")
        ax.axhline(take_profit, color="blue", linestyle="--", label="Take Profit")
        ax.text(df_plot["timestamp"].iloc[-1], df_plot["close"].iloc[-1], "BUY ✅", color="green", fontsize=12)

    elif signal == "SELL ❌":
        ax.text(df_plot["timestamp"].iloc[-1], df_plot["close"].iloc[-1], "SELL ❌", color="red", fontsize=12)

    # Formato de fechas en eje X
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d %H:%M"))
    plt.xticks(rotation=45)

    ax.set_title(f"{symbol} - Últimas 50 velas")
    ax.set_ylabel("Precio (USDT)")
    ax.legend()