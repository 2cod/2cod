#!/usr/bin/env python3
"""
Test helpers for setting up isolated test environment.
This module MUST be imported FIRST in every test file before any project imports.
"""

import os
import sys
import socket
import tempfile
import shutil
import hashlib
from pathlib import Path
from unittest.mock import patch, MagicMock

# Store the real file paths to monitor
_REAL_STATE_FILE = Path("bot_state.json")
_REAL_AUDIT_LOG = Path("audit.log")

# Store file hashes and mtimes before tests
_real_state_hash = None
_real_state_mtime = None
_real_audit_hash = None
_real_audit_mtime = None

# Temp directory for tests
_test_temp_dir = None

# Store original functions
_original_connect = socket.socket.connect
_original_create_connection = socket.create_connection
_original_load_dotenv = None

# Patch dotenv.load_dotenv to no-op
try:
    from dotenv import load_dotenv as _original_load_dotenv_func
    _original_load_dotenv = _original_load_dotenv_func
except ImportError:
    _original_load_dotenv = None


def _blocked_connect(self, address):
    """Block external network connections, allow localhost for asyncio."""
    if isinstance(address, tuple) and len(address) >= 1:
        host = address[0]
        if host in ('127.0.0.1', 'localhost', '::1', '0.0.0.0'):
            return _original_connect(self, address)
    raise RuntimeError("Network blocked in tests")


def _blocked_create_connection(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None, all_errors=False):
    """Block external network connections, allow localhost for asyncio."""
    if isinstance(address, tuple) and len(address) >= 1:
        host = address[0]
        if host in ('127.0.0.1', 'localhost', '::1', '0.0.0.0'):
            return _original_create_connection(address, timeout, source_address, all_errors)
    raise RuntimeError("Network blocked in tests")


def _noop_load_dotenv(*args, **kwargs):
    """No-op replacement for dotenv.load_dotenv."""
    return False


def _hash_file(path: Path) -> str:
    """Compute SHA256 hash of a file."""
    if not path.exists():
        return ""
    hasher = hashlib.sha256()
    with open(path, 'rb') as f:
        hasher.update(f.read())
    return hasher.hexdigest()


def _record_real_file_state():
    """Record the state of real project files before tests."""
    global _real_state_hash, _real_state_mtime, _real_audit_hash, _real_audit_mtime
    _real_state_hash = _hash_file(_REAL_STATE_FILE)
    _real_audit_hash = _hash_file(_REAL_AUDIT_LOG)
    _real_state_mtime = _REAL_STATE_FILE.stat().st_mtime if _REAL_STATE_FILE.exists() else None
    _real_audit_mtime = _REAL_AUDIT_LOG.stat().st_mtime if _REAL_AUDIT_LOG.exists() else None


def _check_real_files_unchanged():
    """Check that real project files were not modified during tests."""
    if _real_state_hash is None:
        return True  # Not recorded yet
    
    current_state_hash = _hash_file(_REAL_STATE_FILE)
    current_audit_hash = _hash_file(_REAL_AUDIT_LOG)
    current_state_mtime = _REAL_STATE_FILE.stat().st_mtime if _REAL_STATE_FILE.exists() else None
    current_audit_mtime = _REAL_AUDIT_LOG.stat().st_mtime if _REAL_AUDIT_LOG.exists() else None
    
    changed = []
    if _real_state_hash != current_state_hash:
        changed.append(f"STATE_FILE: hash changed from {_real_state_hash[:16]}... to {current_state_hash[:16]}...")
    if _real_audit_hash != current_audit_hash:
        changed.append(f"AUDIT_LOG: hash changed from {_real_audit_hash[:16]}... to {current_audit_hash[:16]}...")
    if _real_state_mtime != current_state_mtime:
        changed.append(f"STATE_FILE: mtime changed from {_real_state_mtime} to {current_state_mtime}")
    if _real_audit_mtime != current_audit_mtime:
        changed.append(f"AUDIT_LOG: mtime changed from {_real_audit_mtime} to {current_audit_mtime}")
    
    if changed:
        error_msg = "REAL PROJECT FILES MODIFIED DURING TESTS:\n" + "\n".join(f"  - {c}" for c in changed)
        raise RuntimeError(error_msg)
    
    return True


