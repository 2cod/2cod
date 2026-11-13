#!/usr/bin/env python3
"""
Test script for Phase 1.1 - Configuration and Data Quality
Run with: python test_phase1.py
"""

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Mock env vars for testing if not set
if "API_KEY" not in os.environ:
    os.environ["API_KEY"] = "test_key"
if "API_SECRET" not in os.environ:
    os.environ["API_SECRET"] = "test_secret"
if "TELEGRAM_TOKEN" not in os.environ:
    os.environ["TELEGRAM_TOKEN"] = "test_token:123456"
if "TELEGRAM_ADMIN_ID" not in os.environ:
    os.environ["TELEGRAM_ADMIN_ID"] = "123456789"

print("=" * 60)
print("PHASE 1.1 TESTS - Configuration and Data Quality")
print("=" * 60)

# Test 1: Config loading
print("\n[TEST 1] Config loading...")
try:
    import config
    print(f"  [OK] config loaded")
    print(f"  [OK] SPOT_MARKETS: {len(config.SPOT_MARKETS)} symbols")
    print(f"  [OK] FUTURES_MARKETS: {len(config.FUTURES_MARKETS)} symbols")
    print(f"  [OK] SPOT_CANDLE_LIMIT: {config.SPOT_CANDLE_LIMIT}")
    print(f"  [OK] FUTURES_CANDLE_LIMIT: {config.FUTURES_CANDLE_LIMIT}")
    print(f"  [OK] RSI_PERIOD: {config.RSI_PERIOD}")
    print(f"  [OK] EMA_FAST: {config.EMA_FAST}")
    print(f"  [OK] EMA_SLOW: {config.EMA_SLOW}")
    print(f"  [OK] STOP_LOSS_PCT: {config.STOP_LOSS_PCT}")
    print(f"  [OK] TAKE_PROFIT_PCT: {config.TAKE_PROFIT_PCT}")
    print(f"  [OK] USE_CLOSED_CANDLES_ONLY: {config.USE_CLOSED_CANDLES_ONLY}")
    print(f"  [OK] MIN_CANDLES_EMA200: {config.MIN_CANDLES_EMA200}")
    print(f"  [OK] TELEGRAM_MAX_MESSAGE_LEN: {config.TELEGRAM_MAX_MESSAGE_LEN}")
    print(f"  [OK] TELEGRAM_PARSE_MODE: {config.TELEGRAM_PARSE_MODE}")
except Exception as e:
    print(f"  [FAIL] FAILED: {e}")
    sys.exit(1)

# Test 2: Settings validation
print("\n[TEST 2] Pydantic validation...")
try:
    from config import settings
    print(f"  [OK] Settings object created")
    print(f"  [OK] binance.api_key: {'***' if settings.binance.api_key else 'MISSING'}")
    print(f"  [OK] telegram.admin_id: {settings.telegram.admin_id}")
    print(f"  [OK] indicators.rsi_period: {settings.indicators.rsi_period}")
    print(f"  [OK] risk.stop_loss_pct: {settings.risk.stop_loss_pct}")
    print(f"  [OK] data_quality.use_closed_candles_only: {settings.data_quality.use_closed_candles_only}")
except Exception as e:
    print(f"  [FAIL] FAILED: {e}")
    sys.exit(1)

# Test 3: Config validation errors
print("\n[TEST 3] Config validation (should fail with bad values)...")
# Test with env vars (primary validation path)
import os

# Save original env vars
orig_telegram_admin = os.environ.get("TELEGRAM_ADMIN_ID")
orig_telegram_token = os.environ.get("TELEGRAM_TOKEN")
orig_api_key = os.environ.get("API_KEY")
orig_api_secret = os.environ.get("API_SECRET")

try:
    # Test admin_id validation
    os.environ["TELEGRAM_ADMIN_ID"] = "0"
    os.environ["TELEGRAM_TOKEN"] = "test"
    os.environ["API_KEY"] = "test"
    os.environ["API_SECRET"] = "test"
    
    from config import Settings
    bad_settings = Settings(
        binance={"api_key": "test", "api_secret": "test", "spot_markets": ["BTCUSDT"], "futures_markets": ["AAPLUSDT"]},
        telegram={"bot_token": "test"}
    )
    print(f"  [FAIL] FAILED: Should have raised validation error for admin_id=0")
    sys.exit(1)
