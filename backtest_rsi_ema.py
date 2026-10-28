import ccxt
import pandas as pd
import backtrader as bt
import csv
import os

# Carpeta en disco D para guardar resultados
output_dir = r"D:\BotSignals"
os.makedirs(output_dir, exist_ok=True)

# Inicializar Binance en modo Futures (para que reconozca AAPLUSDT, TSLAUSDT, etc.)
exchange = ccxt.binance({
    'options': {
        'defaultType': 'future'   # Esto habilita los mercados de futuros
    }
})

# Lista de símbolos: cripto (spot) + acciones tokenizadas (futures)
symbols = [
    "BTC/USDT",    # Cripto spot
    "ETH/USDT",    # Cripto spot
    "AAPLUSDT",    # Apple
    "TSLAUSDT",    # Tesla
    "AMZNUSDT",    # Amazon
    "MSFTUSDT",    # Microsoft
    "NVDAUSDT",    # Nvidia
    "METAUSDT",    # Meta (Facebook)
    "NFLXUSDT",    # Netflix
    "BABAUSDT",    # Alibaba
    "ORCLUSDT"     # Oracle
]

# Estrategia RSI + EMA con stop-loss y take-profit
class RSIMAStrategy(bt.Strategy):
    params = (
        ('rsi_period', 14),
        ('ema_fast', 50),   # EMA rápida
        ('ema_slow', 200),  # EMA lenta
        ('stop_loss', 0.02),   # 2% Stop-Loss
        ('take_profit', 0.05)  # 5% Take-Profit
    )

    def __init__(self):
        self.rsi = bt.indicators.RSI_SMA(self.data.close, period=self.params.rsi_period)
        self.ema_fast = bt.indicators.EMA(self.data.close, period=self.params.ema_fast)
        self.ema_slow = bt.indicators.EMA(self.data.close, period=self.params.ema_slow)
        self.order = None
        self.entry_price = None
        self.trades = []
        self.equity = 100.0  # capital inicial simulado
        self.csv_file = os.path.join(output_dir, f"{self.data._name.replace('/','_')}_signals.csv")

        # Crear archivo CSV
        with open(self.csv_file, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["Fecha", "Precio", "Señal"])

    def next(self):
        signal = "HOLD ⏸️"

        # Entrada en BUY
        if self.rsi[0] < 40 and self.ema_fast[0] > self.ema_slow[0] and not self.order:
            signal = "BUY ✅"
            self.order = "LONG"
            self.entry_price = self.data.close[0]

        # Entrada en SELL
        elif self.rsi[0] > 65 and self.ema_fast[0] < self.ema_slow[0] and not self.order:
            signal = "SELL ❌"
            self.order = "SHORT"
            self.entry_price = self.data.close[0]

        # Gestión de riesgo
        elif self.order == "LONG":
            if self.data.close[0] <= self.entry_price * (1 - self.params.stop_loss):
                signal = "STOP-LOSS 🔻"
                self.trades.append(-self.params.stop_loss * 100)
                self.equity *= (1 - self.params.stop_loss)
                self.order = None
            elif self.data.close[0] >= self.entry_price * (1 + self.params.take_profit):
                signal = "TAKE-PROFIT 🚀"
                self.trades.append(self.params.take_profit * 100)
                self.equity *= (1 + self.params.take_profit)
                self.order = None

        elif self.order == "SHORT":
            if self.data.close[0] >= self.entry_price * (1 + self.params.stop_loss):
                signal = "STOP-LOSS 🔻"
                self.trades.append(-self.params.stop_loss * 100)
                self.equity *= (1 - self.params.stop_loss)
                self.order = None
            elif self.data.close[0] <= self.entry_price * (1 - self.params.take_profit):
                signal = "TAKE-PROFIT 🚀"
                self.trades.append(self.params.take_profit * 100)
                self.equity *= (1 + self.params.take_profit)
                self.order = None

        # Guardar señal en CSV
        with open(self.csv_file, "a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([self.data.datetime.date(0), self.data.close[0], signal])

    def stop(self):
        # Calcular métricas al final
        total_return = (self.equity - 100.0) / 100.0 * 100
        wins = len([t for t in self.trades if t > 0])
        losses = len([t for t in self.trades if t < 0])
        ratio = (wins / (wins + losses) * 100) if (wins + losses) > 0 else 0
        drawdown = min(self.trades) if self.trades else 0

        # Guardar métricas en CSV
        with open(self.csv_file, "a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([])
            writer.writerow(["--- MÉTRICAS ---"])
            writer.writerow([f"Ganancia total: {total_return:.2f}%"])
            writer.writerow([f"Ratio de aciertos: {ratio:.2f}%"])
            writer.writerow([f"Máximo drawdown: {drawdown:.2f}%"])


# Loop principal: descargar datos y correr estrategia
for symbol in symbols:
    try:
        print(f"Procesando {symbol}...")
        bars = exchange.fetch_ohlcv(symbol, timeframe='1h', limit=500)
        df = pd.DataFrame(bars, columns=['timestamp','open','high','low','close','volume'])
        df['datetime'] = pd.to_datetime(df['timestamp'], unit='ms')

        data = bt.feeds.PandasData(dataname=df, datetime='datetime', open='open',
                                   high='high', low='low', close='close', volume='volume')

        cerebro = bt.Cerebro()
        cerebro.addstrategy(RSIMAStrategy)
        cerebro.adddata(data, name=symbol)
        cerebro.run()

    except Exception as e:
        print(f"Error procesando {symbol}: {e}")


# --- Script auxiliar de consolidación ---
print("\nResumen consolidado de métricas:\n")

for symbol in symbols:
    csv_file = os.path.join(output_dir, f"{symbol.replace('/','_')}_signals.csv")
    if os.path.exists(csv_file):
        with open(csv_file, "r", encoding="utf-8") as f:
            lines = f.readlines()
            # Buscar métricas al final del archivo
            metrics = [line.strip() for line in lines if "Ganancia total" in line or "Ratio de aciertos" in line or "Máximo drawdown" in line]
            if metrics:
                print(f"--- {symbol} ---")
                for m in metrics:
                    print(m)
                print()