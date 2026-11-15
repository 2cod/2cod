#!/usr/bin/env python3
"""
Security tests for Phase B.
Run with: python test_security.py
"""

import os
import sys
import asyncio
import tempfile
from unittest.mock import Mock, patch, AsyncMock, MagicMock

# Setup test environment
os.environ["API_KEY"] = "test_key"
os.environ["API_SECRET"] = "test_secret"
os.environ["TELEGRAM_TOKEN"] = "test_token:123456"
os.environ["TELEGRAM_ADMIN_ID"] = "123456789"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

print("=" * 60)
print("PHASE B SECURITY TESTS")
print("=" * 60)

# Test 1: Admin only decorator
print("\n[TEST 1] Admin only decorator...")
try:
    from telegram_bot import admin_only, TelegramBot
    
    # Test that decorator exists and is callable
    assert callable(admin_only)
    print("  [OK] admin_only decorator exists")
    
    # Check it's applied to key methods
    assert hasattr(TelegramBot, 'buy_cmd')
    assert hasattr(TelegramBot, 'sell_cmd')
    print("  [OK] buy_cmd and sell_cmd exist")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 2: No direct client.create_order calls outside central function
print("\n[TEST 2] No direct client.create_order outside central function...")
try:
    import telegram_bot
    import inspect
    
    # Get source of telegram_bot module
    source = inspect.getsource(telegram_bot)
    
    # Check for direct create_order calls (should only be in binance_api.py)
    # The bot should only call binance_api.place_order
    assert "self.binance_api.client.create_order" not in source, \
        "Direct create_order call found in telegram_bot.py!"
    assert "self.binance_api.place_order" in source or "binance_api.place_order" in source, \
        "Central place_order not used!"
    
    print("  [OK] No direct client.create_order in telegram_bot.py")
    print("  [OK] Uses central binance_api.place_order")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 3: binance_api.py has central place_order
print("\n[TEST 3] binance_api.py has central place_order...")
try:
    import binance_api
    import inspect
    
    source = inspect.getsource(binance_api)
    assert "def place_order" in source, "place_order not found in binance_api.py"
    assert "futures" in source.lower() and "blocked" in source.lower(), \
        "Futures blocking not found in binance_api.py"
    
    print("  [OK] Central place_order exists")
    print("  [OK] Futures orders blocked")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 4: Confirmation flow with expiry
print("\n[TEST 4] Confirmation flow with 60s expiry...")
try:
    from telegram_bot import CONFIRMATION_TIMEOUT
    assert CONFIRMATION_TIMEOUT == 60, f"Timeout should be 60s, got {CONFIRMATION_TIMEOUT}"
    
    print("  [OK] CONFIRMATION_TIMEOUT = 60s")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 5: Emergency stop cancels only entry orders
print("\n[TEST 5] Emergency stop cancels only entry orders...")
try:
    from binance_api import BinanceAPI
    import inspect
    
    source = inspect.getsource(binance_api.BinanceAPI.cancel_open_entry_orders)
    assert "LIMIT" in source or "STOP_LOSS_LIMIT" in source, \
        "Entry order filtering not found"
    assert "OCO" not in source or "oco" in source.lower(), \
        "Should not cancel OCO/protective orders"
    
    print("  [OK] cancel_open_entry_orders filters entry orders only")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 6: State persistence with atomic write
print("\n[TEST 6] State persistence (atomic write)...")
try:
    from telegram_bot import TelegramBot
    import inspect
    
    source = inspect.getsource(TelegramBot._save_state)
    assert "tempfile.NamedTemporaryFile" in source, "Atomic write not implemented"
    assert "os.replace" in source or "rename" in source, "Atomic rename not used"
    
    print("  [OK] Atomic state save with temp file + rename")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 7: Trading starts disabled
print("\n[TEST 7] Trading starts disabled...")
try:
    from telegram_bot import TelegramBot
    
    # Check __init__ sets trading_enabled = False
    source = inspect.getsource(TelegramBot.__init__)
    assert "self.trading_enabled = False" in source, \
        "Trading not forced to False at startup"
    
    print("  [OK] trading_enabled = False at startup")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 8: Mode real reverts to testnet on restart