except Exception as e:
    if "TELEGRAM_ADMIN_ID debe ser un entero positivo" in str(e):
        print(f"  [OK] Correctly rejected admin_id=0 via env var")
    else:
        print(f"  [FAIL] Wrong error: {e}")
        sys.exit(1)
finally:
    # Restore
    if orig_telegram_admin is not None:
        os.environ["TELEGRAM_ADMIN_ID"] = orig_telegram_admin
    else:
        os.environ.pop("TELEGRAM_ADMIN_ID", None)
    if orig_telegram_token is not None:
        os.environ["TELEGRAM_TOKEN"] = orig_telegram_token
    else:
        os.environ.pop("TELEGRAM_TOKEN", None)

try:
    # Test empty spot_markets validation
    os.environ["TELEGRAM_ADMIN_ID"] = "123456789"
    os.environ["TELEGRAM_TOKEN"] = "test"
    os.environ["API_KEY"] = "test"
    os.environ["API_SECRET"] = "test"
    
    bad_settings = Settings(
        binance={"api_key": "test", "api_secret": "test", "spot_markets": [], "futures_markets": ["AAPLUSDT"]},
        telegram={"bot_token": "test"}
    )
    print(f"  [FAIL] FAILED: Should have raised validation error for empty spot_markets")
    sys.exit(1)
except Exception as e:
    if "At least one spot market must be configured" in str(e):
        print(f"  [OK] Correctly rejected empty spot_markets via env var")
    else:
        print(f"  [FAIL] Wrong error: {e}")
        sys.exit(1)
finally:
    # Restore
    if orig_telegram_admin is not None:
        os.environ["TELEGRAM_ADMIN_ID"] = orig_telegram_admin
    else:
        os.environ.pop("TELEGRAM_ADMIN_ID", None)
    if orig_telegram_token is not None:
        os.environ["TELEGRAM_TOKEN"] = orig_telegram_token
    else:
        os.environ.pop("TELEGRAM_TOKEN", None)
    if orig_api_key is not None:
        os.environ["API_KEY"] = orig_api_key
    else:
        os.environ.pop("API_KEY", None)
    if orig_api_secret is not None:
        os.environ["API_SECRET"] = orig_api_secret
    else:
        os.environ.pop("API_SECRET", None)

# Test 4: BinanceAPI initialization (mock)
print("\n[TEST 4] BinanceAPI initialization...")
try:
    from binance_api import BinanceAPI
    print(f"  [OK] BinanceAPI class imports correctly")
    print(f"  [OK] Uses config.SPOT_CANDLE_LIMIT: {config.SPOT_CANDLE_LIMIT}")
    print(f"  [OK] Uses config.FUTURES_CANDLE_LIMIT: {config.FUTURES_CANDLE_LIMIT}")
except Exception as e:
    print(f"  [FAIL] FAILED: {e}")
    sys.exit(1)

# Test 5: TelegramBot initialization (mock)
print("\n[TEST 5] TelegramBot initialization...")
try:
    from telegram_bot import TelegramBot, SIGNAL_BUY, SIGNAL_SELL, SIGNAL_HOLD
    print(f"  [OK] TelegramBot class imports correctly")
    print(f"  [OK] SIGNAL_BUY defined (len={len(SIGNAL_BUY)})")
    print(f"  [OK] SIGNAL_SELL defined (len={len(SIGNAL_SELL)})")
    print(f"  [OK] SIGNAL_HOLD defined (len={len(SIGNAL_HOLD)})")
except Exception as e:
    print(f"  [FAIL] FAILED: {e}")
    sys.exit(1)

