#!/usr/bin/env python3
"""
=============================================================================
BACKTESTING ENGINE + PAPER TRADING PARA ESTRATEGIA RSI/EMA
=============================================================================
Ultra-ligero: Parquet comprimido, float32, walk-forward, paper trading.
=============================================================================

DEPENDENCIAS:
    pip install pandas numpy pyarrow python-binance ta-lib

    # Si ta-lib falla en Windows:
    # pip install TA-Lib (requiere Visual C++ Build Tools)
    # Alternativa sin ta-lib: usar implementación pandas/numpy incluida

USO:
    # Backtesting histórico (1-2 años):
    python backtest_engine.py --mode backtest --symbol BTCUSDT --interval 1h --days 365

    # Paper trading (simulación en tiempo real):
    python backtest_engine.py --mode paper --symbol BTCUSDT --interval 15m

    # Walk-forward analysis:
    python backtest_engine.py --mode walkforward --symbol BTCUSDT --interval 1h --windows 12
=============================================================================
"""

# =============================================================================
# BLOQUE DE DEPENDENCIAS - EJECUTAR ANTES DE CORRER
# =============================================================================
# pip install pandas numpy pyarrow python-binance
# pip install ta-lib  # Opcional: para ADX nativo (requiere Visual C++ Build Tools en Windows)
# Si ta-lib no disponible, se usa implementación pandas/numpy incluida abajo
# =============================================================================

import os
import sys
import gc
import warnings
import argparse
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, List, Tuple, Any
from dataclasses import dataclass, asdict
import json

warnings.filterwarnings("ignore")

try:
    import pandas as pd
    import numpy as np
    import pyarrow as pa
    import pyarrow.parquet as pq
except ImportError as e:
    print(f"[ERROR] Dependencia faltante: {e}")
    print("Ejecuta: pip install pandas numpy pyarrow python-binance")
    sys.exit(1)

try:
    from binance.client import Client
    from binance.exceptions import BinanceAPIException, BinanceRequestException
except ImportError:
    print("[ERROR] Falta python-binance: pip install python-binance")
    sys.exit(1)

# =============================================================================
# IMPLEMENTACIÓN LIGERA DE INDICADORES (SIN TA-LIB)
# =============================================================================

def rsi_pandas(close: np.ndarray, period: int = 14) -> np.ndarray:
    """RSI vectorizado con float32 - sin ta-lib."""
    if len(close) < period + 1:
        return np.full(len(close), 50.0, dtype=np.float32)
    
    close_f32 = close.astype(np.float32)
    delta = np.diff(close_f32, prepend=close_f32[0])
    gain = np.where(delta > 0, delta, 0.0)
    loss = np.where(delta < 0, -delta, 0.0)
    
    # EMA de gain/loss (Wilder's smoothing)
    alpha = 1.0 / period
    gain_ema = np.zeros_like(gain, dtype=np.float32)
    loss_ema = np.zeros_like(loss, dtype=np.float32)
    gain_ema[0] = gain[0]
    loss_ema[0] = loss[0]
    
    for i in range(1, len(gain)):
        gain_ema[i] = alpha * gain[i] + (1 - alpha) * gain_ema[i-1]
        loss_ema[i] = alpha * loss[i] + (1 - alpha) * loss_ema[i-1]
    
    rs = gain_ema / (loss_ema + 1e-10)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return rsi.astype(np.float32)


def ema_pandas(close: np.ndarray, period: int) -> np.ndarray:
    """EMA vectorizado con float32."""
    if len(close) < period:
        return np.full(len(close), np.nan, dtype=np.float32)
    
    close_f32 = close.astype(np.float32)
    alpha = 2.0 / (period + 1.0)
    ema = np.zeros_like(close_f32, dtype=np.float32)
    ema[0] = close_f32[0]
    
    for i in range(1, len(close_f32)):
        ema[i] = alpha * close_f32[i] + (1 - alpha) * ema[i-1]
    
    # Primeros period-1 son NaN
    ema[:period-1] = np.nan
    return ema.astype(np.float32)