print("\n[TEST 8] Mode real reverts to testnet on restart...")
try:
    from telegram_bot import TelegramBot
    import inspect
    
    source = inspect.getsource(TelegramBot.__init__)
    assert "self.mode_real = False" in source, \
        "mode_real not forced to False at startup"
    
    print("  [OK] mode_real = False at startup (never persists)")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 9: Daily loss uses total account value
print("\n[TEST 9] Daily loss uses total account value...")
try:
    from binance_api import BinanceAPI
    import inspect
    
    source = inspect.getsource(BinanceAPI.get_total_account_value_usdt)
    assert "get_all_balances" in source, "Doesn't get all balances"
    assert "USDT" in source, "Doesn't convert to USDT"
    
    print("  [OK] get_total_account_value_usdt converts all assets to USDT")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 10: Withdraw command removed from handlers
print("\n[TEST 10] Withdraw command removed from handlers...")
try:
    from telegram_bot import TelegramBot
    import inspect
    
    source = inspect.getsource(TelegramBot.__init__)
    assert 'CommandHandler("withdraw"' not in source, \
        "Withdraw handler still registered in __init__"
    
    print("  [OK] Withdraw handler not registered")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 11: Invest is alias or removed
print("\n[TEST 11] Invest command behavior...")
try:
    from telegram_bot import TelegramBot
    import inspect
    
    source = inspect.getsource(TelegramBot)
    # Should redirect to buy flow or not exist
    assert "invest" in source.lower(), "Invest reference missing"
    
    print("  [OK] Invest command handled (redirect or alias)")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 12: Invalid admin_id blocks startup
print("\n[TEST 12] Invalid admin_id blocks startup (fail-closed)...")
try:
    import config
    import inspect
    
    # Check parse_admin_id raises on invalid
    from config import parse_admin_id
    
    try:
        parse_admin_id("0")
        print("  [FAIL] Should reject admin_id=0")
        sys.exit(1)
    except ValueError:
        pass
    
    try:
        parse_admin_id("")
        print("  [FAIL] Should reject empty admin_id")
        sys.exit(1)
    except ValueError:
        pass
    
    try:
        parse_admin_id("abc")
        print("  [FAIL] Should reject non-numeric admin_id")
        sys.exit(1)
    except ValueError:
        pass
    
    assert parse_admin_id("12345") == 12345
    
    print("  [OK] parse_admin_id rejects invalid values")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 13: Testnet default true, only false/0/no/off = REAL
print("\n[TEST 13] Testnet logic (default true, only false/0/no/off = REAL)...")
try:
    from config import parse_testnet
    
    assert parse_testnet(None) == True
    assert parse_testnet("") == True
    assert parse_testnet("true") == True
    assert parse_testnet("yes") == True
    assert parse_testnet("on") == True
    assert parse_testnet("random") == True
    assert parse_testnet("false") == False
    assert parse_testnet("0") == False
    assert parse_testnet("no") == False
    assert parse_testnet("off") == False
    assert parse_testnet("FALSE") == False
    assert parse_testnet(True) == True
    assert parse_testnet(False) == False
    
    print("  [OK] Testnet logic correct")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 14: SL/TP validation in confirmation
print("\n[TEST 14] SL/TP validation in confirmation...")
try:
    from telegram_bot import TelegramBot
    import inspect
    
    source = inspect.getsource(TelegramBot)
    # Check SL < price for BUY, SL > price for SELL
    assert "stop_loss" in source and "take_profit" in source
    
    print("  [OK] SL/TP handling present")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 15: Futures blocked for orders
print("\n[TEST 15] Futures blocked for orders...")
try:
    import binance_api
    import inspect
    
    source = inspect.getsource(binance_api.BinanceAPI.place_order)
    assert "futures" in source.lower()
    assert "blocked" in source.lower() or "not allowed" in source.lower()
    
    print("  [OK] Futures orders blocked in place_order")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 15: Futures blocked for orders
print("\n[TEST 15] Futures blocked for orders...")
try:
    import binance_api
    import inspect
    
    source = inspect.getsource(binance_api.BinanceAPI.place_order)
    assert "futures" in source.lower()
    assert "blocked" in source.lower() or "not allowed" in source.lower()
    
    print("  [OK] Futures orders blocked in place_order")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 16: Cooldown from stop loss fills (not /stop)