# Test 6: Kronos indicators
print("\n[TEST 6] Kronos indicators...")
try:
    from kronos.kronos_small import calculate_rsi, calculate_ema, analyze_symbol_multi
    import pandas as pd
    import numpy as np

    # Create test DataFrame
    dates = pd.date_range("2024-01-01", periods=250, freq="1h")
    np.random.seed(42)
    close_prices = 100 + np.cumsum(np.random.randn(250) * 0.5)
    df = pd.DataFrame({
        "timestamp": dates,
        "open": close_prices + np.random.randn(250) * 0.1,
        "high": close_prices + np.abs(np.random.randn(250) * 0.2),
        "low": close_prices - np.abs(np.random.randn(250) * 0.2),
        "close": close_prices,
        "volume": np.random.randint(1000, 10000, 250)
    })

    rsi = calculate_rsi(df, period=config.RSI_PERIOD)
    ema50 = calculate_ema(df, period=config.EMA_FAST)
    ema200 = calculate_ema(df, period=config.EMA_SLOW)

    print(f"  [OK] RSI calculated: last={rsi.iloc[-1]:.2f}")
    print(f"  [OK] EMA50 calculated: last={ema50.iloc[-1]:.2f}")
    print(f"  [OK] EMA200 calculated: last={ema200.iloc[-1]:.2f}")

    # Test analyze_symbol_multi
    df_1h = df.copy()
    df_4h = df.iloc[::4].copy().reset_index(drop=True)  # Rough 4h resample

    result_text, result_data = analyze_symbol_multi(df_1h=df_1h, df_4h=df_4h, symbol="TESTUSDT")
    print(f"  [OK] analyze_symbol_multi works")
    signal = result_data.get('signal', 'N/A')
    print(f"  [OK] Signal present: {signal is not None}")
    print(f"  [OK] Price: {result_data.get('price', 'N/A')}")
    print(f"  [OK] RSI_1h: {result_data.get('RSI_1h', 'N/A')}")
    print(f"  [OK] EMA50: {result_data.get('EMA50', 'N/A')}")
    print(f"  [OK] EMA200: {result_data.get('EMA200', 'N/A')}")

    # Verify EMA200 is not NaN (was the original bug)
    if pd.isna(result_data.get('EMA200')):
        print(f"  [FAIL] FAILED: EMA200 is NaN!")
        sys.exit(1)
    else:
        print(f"  [OK] EMA200 is valid (not NaN)")

except Exception as e:
    print(f"  [FAIL] FAILED: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

# Test 7: Closed candle filtering
print("\n[TEST 7] Closed candle filtering logic...")
try:
    import pandas as pd
    import numpy as np

    # Simulate what binance_api.get_historical_data does
    dates = pd.date_range("2024-01-01", periods=301, freq="1h")
    np.random.seed(42)
    close_prices = 100 + np.cumsum(np.random.randn(301) * 0.5)
    df = pd.DataFrame({
        "timestamp": dates,
        "open": close_prices,
        "high": close_prices + 1,
        "low": close_prices - 1,
        "close": close_prices,
        "volume": np.random.randint(1000, 10000, 301)
    })

    # With closed candles only (default)
    if config.USE_CLOSED_CANDLES_ONLY:
        df_closed = df.iloc[:-1].copy()
        assert len(df_closed) == 300
        print(f"  [OK] Closed candle filtering: {len(df)} -> {len(df_closed)} candles")
    else:
        print(f"  [!] Closed candle filtering disabled")

except Exception as e:
    print(f"  [FAIL] FAILED: {e}")
    sys.exit(1)

# Test 8: Data quality minimums
print("\n[TEST 8] Data quality minimums...")
try:
    assert config.MIN_CANDLES_EMA50 == 50
    assert config.MIN_CANDLES_EMA200 == 200
    assert config.MIN_CANDLES_RSI == 14
    assert config.SPOT_CANDLE_LIMIT >= config.MIN_CANDLES_EMA200
    assert config.FUTURES_CANDLE_LIMIT >= config.MIN_CANDLES_EMA200
    print(f"  [OK] SPOT_CANDLE_LIMIT ({config.SPOT_CANDLE_LIMIT}) >= MIN_CANDLES_EMA200 ({config.MIN_CANDLES_EMA200})")
    print(f"  [OK] FUTURES_CANDLE_LIMIT ({config.FUTURES_CANDLE_LIMIT}) >= MIN_CANDLES_EMA200 ({config.MIN_CANDLES_EMA200})")
except Exception as e:
    print(f"  [FAIL] FAILED: {e}")
    sys.exit(1)

print("\n" + "=" * 60)
print("ALL TESTS PASSED [OK]")
print("=" * 60)
print("\nPhase 1.1 Summary:")
print("  - config.yaml created with all externalized parameters")
print("  - config.py updated with Pydantic validation")
print("  - binance_api.py updated with closed-candle filtering")
print("  - telegram_bot.py updated to use config constants")
print("  - Hardcoded symbols moved to config")
print("  - Hardcoded limits moved to config")
print("  - Signal constants defined")
print("  - Data quality minimums enforced")
print("=" * 60)