# Flag to track if setup has been called
_setup_called = False


def setup_test_env():
    """
    Set up isolated test environment. Call this BEFORE importing any project modules.
    
    Does:
    1. Creates a temporary directory for test files
    2. Sets STATE_FILE and AUDIT_LOG_PATH env vars to point to temp directory
    3. Sets fake environment variables for all config requirements (as JSON arrays for lists)
    4. Patches dotenv.load_dotenv to no-op (prevents reading real .env)
    5. Blocks socket.socket.connect and socket.create_connection (RuntimeError on external connections)
    6. Adds project root to sys.path
    7. Records state of real project files to detect modifications
    """
    global _setup_called, _test_temp_dir
    if _setup_called:
        return
    _setup_called = True
    
    # 0. Create temp directory and record real file state
    _test_temp_dir = Path(tempfile.mkdtemp(prefix="binance_bot_test_"))
    _record_real_file_state()
    
    # 1. Set paths to temp directory
    os.environ["STATE_FILE"] = str(_test_temp_dir / "bot_state.json")
    os.environ["AUDIT_LOG_PATH"] = str(_test_temp_dir / "audit.log")
    
    # 2. Set fake environment variables
    # Use JSON arrays for list fields to avoid pydantic merging issues
    FAKE_ENV_VARS = {
        "API_KEY": "test_key_12345",
        "API_SECRET": "test_secret_67890",
        "TELEGRAM_TOKEN": "test_token:123456789",
        "TELEGRAM_ADMIN_ID": "123456789",
        "BINANCE_TESTNET": "true",
        "BINANCE_SPOT_MARKETS": '["BTCUSDT", "ETHUSDT"]',
        "BINANCE_FUTURES_MARKETS": '["BTCUSDT", "ETHUSDT"]',
        "BINANCE_DEFAULT_CANDLE_LIMIT": "300",
        "BINANCE_SPOT_CANDLE_LIMIT": "300",
        "BINANCE_FUTURES_CANDLE_LIMIT": "300",
        "INDICATORS_RSI_PERIOD": "14",
        "INDICATORS_EMA_FAST": "50",
        "INDICATORS_EMA_SLOW": "200",
        "RISK_STOP_LOSS_PCT": "0.02",
        "RISK_TAKE_PROFIT_PCT": "0.04",
        "RISK_MAX_ORDER_USDT": "500.0",
        "RISK_MAX_OPEN_POSITIONS": "3",
        "RISK_MAX_ORDERS_PER_DAY": "10",
        "RISK_MAX_DAILY_LOSS_PCT": "5.0",
        "RISK_COOLDOWN_HOURS_AFTER_STOP": "4.0",
        "RISK_MIN_POSITION_VALUE_USDT": "10.0",
        "DATA_QUALITY_USE_CLOSED_CANDLES_ONLY": "true",
        "DATA_QUALITY_MIN_CANDLES_FOR_EMA50": "50",
        "DATA_QUALITY_MIN_CANDLES_FOR_EMA200": "200",
        "DATA_QUALITY_MIN_CANDLES_FOR_RSI": "14",
        "SECURITY_PRICE_SLIPPAGE_PCT": "1.0",
        "SECURITY_CONFIRMATION_PHRASE_REAL": "ENTIENDO QUE ESTO USA DINERO REAL Y ACEPTO EL RIESGO",
        "SECURITY_ADMIN_ID_REQUIRED": "true",
        "DAILY_LOSS_TIMEZONE": "America/Tijuana",
        "LOGGING_LEVEL": "INFO",
        "LOGGING_FORMAT": "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        "TELEGRAM_MAX_MESSAGE_LEN": "4000",
        "TELEGRAM_PARSE_MODE": "HTML",
    }
    
    for key, value in FAKE_ENV_VARS.items():
        os.environ[key] = value
    
    # 3. Patch dotenv.load_dotenv to no-op
    if _original_load_dotenv:
        import dotenv
        dotenv.load_dotenv = _noop_load_dotenv
    
    # 4. Block network connections
    socket.socket.connect = _blocked_connect
    socket.create_connection = _blocked_create_connection
    
    # 5. Add project root to path
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if project_root not in sys.path:
        sys.path.insert(0, project_root)