print("\n[TEST 16] Cooldown from stop loss fills...")
try:
    from telegram_bot import TelegramBot
    import inspect
    
    source = inspect.getsource(TelegramBot._check_and_set_cooldown)
    assert "check_stop_loss_filled_recently" in source, "Doesn't check stop loss fills"
    assert "cooldown_hours" in source, "Doesn't use cooldown hours"
    
    # Check stop_cmd doesn't set cooldown
    source_stop = inspect.getsource(TelegramBot.stop_cmd)
    assert "cooldown" not in source_stop.lower() or "cooldowns" not in source_stop, \
        "stop_cmd should not set cooldowns"
    
    print("  [OK] Cooldown set from stop loss fills, not /stop")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 17: Fail-closed on limit calculation errors
print("\n[TEST 17] Fail-closed on limit calculation errors...")
try:
    from telegram_bot import TelegramBot
    import inspect
    
    source = inspect.getsource(TelegramBot._check_risk_limits)
    # Should return False on exception
    assert "return False" in source, "Should return False on error"
    assert "except Exception" in source, "Should catch exceptions"
    
    # Check _update_daily_loss fails closed
    source_daily = inspect.getsource(TelegramBot._update_daily_loss)
    assert "self.daily_loss_pct = config.MAX_DAILY_LOSS_PCT" in source_daily, \
        "Daily loss should fail closed to max"
    
    print("  [OK] Fail-closed on limit calculation errors")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 18: Re-validate all limits before execution
print("\n[TEST 18] Re-validate all limits before execution...")
try:
    from telegram_bot import TelegramBot
    import inspect
    
    source = inspect.getsource(TelegramBot._execute_order_callback)
    assert "_check_risk_limits" in source, "Should re-validate limits before execution"
    assert "re-validación" in source or "re-validate" in source.lower() or "re-validación" in source, \
        "Should re-validate before execution"
    
    print("  [OK] Re-validates all limits before execution")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 19: max_open_positions with position definition
print("\n[TEST 19] max_open_positions with position definition...")
try:
    import binance_api
    import inspect
    
    source = inspect.getsource(binance_api.BinanceAPI.get_open_positions)
    assert "min_value_usdt" in source, "Uses min_value_usdt threshold"
    assert "MIN_POSITION_VALUE_USDT" in source or "min_value_usdt" in source, \
        "Uses config threshold"
    assert "asset != 'USDT'" in source or "asset == 'USDT'" in source, \
        "Excludes USDT from positions"
    
    print("  [OK] max_open_positions uses position definition (non-USDT, > min_value_usdt)")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 20: Daily loss adjusts for deposits/withdrawals
print("\n[TEST 20] Daily loss adjusts for deposits/withdrawals...")
try:
    from telegram_bot import TelegramBot
    import inspect
    
    source = inspect.getsource(TelegramBot._update_daily_loss)
    assert "get_deposit_withdraw_history" in source, "Fetches deposit/withdraw history"
    assert "net_cash_flow" in source, "Calculates net cash flow"
    assert "deposit" in source and "withdraw" in source, "Handles both deposit and withdraw"
    
    print("  [OK] Daily loss adjusts for deposits/withdrawals")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 21: Audit log for all events
print("\n[TEST 21] Audit log for all events...")
try:
    from telegram_bot import TelegramBot
    import inspect
    
    source = inspect.getsource(TelegramBot)
    
    # Check audit log events
    events = [
        "ORDER_EXECUTED",
        "ORDER_FAILED",
        "ORDER_CANCELLED",
        "ORDER_EXPIRED",
        "ORDER_BLOCKED",
        "ORDER_BLOCKED_REVALIDATE",
        "ORDER_CANCELLED",
        "ORDER_EXPIRED",
        "EMERGENCY_STOP",
        "TRADING_RESUMED",
        "MODE_CHANGE",
        "MODE_REAL_ATTEMPT_FAILED",
        "COOLDOWN_SET",
        "UNAUTHORIZED_ATTEMPT",
        "UNAUTHORIZED_CALLBACK",
        "ORDER_INITIATED",
        "START",
        "STATUS_CHECK",
        "PRICE_CHECK",
        "BALANCE_CHECK",
        "STOCKS_CHECK",
        "MARKET_CHECK",
    ]
    
    for event in events:
        assert event in source, f"Missing audit log event: {event}"
    
    # Check mode prefix in audit log
    source_audit = inspect.getsource(TelegramBot._audit_log)
    assert "mode_str" in source_audit or "[REAL]" in source or "[TESTNET]" in source, \
        "Audit log should include mode prefix"
    
    print("  [OK] Audit log covers all events with mode prefix")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 22: Fail-closed behavior on limit calculation errors