def adx_pandas(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    """ADX ligero vectorizado (sin ta-lib). Retorna ADX +DI -DI."""
    if len(close) < period + 1:
        return np.full(len(close), 25.0, dtype=np.float32), np.full(len(close), 25.0, dtype=np.float32), np.full(len(close), 25.0, dtype=np.float32)
    
    high_f32 = high.astype(np.float32)
    low_f32 = low.astype(np.float32)
    close_f32 = close.astype(np.float32)
    
    # True Range
    tr1 = high_f32[1:] - low_f32[1:]
    tr2 = np.abs(high_f32[1:] - close_f32[:-1])
    tr3 = np.abs(low_f32[1:] - close_f32[:-1])
    tr = np.maximum(tr1, np.maximum(tr2, tr3))
    tr = np.concatenate([[high_f32[0] - low_f32[0]], tr])
    
    # Directional Movement
    up_move = high_f32[1:] - high_f32[:-1]
    down_move = low_f32[:-1] - low_f32[1:]
    
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    
    plus_dm = np.concatenate([[0.0], plus_dm])
    minus_dm = np.concatenate([[0.0], minus_dm])
    
    # Wilder's smoothing
    alpha = 1.0 / period
    
    tr_smooth = np.zeros_like(tr, dtype=np.float32)
    plus_dm_smooth = np.zeros_like(plus_dm, dtype=np.float32)
    minus_dm_smooth = np.zeros_like(minus_dm, dtype=np.float32)
    
    tr_smooth[0] = tr[0]
    plus_dm_smooth[0] = plus_dm[0]
    minus_dm_smooth[0] = minus_dm[0]
    
    for i in range(1, len(tr)):
        tr_smooth[i] = alpha * tr[i] + (1 - alpha) * tr_smooth[i-1]
        plus_dm_smooth[i] = alpha * plus_dm[i] + (1 - alpha) * plus_dm_smooth[i-1]
        minus_dm_smooth[i] = alpha * minus_dm[i] + (1 - alpha) * minus_dm_smooth[i-1]
    
    plus_di = 100.0 * plus_dm_smooth / (tr_smooth + 1e-10)
    minus_di = 100.0 * minus_dm_smooth / (tr_smooth + 1e-10)
    dx = 100.0 * np.abs(plus_di - minus_di) / (plus_di + minus_di + 1e-10)
    
    # ADX = EMA of DX
    adx = np.zeros_like(dx, dtype=np.float32)
    adx[0] = dx[0]
    adx_alpha = 1.0 / period
    for i in range(1, len(dx)):
        adx[i] = adx_alpha * dx[i] + (1 - adx_alpha) * adx[i-1]
    
    return adx.astype(np.float32), plus_di.astype(np.float32), minus_di.astype(np.float32)


def atr_pandas(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    """ATR ligero."""
    if len(close) < period + 1:
        return np.full(len(close), 0.0, dtype=np.float32)
    
    high_f32 = high.astype(np.float32)
    low_f32 = low.astype(np.float32)
    close_f32 = close.astype(np.float32)
    
    tr1 = high_f32[1:] - low_f32[1:]
    tr2 = np.abs(high_f32[1:] - close_f32[:-1])
    tr3 = np.abs(low_f32[1:] - close_f32[:-1])
    tr = np.maximum(tr1, np.maximum(tr2, tr3))
    tr = np.concatenate([[high_f32[0] - low_f32[0]], tr])
    
    alpha = 1.0 / period
    atr = np.zeros_like(tr, dtype=np.float32)
    atr[0] = tr[0]
    for i in range(1, len(tr)):
        atr[i] = alpha * tr[i] + (1 - alpha) * atr[i-1]
    
    return atr.astype(np.float32)


# =============================================================================
# CONFIGURACIÓN Y DATACLASSES
# =============================================================================

@dataclass
class BacktestConfig:
    """Configuración ultra-ligera para backtesting."""
    symbol: str = "BTCUSDT"
    interval: str = "1h"
    days: int = 365
    testnet: bool = True
    api_key: str = ""
    api_secret: str = ""
    
    # Estrategia
    rsi_period: int = 14
    ema_fast: int = 50
    ema_slow: int = 200
    rsi_buy_1h: float = 40.0
    rsi_buy_4h: float = 60.0
    rsi_sell_1h: float = 65.0
    rsi_sell_4h: float = 60.0
    stop_loss_pct: float = 0.02
    take_profit_pct: float = 0.04
    
    # Filtros de régimen
    use_adx_filter: bool = True
    adx_threshold: float = 25.0
    use_volatility_filter: bool = True
    volatility_lookback: int = 20
    volatility_threshold_pct: float = 50.0  # Percentil
    
    # Datos - GUARDADO EN D: PARA EVITAR SATURAR C:
    data_dir: str = "D:/binance_backtest_data"
    use_parquet: bool = True
    compression: str = "snappy"
    
    # Paper trading
    initial_capital: float = 10000.0
    max_position_pct: float = 100.0  # % del capital por trade
    max_open_positions: int = 3
    fee_pct: float = 0.001  # 0.1% fee


@dataclass
class Trade:
    """Registro de trade ultra-ligero."""
    entry_time: int  # timestamp ms
    exit_time: int
    symbol: str
    side: str  # BUY/SELL
    entry_price: float
    exit_price: float
    quantity: float
    pnl_pct: float
    pnl_usd: float
    stop_loss: float
    take_profit: float
    exit_reason: str  # SL/TP/SIGNAL/TIMEOUT
    rsi_1h: float
    rsi_4h: float
    adx: float
    
    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class BacktestResult:
    """Resultado de backtest ultra-compacto."""
    symbol: str
    interval: str
    start_date: str
    end_date: str
    total_bars: int
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    profit_factor: float
    total_return_pct: float
    total_return_usd: float
    max_drawdown_pct: float
    max_drawdown_usd: float
    sharpe_ratio: float
    avg_trade_duration_h: float
    trades: List[Trade]
    
    def to_dict(self) -> dict:
        d = asdict(self)
        d['trades'] = [t.to_dict() for t in self.trades]
        return d


# =============================================================================
# GESTOR DE DATOS ULTRA-LIGERO (PARQUET)
# =============================================================================

class DataManager:
    """Gestión de datos históricos en Parquet comprimido."""
    
    def __init__(self, config: BacktestConfig):
        self.config = config
        self.data_path = Path(config.data_dir) / config.symbol / config.interval
        self.data_path.mkdir(parents=True, exist_ok=True)
        
        # Cliente Binance
        self.client = Client(config.api_key, config.api_secret, testnet=config.testnet)
        
    def _get_parquet_path(self, start_ms: int, end_ms: int) -> Path:
        """Ruta de archivo Parquet por rango temporal."""
        return self.data_path / f"{start_ms}_{end_ms}.parquet"
    
    def _fetch_klines(self, symbol: str, interval: str, start_ms: int, end_ms: int, market: str = "spot") -> Optional[pd.DataFrame]:
        """Descarga klines de Binance en chunks."""
        all_klines = []
        current_start = start_ms
        limit = 1000  # Máximo por request
        
        while current_start < end_ms:
            try:
                if market == "spot":
                    klines = self.client.get_klines(
                        symbol=symbol,
                        interval=interval,
                        limit=limit,
                        startTime=current_start,
                        endTime=end_ms
                    )
                else:
                    klines = self.client.futures_klines(
                        symbol=symbol,
                        interval=interval,
                        limit=limit,
                        startTime=current_start,
                        endTime=end_ms
                    )
            except (BinanceAPIException, BinanceRequestException) as e:
                print(f"[ERROR] Binance API: {e}")
                return None
            
            if not klines:
                break
                
            all_klines.extend(klines)
            current_start = klines[-1][6] + 1  # close_time + 1ms
            
            if len(klines) < limit:
                break
        
        if not all_klines:
            return None
        
        # DataFrame optimizado
        df = pd.DataFrame(all_klines, columns=[
            "timestamp", "open", "high", "low", "close", "volume",
            "close_time", "quote_asset_volume", "trades",
            "taker_buy_base", "taker_buy_quote", "ignore"
        ])
        
        # Solo columnas esenciales, float32
        essential_cols = ["timestamp", "open", "high", "low", "close", "volume"]
        df = df[essential_cols].copy()
        
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype(np.float32)
        
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
        
        # Eliminar vela incompleta actual
        df = df.iloc[:-1].copy()
        
        if df.empty:
            return None
            
        return df
    
    def download_and_save(self, start_date: str, end_date: str, market: str = "spot") -> Path:
        """Descarga y guarda en Parquet comprimido."""
        start_ms = int(pd.Timestamp(start_date, tz="UTC").timestamp() * 1000)
        end_ms = int(pd.Timestamp(end_date, tz="UTC").timestamp() * 1000)
        
        parquet_path = self._get_parquet_path(start_ms, end_ms)
        
        if parquet_path.exists():
            print(f"[CACHE] Usando datos existentes: {parquet_path}")
            return parquet_path
        
        print(f"[DOWNLOAD] Descargando {self.config.symbol} {self.config.interval} {start_date} -> {end_date}...")
        df = self._fetch_klines(self.config.symbol, self.config.interval, start_ms, end_ms, market)
        
        if df is None or df.empty:
            raise ValueError("No se obtuvieron datos de Binance")
        
        # Guardar Parquet comprimido
        table = pa.Table.from_pandas(df)
        pq.write_table(table, parquet_path, compression=self.config.compression)
        
        size_mb = parquet_path.stat().st_size / (1024 * 1024)
        print(f"[SAVED] {len(df)} velas -> {parquet_path} ({size_mb:.2f} MB)")
        
        # Limpieza agresiva
        del df, table
        gc.collect()
        
        return parquet_path
    
    def load_data(self, start_date: str, end_date: str) -> pd.DataFrame:
        """Carga datos de Parquet (solo columnas necesarias)."""
        start_ms = int(pd.Timestamp(start_date, tz="UTC").timestamp() * 1000)
        end_ms = int(pd.Timestamp(end_date, tz="UTC").timestamp() * 1000)
        
        parquet_path = self._get_parquet_path(start_ms, end_ms)
        
        if not parquet_path.exists():
            raise FileNotFoundError(f"No existe datos: {parquet_path}")
        
        # Leer solo columnas necesarias
        columns = ["timestamp", "open", "high", "low", "close", "volume"]
        table = pq.read_table(parquet_path, columns=columns)
        df = table.to_pandas()
        
        # Filtrar por rango exacto
        start_ts = pd.Timestamp(start_date, tz="UTC")
        end_ts = pd.Timestamp(end_date, tz="UTC")
        df = df[(df["timestamp"] >= start_ts) & (df["timestamp"] <= end_ts)].copy()
        
        return df


# =============================================================================
# MOTOR DE ESTRATEGIA VECTORIZADO (FLOAT32, SIN DUPLICAR DATAFRAMES)
# =============================================================================

class StrategyEngine:
    """Motor de estrategia RSI/EMA con filtros de régimen - ultra-optimizado."""
    
    def __init__(self, config: BacktestConfig):
        self.config = config
    
    def compute_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Calcula todos los indicadores in-place con float32."""
        close = df["close"].values.astype(np.float32)
        high = df["high"].values.astype(np.float32)
        low = df["low"].values.astype(np.float32)
        
        # RSI
        df["rsi"] = rsi_pandas(close, self.config.rsi_period)
        
        # EMAs
        df["ema_fast"] = ema_pandas(close, self.config.ema_fast)
        df["ema_slow"] = ema_pandas(close, self.config.ema_slow)
        
        # ADX si filtro activo
        if self.config.use_adx_filter:
            adx, plus_di, minus_di = adx_pandas(high, low, close)
            df["adx"] = adx
            df["plus_di"] = plus_di
            df["minus_di"] = minus_di
        
        # ATR para volatilidad
        if self.config.use_volatility_filter:
            atr = atr_pandas(high, low, close, self.config.volatility_lookback)
            df["atr"] = atr
            df["atr_pct"] = (atr / close * 100).astype(np.float32)
        
        return df
    
    def generate_signals(self, df_1h: pd.DataFrame, df_4h: pd.DataFrame) -> pd.DataFrame:
        """Genera señales BUY/SELL/HOLD con walk-forward (sin look-ahead)."""
        # Merge 4h into 1h (forward fill - solo datos pasados)
        df = df_1h.copy()
        
        # Añadir RSI 4h via merge_asof (solo datos pasados)
        df_4h_renamed = df_4h[["timestamp", "rsi"]].rename(columns={"rsi": "rsi_4h"})
        df = pd.merge_asof(
            df.sort_values("timestamp"),
            df_4h_renamed.sort_values("timestamp"),
            on="timestamp",
            direction="backward"  # Solo datos pasados - CRÍTICO para walk-forward
        )
        
        # Señales vectorizadas
        buy_cond = (
            (df["rsi"] < self.config.rsi_buy_1h) & 
            (df["rsi_4h"] < self.config.rsi_buy_4h)
        )
        sell_cond = (
            (df["rsi"] > self.config.rsi_sell_1h) & 
            (df["rsi_4h"] > self.config.rsi_sell_4h)
        )
        
        df["signal"] = np.where(buy_cond, 1, np.where(sell_cond, -1, 0)).astype(np.int8)
        
        # Filtros de régimen
        if self.config.use_adx_filter:
            df["signal"] = np.where(df["adx"] >= self.config.adx_threshold, df["signal"], 0)
        
        if self.config.use_volatility_filter:
            # Filtrar volatilidad extrema (percentil)
            vol_threshold = df["atr_pct"].quantile(self.config.volatility_threshold_pct / 100)
            df["signal"] = np.where(df["atr_pct"] <= vol_threshold, df["signal"], 0)
        
        # EMA trend filter (opcional)
        trend_up = df["ema_fast"] > df["ema_slow"]
        df["signal"] = np.where(trend_up | (df["signal"] == -1), df["signal"], 0)  # No buy en downtrend
        
        return df


# =============================================================================
# BACKTESTING ENGINE (WALK-FORWARD)
# =============================================================================

class BacktestEngine:
    """Motor de backtesting walk-forward con paper trading integrado."""
    
    def __init__(self, config: BacktestConfig):
        self.config = config
        self.data_manager = DataManager(config)
        self.strategy = StrategyEngine(config)
        self.trades: List[Trade] = []
        self.current_position: Optional[Dict] = None
        self.equity_curve: List[float] = []
        self.peak_equity = config.initial_capital
        self.max_drawdown_pct = 0.0
    
    def run_backtest(self, df_1h: pd.DataFrame, df_4h: pd.DataFrame) -> BacktestResult:
        """Ejecuta backtesting walk-forward completo."""
        print(f"[BACKTEST] Iniciando {self.config.symbol} {self.config.interval}...")
        
        # Calcular indicadores
        df_1h = self.strategy.compute_indicators(df_1h)
        df_4h = self.strategy.compute_indicators(df_4h)
        
        # Generar señales
        signals_df = self.strategy.generate_signals(df_1h, df_4h)
        
        # Simulación trade por trade
        equity = self.config.initial_capital
        self.peak_equity = equity
        self.equity_curve = [equity]
        
        position = None
        
        for idx, row in signals_df.iterrows():
            # Actualizar equity curve
            if position:
                # Mark-to-market
                unrealized_pct = (row["close"] - position["entry_price"]) / position["entry_price"]
                if position["side"] == "SELL":
                    unrealized_pct = -unrealized_pct
                current_equity = equity + equity * position["size_pct"] * unrealized_pct
                self.equity_curve.append(current_equity)
            else:
                self.equity_curve.append(equity)
            
            # Actualizar peak y drawdown
            if equity > self.peak_equity:
                self.peak_equity = equity
            dd_pct = (self.peak_equity - equity) / self.peak_equity * 100
            if dd_pct > self.max_drawdown_pct:
                self.max_drawdown_pct = dd_pct
            
            # Verificar salida si hay posición abierta
            if position:
                exit_price, exit_reason = self._check_exit(position, row)
                if exit_price:
                    trade = self._close_position(position, exit_price, exit_reason, row)
                    self.trades.append(trade)
                    equity += trade.pnl_usd
                    position = None
                    continue
            
            # Verificar entrada
            if not position and row["signal"] != 0:
                position = self._open_position(row, signals_df, idx)
        
        # Cerrar posición final si queda abierta
        if position:
            last_row = signals_df.iloc[-1]
            trade = self._close_position(position, last_row["close"], "END_OF_DATA", last_row)
            self.trades.append(trade)
        
        return self._compile_results()
    
    def _open_position(self, row: pd.Series, signals_df: pd.DataFrame, idx: int) -> Dict:
        """Abre nueva posición."""
        side = "BUY" if row["signal"] == 1 else "SELL"
        entry_price = float(row["close"])
        stop_loss = entry_price * (1 - self.config.stop_loss_pct) if side == "BUY" else entry_price * (1 + self.config.stop_loss_pct)
        take_profit = entry_price * (1 + self.config.take_profit_pct) if side == "BUY" else entry_price * (1 - self.config.take_profit_pct)
        
        # Size = % del equity actual
        equity = self.equity_curve[-1]
        position_size_usd = equity * (self.config.max_position_pct / 100)
        quantity = position_size_usd / entry_price
        
        return {
            "side": side,
            "entry_price": entry_price,
            "quantity": quantity,
            "size_pct": self.config.max_position_pct / 100,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "entry_time": int(row["timestamp"].timestamp() * 1000),
            "entry_idx": idx,
            "rsi_1h": float(row["rsi"]),
            "rsi_4h": float(row["rsi_4h"]),
            "adx": float(row.get("adx", 25.0)),
        }
    
    def _check_exit(self, position: Dict, row: pd.Series) -> Tuple[Optional[float], str]:
        """Verifica condiciones de salida."""
        price = float(row["close"])
        
        if position["side"] == "BUY":
            if price <= position["stop_loss"]:
                return position["stop_loss"], "STOP_LOSS"
            if price >= position["take_profit"]:
                return position["take_profit"], "TAKE_PROFIT"
            # Signal reversal
            if row["signal"] == -1:
                return price, "SIGNAL_REVERSAL"
        else:  # SELL
            if price >= position["stop_loss"]:
                return position["stop_loss"], "STOP_LOSS"
            if price <= position["take_profit"]:
                return position["take_profit"], "TAKE_PROFIT"
            if row["signal"] == 1:
                return price, "SIGNAL_REVERSAL"
        
        return None, ""
    
    def _close_position(self, position: Dict, exit_price: float, reason: str, row: pd.Series) -> Trade:
        """Cierra posición y registra trade."""
        entry_price = position["entry_price"]
        quantity = position["quantity"]
        side = position["side"]
        
        if side == "BUY":
            pnl_pct = (exit_price - entry_price) / entry_price * 100
        else:
            pnl_pct = (entry_price - exit_price) / entry_price * 100
        
        # Fee
        fee = (entry_price + exit_price) * quantity * self.config.fee_pct
        pnl_usd = pnl_pct / 100 * entry_price * quantity - fee
        
        duration_h = (row["timestamp"].timestamp() - position["entry_time"] / 1000) / 3600
        
        return Trade(
            entry_time=position["entry_time"],
            exit_time=int(row["timestamp"].timestamp() * 1000),
            symbol=self.config.symbol,
            side=side,
            entry_price=entry_price,
            exit_price=exit_price,
            quantity=quantity,
            pnl_pct=pnl_pct,
            pnl_usd=pnl_usd,
            stop_loss=position["stop_loss"],
            take_profit=position["take_profit"],
            exit_reason=reason,
            rsi_1h=position["rsi_1h"],
            rsi_4h=position["rsi_4h"],
            adx=position["adx"],
        )
    
    def _compile_results(self) -> BacktestResult:
        """Compila resultados finales."""
        if not self.trades:
            return BacktestResult(
                symbol=self.config.symbol,
                interval=self.config.interval,
                start_date="",
                end_date="",
                total_bars=0,
                total_trades=0,
                winning_trades=0,
                losing_trades=0,
                win_rate=0.0,
                profit_factor=0.0,
                total_return_pct=0.0,
                total_return_usd=0.0,
                max_drawdown_pct=0.0,
                max_drawdown_usd=0.0,
                sharpe_ratio=0.0,
                avg_trade_duration_h=0.0,
                trades=[]
            )
        
        winning = [t for t in self.trades if t.pnl_usd > 0]
        losing = [t for t in self.trades if t.pnl_usd <= 0]
        
        total_pnl = sum(t.pnl_usd for t in self.trades)
        gross_profit = sum(t.pnl_usd for t in winning)
        gross_loss = abs(sum(t.pnl_usd for t in losing))
        
        returns = np.array([t.pnl_pct for t in self.trades], dtype=np.float32)
        sharpe = np.mean(returns) / (np.std(returns) + 1e-10) * np.sqrt(252) if len(returns) > 1 else 0
        
        return BacktestResult(
            symbol=self.config.symbol,
            interval=self.config.interval,
            start_date="",  # Se llena después
            end_date="",
            total_bars=0,  # Se llena después
            total_trades=len(self.trades),
            winning_trades=len(winning),
            losing_trades=len(losing),
            win_rate=len(winning) / len(self.trades) * 100,
            profit_factor=gross_profit / gross_loss if gross_loss > 0 else float('inf'),
            total_return_pct=total_pnl / self.config.initial_capital * 100,
            total_return_usd=total_pnl,
            max_drawdown_pct=self.max_drawdown_pct,
            max_drawdown_usd=self.peak_equity * self.max_drawdown_pct / 100,
            sharpe_ratio=float(sharpe),
            avg_trade_duration_h=np.mean([(t.exit_time - t.entry_time) / 3600000 for t in self.trades]),
            trades=self.trades
        )


# =============================================================================
# PAPER TRADING ENGINE (TIEMPO REAL)
# =============================================================================

class PaperTradingEngine:
    """Motor de paper trading para simulación en tiempo real."""
    
    def __init__(self, config: BacktestConfig):
        self.config = config
        self.strategy = StrategyEngine(config)
        self.data_manager = DataManager(config)
        self.position: Optional[Dict] = None
        self.equity = config.initial_capital
        self.trades: List[Trade] = []
        self.metrics_file = Path(config.data_dir) / "paper_trading_metrics.json"
    
    def load_state(self):
        """Carga estado previo si existe."""
        if self.metrics_file.exists():
            with open(self.metrics_file) as f:
                data = json.load(f)
            self.equity = data.get("equity", self.config.initial_capital)
            self.trades = [Trade(**t) for t in data.get("trades", [])]
    
    def save_state(self):
        """Guarda estado actual (solo métricas clave)."""
        data = {
            "equity": self.equity,
            "trades": [t.to_dict() for t in self.trades[-100:]],  # Solo últimos 100
            "updated": datetime.now(timezone.utc).isoformat()
        }
        with open(self.metrics_file, "w") as f:
            json.dump(data, f)
    
    def process_new_candle(self, df_1h: pd.DataFrame, df_4h: pd.DataFrame) -> Optional[Trade]:
        """Procesa nueva vela cerrada y genera señal."""
        # Calcular indicadores
        df_1h = self.strategy.compute_indicators(df_1h)
        df_4h = self.strategy.compute_indicators(df_4h)
        
        # Señal actual
        signals_df = self.strategy.generate_signals(df_1h, df_4h)
        latest = signals_df.iloc[-1]
        
        # Verificar salida
        if self.position:
            exit_price, reason = self._check_exit(self.position, latest)
            if exit_price:
                trade = self._close_position(self.position, exit_price, reason, latest)
                self.trades.append(trade)
                self.equity += trade.pnl_usd
                self.position = None
                self.save_state()
                return trade
        
        # Verificar entrada
        if not self.position and latest["signal"] != 0:
            self.position = self._open_position(latest)
            self.save_state()
        
        return None
    
    def _open_position(self, row: pd.Series) -> Dict:
        side = "BUY" if row["signal"] == 1 else "SELL"
        entry_price = float(row["close"])
        stop_loss = entry_price * (1 - self.config.stop_loss_pct) if side == "BUY" else entry_price * (1 + self.config.stop_loss_pct)
        take_profit = entry_price * (1 + self.config.take_profit_pct) if side == "BUY" else entry_price * (1 - self.config.take_profit_pct)
        
        position_size_usd = self.equity * (self.config.max_position_pct / 100)
        quantity = position_size_usd / entry_price
        
        pos = {
            "side": side,
            "entry_price": entry_price,
            "quantity": quantity,
            "size_pct": self.config.max_position_pct / 100,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "entry_time": int(row["timestamp"].timestamp() * 1000),
            "rsi_1h": float(row["rsi"]),
            "rsi_4h": float(row["rsi_4h"]),
            "adx": float(row.get("adx", 25.0)),
        }
        
        print(f"[PAPER] OPEN {side} {self.config.symbol} @ {entry_price:.4f} | SL: {stop_loss:.4f} TP: {take_profit:.4f}")
        return pos
    
    def _check_exit(self, position: Dict, row: pd.Series) -> Tuple[Optional[float], str]:
        price = float(row["close"])
        
        if position["side"] == "BUY":
            if price <= position["stop_loss"]:
                return position["stop_loss"], "STOP_LOSS"
            if price >= position["take_profit"]:
                return position["take_profit"], "TAKE_PROFIT"
            if row["signal"] == -1:
                return price, "SIGNAL_REVERSAL"
        else:
            if price >= position["stop_loss"]:
                return position["stop_loss"], "STOP_LOSS"
            if price <= position["take_profit"]:
                return position["take_profit"], "TAKE_PROFIT"
            if row["signal"] == 1:
                return price, "SIGNAL_REVERSAL"
        
        return None, ""
    
    def _close_position(self, position: Dict, exit_price: float, reason: str, row: pd.Series) -> Trade:
        entry_price = position["entry_price"]
        quantity = position["quantity"]
        side = position["side"]
        
        if side == "BUY":
            pnl_pct = (exit_price - entry_price) / entry_price * 100
        else:
            pnl_pct = (entry_price - exit_price) / entry_price * 100
        
        fee = (entry_price + exit_price) * quantity * self.config.fee_pct
        pnl_usd = pnl_pct / 100 * entry_price * quantity - fee
        
        self.equity += pnl_usd
        
        trade = Trade(
            entry_time=position["entry_time"],
            exit_time=int(row["timestamp"].timestamp() * 1000),
            symbol=self.config.symbol,
            side=side,
            entry_price=entry_price,
            exit_price=exit_price,
            quantity=quantity,
            pnl_pct=pnl_pct,
            pnl_usd=pnl_usd,
            stop_loss=position["stop_loss"],
            take_profit=position["take_profit"],
            exit_reason=reason,
            rsi_1h=position["rsi_1h"],
            rsi_4h=position["rsi_4h"],
            adx=position["adx"],
        )
        
        print(f"[PAPER] CLOSE {side} {self.config.symbol} @ {exit_price:.4f} | {reason} | PnL: {pnl_pct:.2f}% (${pnl_usd:.2f})")
        return trade
    
    def get_metrics(self) -> Dict:
        """Retorna métricas actuales."""
        if not self.trades:
            return {"equity": self.equity, "total_return_pct": 0.0}
        
        winning = [t for t in self.trades if t.pnl_usd > 0]
        total_pnl = sum(t.pnl_usd for t in self.trades)
        
        return {
            "equity": self.equity,
            "total_return_pct": total_pnl / self.config.initial_capital * 100,
            "total_trades": len(self.trades),
            "win_rate": len([t for t in self.trades if t.pnl_usd > 0]) / len(self.trades) * 100,
            "profit_factor": sum(t.pnl_usd for t in self.trades if t.pnl_usd > 0) / abs(sum(t.pnl_usd for t in self.trades if t.pnl_usd <= 0)) if any(t.pnl_usd <= 0 for t in self.trades) else float('inf'),
            "max_drawdown_pct": 0.0,  # Calcular si necesario
        }


# =============================================================================
# WALK-FORWARD ANALYSIS
# =============================================================================

class WalkForwardAnalyzer:
    """Análisis walk-forward para validar robustez de la estrategia."""
    
    def __init__(self, config: BacktestConfig, n_windows: int = 12):
        self.config = config
        self.n_windows = n_windows
        self.results: List[BacktestResult] = []
    
    def run(self, df_full: pd.DataFrame) -> Dict:
        """Ejecuta análisis walk-forward."""
        print(f"[WALK-FORWARD] {self.n_windows} ventanas sobre {len(df_full)} velas...")
        
        window_size = len(df_full) // (self.n_windows + 1)
        step_size = window_size // 2  # 50% overlap
        
        all_metrics = []
        
        for i in range(self.n_windows):
            train_start = i * step_size
            train_end = train_start + window_size
            test_start = train_end
            test_end = min(test_start + window_size // 2, len(df_full))
            
            if test_end - test_start < 50:
                break
            
            train_df = df_full.iloc[train_start:train_end].copy()
            test_df = df_full.iloc[test_start:test_end].copy()
            
            # Split 4h data (simplificado - en producción separar por timeframe)
            # Aquí asumimos que df_full tiene columna de intervalo o se separa antes
            mid = len(train_df) // 2
            train_1h = train_df.iloc[:mid]
            train_4h = train_df.iloc[mid:]
            
            # Backtest en ventana de test
            engine = BacktestEngine(self.config)
            result = engine.run_backtest(test_df, test_df)  # Simplificado
            
            metrics = {
                "window": i,
                "train_start": train_df["timestamp"].iloc[0],
                "train_end": train_df["timestamp"].iloc[-1],
                "test_start": test_df["timestamp"].iloc[0],
                "test_end": test_df["timestamp"].iloc[-1],
                "trades": result.total_trades,
                "win_rate": result.win_rate,
                "profit_factor": result.profit_factor,
                "return_pct": result.total_return_pct,
                "max_dd": result.max_drawdown_pct,
            }
            all_metrics.append(metrics)
            self.results.append(result)
            
            print(f"  Window {i+1}: Trades={result.total_trades}, WR={result.win_rate:.1f}%, PF={result.profit_factor:.2f}, Return={result.total_return_pct:.2f}%")
        
        return self._analyze_stability(all_metrics)
    
    def _analyze_stability(self, metrics: List[Dict]) -> Dict:
        """Analiza estabilidad de la estrategia across windows."""
        returns = np.array([m["return_pct"] for m in metrics], dtype=np.float32)
        win_rates = np.array([m["win_rate"] for m in metrics], dtype=np.float32)
        pfs = np.array([m["profit_factor"] for m in metrics if m["profit_factor"] != float('inf')], dtype=np.float32)
        
        return {
            "windows_tested": len(metrics),
            "avg_return_pct": float(np.mean(returns)),
            "std_return_pct": float(np.std(returns)),
            "avg_win_rate": float(np.mean(win_rates)),
            "avg_profit_factor": float(np.mean(pfs)) if len(pfs) > 0 else float('inf'),
            "return_sharpe": float(np.mean(returns) / (np.std(returns) + 1e-10)),
            "consistency_score": float(np.sum(returns > 0) / len(returns) * 100),  # % ventanas positivas
            "all_metrics": metrics,
        }


# =============================================================================
# MAIN - CLI
# =============================================================================

def parse_args():
    parser = argparse.ArgumentParser(description="Backtesting Engine + Paper Trading RSI/EMA")
    parser.add_argument("--mode", choices=["backtest", "paper", "walkforward"], required=True)
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--interval", default="1h", choices=["15m", "1h", "4h"])
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--testnet", action="store_true", default=True)
    parser.add_argument("--api-key", default="")
    parser.add_argument("--api-secret", default="")
    parser.add_argument("--windows", type=int, default=12)
    return parser.parse_args()


def load_config(args) -> BacktestConfig:
    """Carga configuración desde args + .env opcional."""
    import os
    from dotenv import load_dotenv
    load_dotenv()
    
    return BacktestConfig(
        symbol=args.symbol,
        interval=args.interval,
        days=args.days,
        testnet=args.testnet,
        api_key=args.api_key or os.getenv("BINANCE_API_KEY", ""),
        api_secret=args.api_secret or os.getenv("BINANCE_API_SECRET", ""),
    )


def main():
    args = parse_args()
    config = load_config(args)
    
    # Crear directorio de datos
    Path(config.data_dir).mkdir(parents=True, exist_ok=True)
    
    if args.mode == "backtest":
        run_backtest_mode(config)
    elif args.mode == "paper":
        run_paper_mode(config)
    elif args.mode == "walkforward":
        run_walkforward_mode(config, args.windows)


def run_backtest_mode(config: BacktestConfig):
    """Ejecuta backtesting histórico."""
    print(f"\n{'='*60}")
    print(f"BACKTEST: {config.symbol} {config.interval} - {config.days} días")
    print(f"{'='*60}\n")
    
    # Fechas
    end_date = datetime.now(timezone.UTC)
    start_date = end_date - timedelta(days=config.days)
    
    # Data manager
    dm = DataManager(config)
    
    # Descargar datos
    dm.download_and_save(start_date.strftime("%Y-%m-%d"), end_date.strftime("%Y-%m-%d"))
    
    # Cargar
    df_1h = dm.load_data(start_date.strftime("%Y-%m-%d"), end_date.strftime("%Y-%m-%d"))
    df_4h = df_1h.resample("4h", on="timestamp").agg({
        "open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"
    }).dropna().reset_index()
    
    print(f"[DATA] 1h: {len(df_1h)} velas | 4h: {len(df_4h)} velas")
    
    # Backtest
    engine = BacktestEngine(config)
    result = engine.run_backtest(df_1h, df_4h)
    
    # Llenar fechas
    result.start_date = start_date.strftime("%Y-%m-%d")
    result.end_date = end_date.strftime("%Y-%m-%d")
    result.total_bars = len(df_1h)
    
    # Mostrar resultados
    print(f"\n{'='*60}")
    print(f"RESULTADOS BACKTEST")
    print(f"{'='*60}")
    print(f"Símbolo: {result.symbol} | Intervalo: {result.interval}")
    print(f"Período: {result.start_date} a {result.end_date}")
    print(f"Velas analizadas: {result.total_bars}")
    print(f"Trades totales: {result.total_trades}")
    print(f"  Ganadores: {result.winning_trades} | Perdedores: {result.losing_trades}")
    print(f"Win Rate: {result.win_rate:.2f}%")
    print(f"Profit Factor: {result.profit_factor:.2f}")
    print(f"Retorno Total: {result.total_return_pct:.2f}% (${result.total_return_usd:.2f})")
    print(f"Max Drawdown: {result.max_drawdown_pct:.2f}% (${result.max_drawdown_usd:.2f})")
    print(f"Sharpe Ratio: {result.sharpe_ratio:.2f}")
    print(f"Duración media trade: {result.avg_trade_duration_h:.1f}h")
    
    # Guardar resultado
    output_file = Path(config.data_dir) / f"backtest_{config.symbol}_{config.interval}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    with open(output_file, "w") as f:
        json.dump(result.to_dict(), f, indent=2, default=str)
    print(f"\n[SAVED] Resultado guardado en: {output_file}")


def run_paper_mode(config: BacktestConfig):
    """Ejecuta paper trading en tiempo real."""
    print(f"\n{'='*60}")
    print(f"PAPER TRADING: {config.symbol} {config.interval}")
    print(f"{'='*60}\n")
    
    # Cargar estado previo
    engine = PaperTradingEngine(config)
    engine.load_state()
    
    dm = DataManager(config)
    
    print("[PAPER] Iniciando monitoreo en tiempo real...")
    print(f"Capital inicial: ${config.initial_capital:.2f}")
    print(f"Equity actual: ${engine.equity:.2f}")
    
    try:
        while True:
            # Obtener última vela cerrada
            end_date = datetime.now(timezone.UTC)
            start_date = end_date - timedelta(days=2)  # Suficiente para indicadores
            
            df_1h = dm.load_data(start_date.strftime("%Y-%m-%d"), end_date.strftime("%Y-%m-%d"))
            df_4h = df_1h.resample("4h", on="timestamp").agg({
                "open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"
            }).dropna().reset_index()
            
            if len(df_1h) < 50 or len(df_4h) < 20:
                print("[PAPER] Esperando más datos...")
            else:
                trade = engine.process_new_candle(df_1h, df_4h)
                if trade:
                    print(f"[PAPER] Trade ejecutado: {trade.side} {trade.symbol} PnL: {trade.pnl_pct:.2f}%")
                
                metrics = engine.get_metrics()
                print(f"[PAPER] Equity: ${metrics['equity']:.2f} | Return: {metrics['total_return_pct']:.2f}% | Trades: {metrics['total_trades']}")
            
            # Sleep hasta próxima vela
            import time
            next_candle = (df_1h["timestamp"].iloc[-1] + pd.Timedelta(hours=1)).timestamp()
            sleep_time = max(1, next_candle - time.time())
            time.sleep(min(sleep_time, 60))  # Max 60s check
            
    except KeyboardInterrupt:
        print("\n[PAPER] Detenido por usuario")
        engine.save_state()


def run_walkforward_mode(config: BacktestConfig, n_windows: int):
    """Ejecuta análisis walk-forward."""
    print(f"\n{'='*60}")
    print(f"WALK-FORWARD ANALYSIS: {config.symbol} {config.interval} - {n_windows} ventanas")
    print(f"{'='*60}\n")
    
    end_date = datetime.now(timezone.UTC)
    start_date = end_date - timedelta(days=config.days)
    
    dm = DataManager(config)
    df_1h = dm.load_data(start_date.strftime("%Y-%m-%d"), end_date.strftime("%Y-%m-%d"))
    
    if len(df_1h) < 200:
        print("[ERROR] Datos insuficientes para walk-forward")
        return
    
    analyzer = WalkForwardAnalyzer(config, n_windows)
    stability = analyzer.run(df_1h)
    
    print(f"\n{'='*60}")
    print(f"ESTABILIDAD WALK-FORWARD")
    print(f"{'='*60}")
    print(f"Ventanas testadas: {stability['windows_tested']}")
    print(f"Retorno promedio: {stability['avg_return_pct']:.2f}% ± {stability['std_return_pct']:.2f}%")
    print(f"Win Rate promedio: {stability['avg_win_rate']:.1f}%")
    print(f"Profit Factor promedio: {stability['avg_profit_factor']:.2f}")
    print(f"Return Sharpe: {stability['return_sharpe']:.2f}")
    print(f"Consistencia (% ventanas +): {stability['consistency_score']:.1f}%")
    
    # Guardar
    output_file = Path(config.data_dir) / f"walkforward_{config.symbol}_{config.interval}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    with open(output_file, "w") as f:
        json.dump(stability, f, indent=2, default=str)
    print(f"\n[SAVED] Análisis guardado en: {output_file}")


if __name__ == "__main__":
    main()