def patch_config_settings():
    """
    Patch config.settings after config module has been imported.
    Call this AFTER importing config in your test file.
    """
    import config
    from config import Settings, BinanceConfig, TelegramConfig, IndicatorsConfig, RiskConfig, DataQualityConfig, SecurityConfig, DailyLossConfig, StateConfig, LoggingConfig
    
    # Use the temp directory for state file
    state_file_path = os.environ.get("STATE_FILE", "test_bot_state.json")
    
    # Create mock settings
    mock_settings = Settings(
        binance=BinanceConfig(
            api_key="test_key_12345",
            api_secret="test_secret_67890",
            default_candle_limit=300,
            spot_candle_limit=300,
            futures_candle_limit=300,
            spot_markets=["BTCUSDT", "ETHUSDT"],
            futures_markets=["BTCUSDT", "ETHUSDT"],
            testnet=True,
        ),
        telegram=TelegramConfig(
            bot_token="test_token:123456789",
            admin_id=123456789,
            max_message_len=4000,
            parse_mode="HTML",
        ),
        indicators=IndicatorsConfig(
            rsi_period=14,
            ema_fast=50,
            ema_slow=200,
            rsi_buy_threshold_1h=40.0,
            rsi_buy_threshold_4h=60.0,
            rsi_sell_threshold_1h=65.0,
            rsi_sell_threshold_4h=60.0,
        ),
        risk=RiskConfig(
            stop_loss_pct=0.02,
            take_profit_pct=0.04,
            max_order_usdt=500.0,
            max_open_positions=3,
            max_orders_per_day=10,
            max_daily_loss_pct=5.0,
            cooldown_hours_after_stop=4.0,
            min_position_value_usdt=10.0,
        ),
        data_quality=DataQualityConfig(
            use_closed_candles_only=True,
            min_candles_for_ema50=50,
            min_candles_for_ema200=200,
            min_candles_for_rsi=14,
        ),
        security=SecurityConfig(
            price_slippage_pct=1.0,
            confirmation_phrase_real="ENTIENDO QUE ESTO USA DINERO REAL Y ACEPTO EL RIESGO",
            admin_id_required=True,
        ),
        daily_loss=DailyLossConfig(
            timezone="America/Tijuana",
        ),
        state=StateConfig(
            file=state_file_path,
        ),
        logging=LoggingConfig(
            level="INFO",
            format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        ),
    )
    
    # Replace the settings object
    config.settings = mock_settings
    config.load_settings = lambda: mock_settings
    
    # Update all the backward compatibility exports
    s = config.settings
    config.API_KEY = s.binance.api_key
    config.API_SECRET = s.binance.api_secret
    config.TELEGRAM_TOKEN = s.telegram.bot_token
    config.TELEGRAM_ADMIN_ID = s.telegram.admin_id
    config.DEFAULT_CANDLE_LIMIT = s.binance.default_candle_limit
    config.SPOT_CANDLE_LIMIT = s.binance.spot_candle_limit
    config.FUTURES_CANDLE_LIMIT = s.binance.futures_candle_limit
    config.SPOT_MARKETS = s.binance.spot_markets
    config.FUTURES_MARKETS = s.binance.futures_markets
    config.BINANCE_TESTNET = s.binance.testnet
    config.RSI_PERIOD = s.indicators.rsi_period
    config.EMA_FAST = s.indicators.ema_fast
    config.EMA_SLOW = s.indicators.ema_slow
    config.RSI_BUY_THRESHOLD_1H = s.indicators.rsi_buy_threshold_1h
    config.RSI_BUY_THRESHOLD_4H = s.indicators.rsi_buy_threshold_4h
    config.RSI_SELL_THRESHOLD_1H = s.indicators.rsi_sell_threshold_1h
    config.RSI_SELL_THRESHOLD_4H = s.indicators.rsi_sell_threshold_4h
    config.STOP_LOSS_PCT = s.risk.stop_loss_pct
    config.TAKE_PROFIT_PCT = s.risk.take_profit_pct
    config.MAX_ORDER_USDT = s.risk.max_order_usdt
    config.MAX_OPEN_POSITIONS = s.risk.max_open_positions
    config.MAX_ORDERS_PER_DAY = s.risk.max_orders_per_day
    config.MAX_DAILY_LOSS_PCT = s.risk.max_daily_loss_pct
    config.COOLDOWN_HOURS_AFTER_STOP = s.risk.cooldown_hours_after_stop
    config.MIN_POSITION_VALUE_USDT = s.risk.min_position_value_usdt
    config.USE_CLOSED_CANDLES_ONLY = s.data_quality.use_closed_candles_only
    config.MIN_CANDLES_EMA50 = s.data_quality.min_candles_for_ema50
    config.MIN_CANDLES_EMA200 = s.data_quality.min_candles_for_ema200
    config.MIN_CANDLES_RSI = s.data_quality.min_candles_for_rsi
    config.PRICE_SLIPPAGE_PCT = s.security.price_slippage_pct
    config.CONFIRMATION_PHRASE_REAL = s.security.confirmation_phrase_real
    config.DAILY_LOSS_TIMEZONE = s.daily_loss.timezone
    config.STATE_FILE = s.state.file
    config.LOG_LEVEL = s.logging.level
    config.LOG_FORMAT = s.logging.format
    config.TELEGRAM_MAX_MESSAGE_LEN = s.telegram.max_message_len
    config.TELEGRAM_PARSE_MODE = s.telegram.parse_mode