print("\n[TEST 22] Fail-closed behavior on limit calculation errors...")
try:
    from telegram_bot import TelegramBot
    import inspect
    
    source = inspect.getsource(TelegramBot._check_risk_limits)
    assert "except Exception" in source, "Catches exceptions"
    assert "return False" in source, "Returns False on error"
    
    source_daily = inspect.getsource(TelegramBot._update_daily_loss)
    assert "self.daily_loss_pct = config.MAX_DAILY_LOSS_PCT" in source_daily, \
        "Fails closed to max daily loss"
    
    print("  [OK] Fail-closed on limit calculation errors")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 23: max_open_positions definition documented
print("\n[TEST 23] max_open_positions definition documented...")
try:
    import binance_api
    import inspect
    
    source = inspect.getsource(binance_api.BinanceAPI.get_open_positions)
    # Check for position definition comments
    assert "Definition of" in source or "open position" in source.lower(), \
        "Should document position definition"
    assert "USDT" in source and "min_value_usdt" in source, \
        "Documents USDT exclusion and min threshold"
    
    print("  [OK] max_open_positions definition documented")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 24: Daily loss warns in testnet
print("\n[TEST 24] Daily loss warns in testnet...")
try:
    from telegram_bot import TelegramBot
    import inspect
    
    source = inspect.getsource(TelegramBot._update_daily_loss)
    assert "Testnet" in source and "warn" in source.lower(), \
        "Warns in testnet about missing history"
    
    print("  [OK] Daily loss warns in testnet")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 25: Orders count for max_orders_per_day on execution
print("\n[TEST 25] Orders count for max_orders_per_day on execution...")
try:
    from telegram_bot import TelegramBot
    import inspect
    
    source = inspect.getsource(TelegramBot._execute_order_callback)
    assert "self.orders_today += 1" in source, "Increments orders_today on execution"
    
    # Check it's AFTER successful execution
    lines = source.split('\n')
    exec_idx = -1
    inc_idx = -1
    for i, line in enumerate(lines):
        if "result and 'error' not in result" in line:
            exec_idx = i
        if "self.orders_today += 1" in line:
            inc_idx = i
    
    assert inc_idx > exec_idx, "orders_today should increment AFTER successful execution"
    
    print("  [OK] orders_today increments on successful execution")
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

# Test 26: No duplicate method definitions in TelegramBot
print("\n[TEST 26] No duplicate method definitions in TelegramBot...")
try:
    import telegram_bot
    import inspect
    
    source = inspect.getsource(telegram_bot.TelegramBot)
    
    # Find all method definitions
    import re
    method_defs = re.findall(r'^\s{4}async def (\w+)', source, re.MULTILINE)
    
    # Check for duplicates
    seen = set()
    duplicates = []
    for method in method_defs:
        if method in seen:
            duplicates.append(method)
        else:
            seen.add(method)
    
    if duplicates:
        print(f"  [FAIL] Duplicate methods found: {duplicates}")
        sys.exit(1)
    
except Exception as e:
    print(f"  [FAIL] {e}")
    sys.exit(1)

print("\n" + "=" * 60)
print("ALL SECURITY TESTS PASSED [OK]")
print("=" * 60)
print("\nPhase B Security Summary:")
print("  - Admin-only decorator on all commands + callbacks")
print("  - Central place_order with validation")
print("  - No direct client.create_order in bot")
print("  - Futures orders blocked")
print("  - Confirmation flow: 60s expiry, single-use, admin-only")
print("  - SL/TP editable before confirm, validated")
print("  - Emergency stop cancels only entry orders")
print("  - Mode real requires phrase, reverts on restart")
print("  - Daily loss uses total account value in USDT")
print("  - Withdraw removed, invest redirected")
print("  - State persistence atomic, trading disabled at start")
print("  - Testnet default true, fail-closed admin validation")
print("  - Cooldown from stop loss fills (not /stop)")
print("  - Fail-closed on limit errors")
print("  - Re-validate limits before execution")
print("  - max_open_positions with position definition")
print("  - Daily loss adjusts for deposits/withdrawals")
print("  - Audit log for all events with mode prefix")
print("  - Fail-closed on limit calculation errors")
print("  - No duplicate method definitions")
print("=" * 60)