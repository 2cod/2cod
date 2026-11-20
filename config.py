import os
import sys
from pathlib import Path
from typing import List, Optional
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from dotenv import load_dotenv

load_dotenv()


def parse_testnet(v) -> bool:
    """
    Solo estos valores significan REAL (testnet=False):
    "false", "0", "no", "off" (case-insensitive).
    Cualquier otro valor (incluidos typos), vacío o ausente => testnet=True.
    """
    if v is None:
        return True
    if isinstance(v, bool):
        return v  # True -> testnet, False -> real
    s = str(v).strip().lower()
    if s in ("false", "0", "no", "off"):
        return False  # REAL
    return True  # TESTNET (default)


def parse_admin_id(v) -> int:
    """
    TELEGRAM_ADMIN_ID obligatorio, entero > 0.
    Sin valor por defecto; si falta o inválido -> ValueError (fail-closed).
    """
    if v is None or v == "":
        raise ValueError("TELEGRAM_ADMIN_ID es obligatorio y debe ser un entero > 0")
    try:
        iv = int(v)
        if iv <= 0:
            raise ValueError
        return iv
    except (ValueError, TypeError):
        raise ValueError("TELEGRAM_ADMIN_ID debe ser un entero positivo")


class BinanceConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BINANCE_", extra="ignore")

    api_key: str = Field(default="", validation_alias="API_KEY")
    api_secret: str = Field(default="", validation_alias="API_SECRET")
    default_candle_limit: int = Field(default=300, ge=50, le=1000)
    spot_candle_limit: int = Field(default=300, ge=50, le=1000)
    futures_candle_limit: int = Field(default=300, ge=50, le=1000)
    spot_markets: List[str] = Field(default_factory=list)
    futures_markets: List[str] = Field(default_factory=list)
    testnet: bool = Field(default=True, validation_alias="BINANCE_TESTNET")

    @field_validator("api_key")
    @classmethod
    def validate_api_key(cls, v: str) -> str:
        if not v:
            raise ValueError("BINANCE_API_KEY (or API_KEY) must be set")
        return v

    @field_validator("api_secret")
    @classmethod
    def validate_api_secret(cls, v: str) -> str:
        if not v:
            raise ValueError("BINANCE_API_SECRET (or API_SECRET) must be set")
        return v

    @field_validator("spot_markets")
    @classmethod
    def validate_spot_markets(cls, v: List[str]) -> List[str]:
        if not v:
            raise ValueError("At least one spot market must be configured")
        return v

    @field_validator("futures_markets")
    @classmethod
    def validate_futures_markets(cls, v: List[str]) -> List[str]:
        if not v:
            raise ValueError("At least one futures market must be configured")
        return v

    @field_validator("testnet", mode="before")
    @classmethod
    def validate_testnet(cls, v) -> bool:
        return parse_testnet(v)


class TelegramConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TELEGRAM_", extra="ignore")

    bot_token: str = Field(default="", validation_alias="TELEGRAM_TOKEN")
    admin_id: int = Field(validation_alias="TELEGRAM_ADMIN_ID")
    max_message_len: int = Field(default=4000, ge=100, le=4096)
    parse_mode: str = Field(default="HTML", pattern="^(HTML|Markdown|MarkdownV2)$")

    @field_validator("admin_id", mode="before")
    @classmethod
    def validate_admin_id(cls, v) -> int:
        return parse_admin_id(v)

    @field_validator("bot_token")
    @classmethod
    def validate_bot_token(cls, v: str) -> str:
        if not v:
            raise ValueError("TELEGRAM_TOKEN must be set")
        return v


class IndicatorsConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="INDICATORS_", extra="ignore")

    rsi_period: int = Field(default=14, ge=2, le=100)
    ema_fast: int = Field(default=50, ge=2, le=500)
    ema_slow: int = Field(default=200, ge=2, le=500)
    rsi_buy_threshold_1h: float = Field(default=40.0, ge=0, le=100)
    rsi_buy_threshold_4h: float = Field(default=60.0, ge=0, le=100)
    rsi_sell_threshold_1h: float = Field(default=65.0, ge=0, le=100)
    rsi_sell_threshold_4h: float = Field(default=60.0, ge=0, le=100)


class RiskConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RISK_", extra="ignore")

    stop_loss_pct: float = Field(default=0.02, gt=0, le=1)
    take_profit_pct: float = Field(default=0.04, gt=0, le=1)
    max_order_usdt: float = Field(default=500.0, gt=0)
    max_open_positions: int = Field(default=3, ge=1)
    max_orders_per_day: int = Field(default=10, ge=1)
    max_daily_loss_pct: float = Field(default=5.0, gt=0, le=100)
    cooldown_hours_after_stop: float = Field(default=4.0, ge=0)
    min_position_value_usdt: float = Field(default=10.0, gt=0)
    stop_limit_offset_pct: float = Field(default=0.005, gt=0, le=0.1)  # 0.5% default, max 10%


class DataQualityConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DATA_QUALITY_", extra="ignore")

    use_closed_candles_only: bool = Field(default=True)
    min_candles_for_ema50: int = Field(default=50, ge=1)
    min_candles_for_ema200: int = Field(default=200, ge=1)
    min_candles_for_rsi: int = Field(default=14, ge=1)


class SecurityConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SECURITY_", extra="ignore")

    price_slippage_pct: float = Field(default=1.0, ge=0, le=10)
    confirmation_phrase_real: str = Field(default="ENTIENDO QUE ESTO USA DINERO REAL Y ACEPTO EL RIESGO")
    admin_id_required: bool = Field(default=True)


class DailyLossConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DAILY_LOSS_", extra="ignore")

    timezone: str = Field(default="America/Tijuana")
    # Cálculo: (total_account_value_usdt_inicio_dia - total_account_value_usdt_actual) / total_account_value_usdt_inicio_dia * 100
    # Ajusta por depósitos/retiros del día. Si arranca a mitad del día, primera medición = base.


class StateConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="STATE_", extra="ignore")

    file: str = Field(default="bot_state.json")


class LoggingConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LOGGING_", extra="ignore")

    level: str = Field(default="INFO", pattern="^(DEBUG|INFO|WARNING|ERROR|CRITICAL)$")
    format: str = Field(default="%(asctime)s - %(name)s - %(levelname)s - %(message)s")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        nested_model_default_partial_update=True,
    )

    binance: BinanceConfig = Field(default_factory=BinanceConfig)
    telegram: TelegramConfig = Field(default_factory=TelegramConfig)
    indicators: IndicatorsConfig = Field(default_factory=IndicatorsConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)
    data_quality: DataQualityConfig = Field(default_factory=DataQualityConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    daily_loss: DailyLossConfig = Field(default_factory=DailyLossConfig)
    state: StateConfig = Field(default_factory=StateConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)


def load_settings() -> Settings:
    """Load settings from config.yaml with env var overrides."""
    import yaml

    config_path = Path(__file__).parent / "config.yaml"
    if config_path.exists():
        with open(config_path, "r", encoding="utf-8") as f:
            yaml_config = yaml.safe_load(f) or {}
    else:
        yaml_config = {}

    # Filter out empty string values so env vars take precedence
    def filter_empty(d):
        if not isinstance(d, dict):
            return d
        return {k: filter_empty(v) for k, v in d.items() if v != "" and v is not None}

    yaml_config = filter_empty(yaml_config)

    return Settings(**yaml_config)


# Cargar settings con fail-closed
try:
    settings = load_settings()
except Exception as e:
    print(f"CONFIG ERROR: {e}", file=sys.stderr)
    print("Bot detenido. Corrige config.yaml / .env y reinicia.", file=sys.stderr)
    sys.exit(1)


# Backward compatibility exports
API_KEY = settings.binance.api_key
API_SECRET = settings.binance.api_secret
TELEGRAM_TOKEN = settings.telegram.bot_token
TELEGRAM_ADMIN_ID = settings.telegram.admin_id

DEFAULT_CANDLE_LIMIT = settings.binance.default_candle_limit
SPOT_CANDLE_LIMIT = settings.binance.spot_candle_limit
FUTURES_CANDLE_LIMIT = settings.binance.futures_candle_limit
SPOT_MARKETS = settings.binance.spot_markets
FUTURES_MARKETS = settings.binance.futures_markets
BINANCE_TESTNET = settings.binance.testnet

RSI_PERIOD = settings.indicators.rsi_period
EMA_FAST = settings.indicators.ema_fast
EMA_SLOW = settings.indicators.ema_slow
RSI_BUY_THRESHOLD_1H = settings.indicators.rsi_buy_threshold_1h
RSI_BUY_THRESHOLD_4H = settings.indicators.rsi_buy_threshold_4h
RSI_SELL_THRESHOLD_1H = settings.indicators.rsi_sell_threshold_1h
RSI_SELL_THRESHOLD_4H = settings.indicators.rsi_sell_threshold_4h

STOP_LOSS_PCT = settings.risk.stop_loss_pct
TAKE_PROFIT_PCT = settings.risk.take_profit_pct
MAX_ORDER_USDT = settings.risk.max_order_usdt
MAX_OPEN_POSITIONS = settings.risk.max_open_positions
MAX_ORDERS_PER_DAY = settings.risk.max_orders_per_day
MAX_DAILY_LOSS_PCT = settings.risk.max_daily_loss_pct
COOLDOWN_HOURS_AFTER_STOP = settings.risk.cooldown_hours_after_stop
MIN_POSITION_VALUE_USDT = settings.risk.min_position_value_usdt
STOP_LIMIT_OFFSET_PCT = settings.risk.stop_limit_offset_pct

USE_CLOSED_CANDLES_ONLY = settings.data_quality.use_closed_candles_only
MIN_CANDLES_EMA50 = settings.data_quality.min_candles_for_ema50
MIN_CANDLES_EMA200 = settings.data_quality.min_candles_for_ema200
MIN_CANDLES_RSI = settings.data_quality.min_candles_for_rsi

PRICE_SLIPPAGE_PCT = settings.security.price_slippage_pct
CONFIRMATION_PHRASE_REAL = settings.security.confirmation_phrase_real

DAILY_LOSS_TIMEZONE = settings.daily_loss.timezone

STATE_FILE = settings.state.file

LOG_LEVEL = settings.logging.level
LOG_FORMAT = settings.logging.format

TELEGRAM_MAX_MESSAGE_LEN = settings.telegram.max_message_len
TELEGRAM_PARSE_MODE = settings.telegram.parse_mode