def teardown_test_env():
    """Restore original environment and check real files unchanged."""
    global _test_temp_dir
    
    # Close audit logger handlers to release file locks on Windows
    import logging
    audit_logger = logging.getLogger("audit")
    for handler in audit_logger.handlers[:]:
        handler.close()
        audit_logger.removeHandler(handler)
    
    # Check that real project files were not modified
    _check_real_files_unchanged()
    
    # Clean up temp directory
    if _test_temp_dir and _test_temp_dir.exists():
        shutil.rmtree(_test_temp_dir)
    _test_temp_dir = None
    
    # Restore network functions
    socket.socket.connect = _original_connect
    socket.create_connection = _original_create_connection
    
    # Restore dotenv
    if _original_load_dotenv:
        import dotenv
        dotenv.load_dotenv = _original_load_dotenv
    
    # Clear test env vars
    test_env_keys = [
        "STATE_FILE", "AUDIT_LOG_PATH",
        "API_KEY", "API_SECRET", "TELEGRAM_TOKEN", "TELEGRAM_ADMIN_ID",
        "BINANCE_TESTNET", "BINANCE_SPOT_MARKETS", "BINANCE_FUTURES_MARKETS",
        "BINANCE_DEFAULT_CANDLE_LIMIT", "BINANCE_SPOT_CANDLE_LIMIT", "BINANCE_FUTURES_CANDLE_LIMIT",
        "INDICATORS_RSI_PERIOD", "INDICATORS_EMA_FAST", "INDICATORS_EMA_SLOW",
        "RISK_STOP_LOSS_PCT", "RISK_TAKE_PROFIT_PCT", "RISK_MAX_ORDER_USDT",
        "RISK_MAX_OPEN_POSITIONS", "RISK_MAX_ORDERS_PER_DAY", "RISK_MAX_DAILY_LOSS_PCT",
        "RISK_COOLDOWN_HOURS_AFTER_STOP", "RISK_MIN_POSITION_VALUE_USDT",
        "DATA_QUALITY_USE_CLOSED_CANDLES_ONLY", "DATA_QUALITY_MIN_CANDLES_FOR_EMA50",
        "DATA_QUALITY_MIN_CANDLES_FOR_EMA200", "DATA_QUALITY_MIN_CANDLES_FOR_RSI",
        "SECURITY_PRICE_SLIPPAGE_PCT", "SECURITY_CONFIRMATION_PHRASE_REAL", "SECURITY_ADMIN_ID_REQUIRED",
        "DAILY_LOSS_TIMEZONE", "LOGGING_LEVEL", "LOGGING_FORMAT",
        "TELEGRAM_MAX_MESSAGE_LEN", "TELEGRAM_PARSE_MODE",
    ]
    for key in test_env_keys:
        if key in os.environ:
            del os.environ[key]


# Context manager for temporary test environment
class TestEnvironment:
    """Context manager for test environment setup/teardown."""
    
    def __enter__(self):
        setup_test_env()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        teardown_test_env()
        return False