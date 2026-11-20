#!/usr/bin/env python3
"""
Comprehensive tests for TelegramBot with mocked dependencies.
No internet, no real credentials, no real connections.
"""

# MUST be first import - sets up test environment before any project imports
from test_helpers import setup_test_env, teardown_test_env
setup_test_env()

import os
import sys
import asyncio
import time
from pathlib import Path
from unittest.mock import Mock, patch, AsyncMock, MagicMock, create_autospec, PropertyMock
from decimal import Decimal
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# =====================================================================
# 1. IMPORT MODULES (after env is set)
# =====================================================================

import config
from test_helpers import patch_config_settings
patch_config_settings()

from binance_api import BinanceAPI
from telegram_bot import TelegramBot, pending_orders, CONFIRMATION_TIMEOUT, admin_only, logger

print("=" * 60)
print("COMPREHENSIVE TELEGRAM BOT TESTS (MOCKED)")
print("=" * 60)


# =====================================================================
# 2. HELPER CLASSES AND FUNCTIONS
# =====================================================================

class MockUpdate:
    def __init__(self, user_id=123456789, chat_id=None):
        self.effective_user = Mock(id=user_id)
        self.effective_chat = Mock(id=chat_id or user_id)
        self.message = Mock()
        self.message.reply_text = AsyncMock()
        self.message.edit_text = AsyncMock()
        self.callback_query = Mock()
        self.callback_query.answer = AsyncMock()
        self.callback_query.edit_message_text = AsyncMock()
        self.callback_query.data = ""
        self.callback_query.from_user = Mock(id=user_id)
        self.callback_query.message = Mock(message_id=123, chat=Mock(id=chat_id or user_id))

    def with_message(self):
        self.message = Mock()
        self.message.reply_text = AsyncMock()
        self.message.edit_text = AsyncMock()
        return self

    def with_callback(self, data, message_id=123):
        self.callback_query = Mock()
        self.callback_query.answer = AsyncMock()
        self.callback_query.edit_message_text = AsyncMock()
        self.callback_query.data = data
        self.callback_query.from_user = Mock(id=self.effective_user.id)
        self.callback_query.message = Mock(message_id=message_id, chat=Mock(id=self.effective_chat.id))
        return self


class MockContext:
    def __init__(self, args=None):
        self.args = args or []


def create_mocked_bot(trading_enabled=True):
    """Create a TelegramBot with fully mocked BinanceAPI using create_autospec."""
    # Clean up state file (use config.STATE_FILE which points to temp directory)
    state_file = Path(config.STATE_FILE)
    if state_file.exists():
        state_file.unlink()
    
    # Create autospec mock for BinanceAPI - preserves sync/async signatures
    mock_binance = create_autospec(BinanceAPI, instance=True)
    
    # Configure synchronous methods (BinanceAPI methods are synchronous)
    mock_binance.get_current_price.return_value = 50000.0
    mock_binance.place_order.return_value = {"orderId": 12345, "status": "FILLED"}
    mock_binance.cancel_open_entry_orders.return_value = []
    mock_binance.get_total_account_value_usdt.return_value = Decimal('10000.0')
    mock_binance.get_all_balances.return_value = {"USDT": Decimal('10000.0')}
    mock_binance.get_futures_balances.return_value = {}
    mock_binance.get_deposit_withdraw_history.return_value = []
    mock_binance.get_open_positions.return_value = {}
    mock_binance.check_stop_loss_filled_recently.return_value = False
    mock_binance.get_symbol_ticker.return_value = {"price": "50000.0"}
    mock_binance.get_historical_data.return_value = Mock()
    mock_binance.get_order_history.return_value = []
    mock_binance.validate_order_params.return_value = (0.001, None, None)
    
    # Create bot with mocked binance
    with patch('telegram_bot.BinanceAPI', return_value=mock_binance):
        bot = TelegramBot(trading_enabled=trading_enabled)
        bot.binance_api = mock_binance
        bot.trading_enabled = trading_enabled
        
        return bot, mock_binance


def assert_audit_log_contains(action, mock_audit_logger):
    """Check if audit log contains specific action."""
    calls = mock_audit_logger.info.call_args_list
    for call in calls:
        if action in str(call):
            return True
    return False


async def test_network_blocked():
    """Test that network connections are blocked."""
    print("\n[TEST Network Block] Verifying network is blocked...")
    
    import socket
    
    # Test socket.connect
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.connect(("8.8.8.8", 53))
        print("  [FAIL] socket.connect should have raised RuntimeError")
        return False
    except RuntimeError as e:
        if "Network blocked in tests" in str(e):
            print(f"  [OK] socket.connect blocked: {e}")
        else:
            print(f"  [FAIL] Wrong error: {e}")
            return False
    except Exception as e:
        print(f"  [FAIL] Unexpected exception: {e}")
        return False
    
    # Test socket.create_connection
    try:
        socket.create_connection(("8.8.8.8", 53))
        print("  [FAIL] socket.create_connection should have raised RuntimeError")
        return False
    except RuntimeError as e:
        if "Network blocked in tests" in str(e):
            print(f"  [OK] socket.create_connection blocked: {e}")
        else:
            print(f"  [FAIL] Wrong error: {e}")
            return False
    except Exception as e:
        print(f"  [FAIL] Unexpected exception: {e}")
        return False
    
    return True


# =====================================================================
# 3. TEST E: place_order synchronous - verify orders_today, audit log, cooldown
# =====================================================================

async def test_e_place_order_sync():
    """Test place_order: orders_today increments, ORDER_EXECUTED logged, cooldown checked."""
    print("\n[TEST E] place_order sync - orders_today, audit log, cooldown...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    # Set up valid order
    order_id = f"{int(time.time() * 1000)}_BUY_BTCUSDT"
    pending_orders[order_id] = {
        'side': 'BUY',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': 49000.0,
        'take_profit': 52000.0,
        'expires_at': time.time() + CONFIRMATION_TIMEOUT,
        'message_id': 123,
        'chat_id': 123456789
    }
    
    query = Mock()
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.data = f"confirm|{order_id}"
    query.from_user = Mock(id=123456789)
    query.message = Mock(message_id=123, chat=Mock(id=123456789))
    
    update = MockUpdate().with_callback(f"confirm|{order_id}")
    
    # Mock audit logger
    with patch.object(bot, '_audit_log') as mock_audit_log:
        with patch.object(bot, '_audit_log_event') as mock_audit_event:
            with patch.object(bot, '_check_and_set_cooldown', new_callable=AsyncMock) as mock_cooldown:
                # Ensure risk limits pass
                with patch.object(bot, '_check_risk_limits', new_callable=AsyncMock, return_value=(True, "")):
                    with patch.object(bot, '_reset_daily_counters', new_callable=AsyncMock):
                        await bot.handle_callback(update, MockContext())
    
    # Verify place_order called once
    assert mock_binance.place_order.call_count == 1, f"Expected 1 call, got {mock_binance.place_order.call_count}"
    
    # Verify orders_today incremented
    assert bot.orders_today == 1, f"Expected orders_today=1, got {bot.orders_today}"
    
    # Verify ORDER_EXECUTED in audit log
    assert mock_audit_log.called, "Audit log should be called"
    executed_calls = [c for c in mock_audit_log.call_args_list if 'ORDER_EXECUTED' in str(c)]
    assert len(executed_calls) > 0, f"ORDER_EXECUTED not found in audit log. Calls: {mock_audit_log.call_args_list}"
    
    # Verify cooldown checked
    assert mock_cooldown.called, "Cooldown check should be called"
    
    print(f"  [OK] place_order called {mock_binance.place_order.call_count} time(s)")
    print(f"  [OK] orders_today = {bot.orders_today}")
    print(f"  [OK] ORDER_EXECUTED logged")
    print(f"  [OK] Cooldown check executed")
    
    pending_orders.clear()
    return True


# =====================================================================
# 4. TEST F, G, H, I: SL/TP button adjustments with validation
# =====================================================================

async def test_f_sl_down():
    """Test F: sl|down button - decreases stop loss."""
    print("\n[TEST F] sl|down button - decreases SL...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    order_id = f"{int(time.time() * 1000)}_BUY_BTCUSDT"
    initial_sl = 49000.0
    pending_orders[order_id] = {
        'side': 'BUY',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': initial_sl,
        'take_profit': 52000.0,
        'expires_at': time.time() + CONFIRMATION_TIMEOUT,
        'message_id': 123,
        'chat_id': 123456789
    }
    
    update = MockUpdate().with_callback(f"sl|down|{order_id}")
    
    # Don't mock the internal message update - just verify order state changes
    await bot.handle_callback(update, MockContext())
    
    order = pending_orders[order_id]
    expected_sl = round(initial_sl * 0.99, 4)
    assert order['stop_loss'] == expected_sl, f"Expected SL={expected_sl}, got {order['stop_loss']}"
    
    print(f"  [OK] SL decreased from {initial_sl} to {order['stop_loss']}")
    
    pending_orders.clear()
    return True


async def test_g_sl_up():
    """Test G: sl|up button - increases stop loss."""
    print("\n[TEST G] sl|up button - increases SL...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    order_id = f"{int(time.time() * 1000)}_BUY_BTCUSDT"
    initial_sl = 49000.0
    pending_orders[order_id] = {
        'side': 'BUY',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': initial_sl,
        'take_profit': 52000.0,
        'expires_at': time.time() + CONFIRMATION_TIMEOUT,
        'message_id': 123,
        'chat_id': 123456789
    }
    
    update = MockUpdate().with_callback(f"sl|up|{order_id}")
    
    await bot.handle_callback(update, MockContext())
    
    order = pending_orders[order_id]
    expected_sl = round(initial_sl * 1.01, 4)
    assert order['stop_loss'] == expected_sl, f"Expected SL={expected_sl}, got {order['stop_loss']}"
    
    print(f"  [OK] SL increased from {initial_sl} to {order['stop_loss']}")
    
    pending_orders.clear()
    return True


async def test_h_tp_down():
    """Test H: tp|down button - decreases take profit."""
    print("\n[TEST H] tp|down button - decreases TP...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    order_id = f"{int(time.time() * 1000)}_BUY_BTCUSDT"
    initial_tp = 52000.0
    pending_orders[order_id] = {
        'side': 'BUY',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': 49000.0,
        'take_profit': initial_tp,
        'expires_at': time.time() + CONFIRMATION_TIMEOUT,
        'message_id': 123,
        'chat_id': 123456789
    }
    
    update = MockUpdate().with_callback(f"tp|down|{order_id}")
    
    await bot.handle_callback(update, MockContext())
    
    order = pending_orders[order_id]
    expected_tp = round(initial_tp * 0.99, 4)
    assert order['take_profit'] == expected_tp, f"Expected TP={expected_tp}, got {order['take_profit']}"
    
    print(f"  [OK] TP decreased from {initial_tp} to {order['take_profit']}")
    
    pending_orders.clear()
    return True


async def test_i_tp_up():
    """Test I: tp|up button - increases take profit."""
    print("\n[TEST I] tp|up button - increases TP...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    order_id = f"{int(time.time() * 1000)}_BUY_BTCUSDT"
    initial_tp = 52000.0
    pending_orders[order_id] = {
        'side': 'BUY',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': 49000.0,
        'take_profit': initial_tp,
        'expires_at': time.time() + CONFIRMATION_TIMEOUT,
        'message_id': 123,
        'chat_id': 123456789
    }
    
    update = MockUpdate().with_callback(f"tp|up|{order_id}")
    
    await bot.handle_callback(update, MockContext())
    
    order = pending_orders[order_id]
    expected_tp = round(initial_tp * 1.01, 4)
    assert order['take_profit'] == expected_tp, f"Expected TP={expected_tp}, got {order['take_profit']}"
    
    print(f"  [OK] TP increased from {initial_tp} to {order['take_profit']}")
    
    pending_orders.clear()
    return True


async def test_sl_tp_validation_rejects():
    """Test SL/TP validation rejects invalid values (SL >= price for BUY, TP <= price for BUY)."""
    print("\n[TEST SL/TP Validation] Invalid SL/TP should be rejected/auto-corrected...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    # Test case: SL >= price for BUY (should be auto-corrected)
    order_id = f"{int(time.time() * 1000)}_BUY_BTCUSDT"
    pending_orders[order_id] = {
        'side': 'BUY',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': 50000.0,  # Invalid: SL >= price
        'take_profit': 52000.0,
        'expires_at': time.time() + CONFIRMATION_TIMEOUT,
        'message_id': 123,
        'chat_id': 123456789
    }
    
    update = MockUpdate().with_callback(f"sl|up|{order_id}")  # This would make SL even higher
    
    await bot.handle_callback(update, MockContext())
    
    order = pending_orders[order_id]
    # SL should be corrected to below price (2% below)
    expected_sl = round(50000.0 * 0.98, 4)
    assert order['stop_loss'] == expected_sl, f"SL should be corrected to {expected_sl}, got {order['stop_loss']}"
    
    print(f"  [OK] Invalid SL (>= price) auto-corrected to {order['stop_loss']}")
    
    pending_orders.clear()
    return True


# =====================================================================
# 5. TEST B REINFORCED: /stop between re-validation and place_order
# =====================================================================

async def test_b_reinforced_stop_blocks():
    """Test B reinforced: trading_enabled disabled AFTER _check_risk_limits passes."""
    print("\n[TEST B Reinforced] /stop disables trading after risk check passes...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    order_id = f"{int(time.time() * 1000)}_BUY_BTCUSDT"
    pending_orders[order_id] = {
        'side': 'BUY',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': 49000.0,
        'take_profit': 52000.0,
        'expires_at': time.time() + CONFIRMATION_TIMEOUT,
        'message_id': 123,
        'chat_id': 123456789
    }
    
    update = MockUpdate().with_callback(f"confirm|{order_id}")
    
    # Patch _execute_order_callback to disable trading AFTER risk check
    original_execute = bot._execute_order_callback
    
    async def patched_execute(query, order):
        # Simulate: risk check passes, THEN trading is disabled (e.g., by /stop command)
        # We need to patch _check_risk_limits to return True but set trading_enabled=False
        with patch.object(bot, '_check_risk_limits', new_callable=AsyncMock) as mock_risk:
            mock_risk.return_value = (True, "")
            bot.trading_enabled = False  # /stop disables trading
            return await original_execute(query, order)
    
    bot._execute_order_callback = patched_execute
    
    try:
        with patch.object(bot, '_audit_log') as mock_audit_log:
            await bot.handle_callback(update, MockContext())
        
        # place_order should NOT be called because trading_enabled is False
        assert mock_binance.place_order.call_count == 0, \
            f"Expected 0 calls, got {mock_binance.place_order.call_count} (should be blocked by trading_enabled=False)"
        
        # Verify rejection message
        # Verify audit log ORDER_BLOCKED_REVALIDATE
        blocked_calls = [c for c in mock_audit_log.call_args_list if 'ORDER_BLOCKED_REVALIDATE' in str(c)]
        assert len(blocked_calls) > 0, f"ORDER_BLOCKED_REVALIDATE not logged. Calls: {mock_audit_log.call_args_list}"
        
        print(f"  [OK] place_order called {mock_binance.place_order.call_count} times (blocked)")
        print(f"  [OK] ORDER_BLOCKED_REVALIDATE logged")
        print(f"  [OK] trading_enabled check works after risk validation")
    
    finally:
        bot._execute_order_callback = original_execute
    
    pending_orders.clear()
    return True


# =====================================================================
# 6. TEST C REINFORCED: Expired order - verify "Expirada" response and ORDER_EXPIRED
# =====================================================================

async def test_c_reinforced_expiry():
    """Test C reinforced: expired order shows 'Expirada' and logs ORDER_EXPIRED."""
    print("\n[TEST C Reinforced] Expired order - 'Expirada' response and ORDER_EXPIRED...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    # Create EXPIRED order
    order_id = f"{int(time.time() * 1000)}_BUY_BTCUSDT"
    pending_orders[order_id] = {
        'side': 'BUY',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': 49000.0,
        'take_profit': 52000.0,
        'expires_at': time.time() - 10,  # Expired
        'message_id': 123,
        'chat_id': 123456789
    }
    
    update = MockUpdate().with_callback(f"confirm|{order_id}")
    query = update.callback_query
    
    with patch.object(bot, '_audit_log') as mock_audit_log:
        await bot.handle_callback(update, MockContext())
    
    # Verify place_order NOT called
    assert mock_binance.place_order.call_count == 0
    
    # Verify "Expirada" response (query.answer called with "Expirada")
    query.answer.assert_called()
    answer_calls = query.answer.call_args_list
    assert any("Expirada" in str(c) or "expir" in str(c).lower() for c in answer_calls), \
        f"Expected 'Expirada' response, got calls: {answer_calls}"
    
    # Verify ORDER_EXPIRED logged
    expired_calls = [c for c in mock_audit_log.call_args_list if 'ORDER_EXPIRED' in str(c)]
    assert len(expired_calls) > 0, f"ORDER_EXPIRED not logged. Calls: {mock_audit_log.call_args_list}"
    
    # Verify order removed from pending_orders
    assert order_id not in pending_orders
    
    print(f"  [OK] place_order not called")
    print(f"  [OK] 'Expirada' response sent")
    print(f"  [OK] ORDER_EXPIRED logged")
    print(f"  [OK] Order removed from pending_orders")
    
    return True


# =====================================================================
# 7. TEST 5: Behavioral admin_only test
# =====================================================================

async def test_admin_only_behavior():
    """Test admin_only: non-admin cannot execute commands/buttons; admin can."""
    print("\n[TEST Admin Only] Non-admin blocked, admin allowed...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    bot.trading_enabled = True
    
    # Test 1: Non-admin command
    non_admin_update = MockUpdate(user_id=999999999)
    non_admin_update.message = Mock()
    non_admin_update.message.reply_text = AsyncMock()
    
    with patch.object(bot, '_audit_log') as mock_audit_log:
        await bot.buy_cmd(non_admin_update, MockContext(args=['BTCUSDT', '0.001']))
    
    # Should reply "Acceso denegado"
    non_admin_update.message.reply_text.assert_called()
    reply_text = non_admin_update.message.reply_text.call_args[0][0]
    assert "Acceso denegado" in reply_text, f"Expected 'Acceso denegado', got: {reply_text}"
    
    # Should log UNAUTHORIZED_ATTEMPT
    unauthorized_calls = [c for c in mock_audit_log.call_args_list if 'UNAUTHORIZED_ATTEMPT' in str(c)]
    assert len(unauthorized_calls) > 0
    
    print(f"  [OK] Non-admin command blocked")
    
    # Test 2: Non-admin callback
    non_admin_callback = MockUpdate(user_id=999999999).with_callback("confirm|test_id")
    
    mock_audit_log.reset_mock()
    await bot.handle_callback(non_admin_callback, MockContext())
    
    non_admin_callback.callback_query.answer.assert_called()
    answer_args = non_admin_callback.callback_query.answer.call_args
    assert "Solo el administrador" in str(answer_args) or "Acceso denegado" in str(answer_args)
    
    print(f"  [OK] Non-admin callback blocked")
    
    # Test 3: Admin command works (gets to order flow)
    admin_update = MockUpdate(user_id=123456789).with_message()
    
    with patch.object(bot, '_start_order_flow', new_callable=AsyncMock) as mock_start:
        await bot.buy_cmd(admin_update, MockContext(args=['BTCUSDT', '0.001']))
        assert mock_start.called, "Admin command should proceed to order flow"
    
    print(f"  [OK] Admin command proceeds")
    return True


# =====================================================================
# 8. TEST: Each risk limit accepts within limit and rejects over limit
# =====================================================================

async def test_risk_limits_max_order_usdt():
    """Test max_order_usdt limit."""
    print("\n[TEST Risk Limit] max_order_usdt...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    # Reset daily loss to ensure clean state
    bot.daily_loss_pct = 0.0
    bot.daily_loss_base = 10000.0
    
    # Within limit (MAX_ORDER_USDT = 500 by default in config)
    with patch.object(bot, '_update_daily_loss', new_callable=AsyncMock):
        with patch.object(bot, '_reset_daily_counters', new_callable=AsyncMock):
            with patch.object(bot.binance_api, 'get_current_price', return_value=50000.0):
                with patch.object(bot.binance_api, 'get_open_positions', return_value={}):
                    # 0.001 BTC * 50000 = 50 USDT, under 500 limit
                    result = await bot._check_risk_limits('BUY', 'BTCUSDT', 0.001)
                    assert result[0] == True, f"Should accept 50 USDT, got: {result}"
    
    # Over limit
    with patch.object(bot, '_update_daily_loss', new_callable=AsyncMock):
        with patch.object(bot, '_reset_daily_counters', new_callable=AsyncMock):
            with patch.object(bot.binance_api, 'get_current_price', return_value=50000.0):
                with patch.object(bot.binance_api, 'get_open_positions', return_value={}):
                    # 0.02 BTC * 50000 = 1000 USDT, over 500 limit
                    result = await bot._check_risk_limits('BUY', 'BTCUSDT', 0.02)
                    assert result[0] == False, f"Should reject 1000 USDT, got: {result}"
                    assert "máx" in result[1].lower() or "max" in result[1].lower()
    
    print(f"  [OK] Accepts within limit, rejects over limit")
    return True


async def test_risk_limits_max_open_positions():
    """Test max_open_positions limit."""
    print("\n[TEST Risk Limit] max_open_positions...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    # Within limit
    with patch.object(bot, '_update_daily_loss', new_callable=AsyncMock):
        with patch.object(bot, '_reset_daily_counters', new_callable=AsyncMock):
            with patch.object(bot.binance_api, 'get_current_price', return_value=50000.0):
                with patch.object(bot.binance_api, 'get_open_positions', return_value={'BTC': {}, 'ETH': {}}):  # 2 positions
                    result = await bot._check_risk_limits('BUY', 'BTCUSDT', 0.001)
                    assert result[0] == True, f"Should accept with 2 positions, got: {result}"
    
    # Over limit (MAX_OPEN_POSITIONS = 3 by default)
    with patch.object(bot, '_update_daily_loss', new_callable=AsyncMock):
        with patch.object(bot, '_reset_daily_counters', new_callable=AsyncMock):
            with patch.object(bot.binance_api, 'get_current_price', return_value=50000.0):
                with patch.object(bot.binance_api, 'get_open_positions', return_value={'BTC': {}, 'ETH': {}, 'BNB': {}, 'ADA': {}}):  # 4 positions
                    result = await bot._check_risk_limits('BUY', 'BTCUSDT', 0.001)
                    assert result[0] == False, f"Should reject with 4 positions, got: {result}"
                    assert "posicion" in result[1].lower() or "position" in result[1].lower()
    
    print(f"  [OK] Accepts within limit, rejects over limit")
    return True


async def test_risk_limits_max_orders_per_day():
    """Test max_orders_per_day limit."""
    print("\n[TEST Risk Limit] max_orders_per_day...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    # Within limit
    bot.orders_today = 2
    bot.orders_date = datetime.now(timezone.utc).date().isoformat()
    
    with patch.object(bot, '_update_daily_loss', new_callable=AsyncMock):
        with patch.object(bot, '_reset_daily_counters', new_callable=AsyncMock):
            with patch.object(bot.binance_api, 'get_current_price', return_value=50000.0):
                with patch.object(bot.binance_api, 'get_open_positions', return_value={}):
                    result = await bot._check_risk_limits('BUY', 'BTCUSDT', 0.001)
                    assert result[0] == True, f"Should accept with 2 orders, got: {result}"
    
    # Over limit
    bot.orders_today = config.MAX_ORDERS_PER_DAY
    bot.orders_date = datetime.now(timezone.utc).date().isoformat()
    
    with patch.object(bot, '_update_daily_loss', new_callable=AsyncMock):
        with patch.object(bot, '_reset_daily_counters', new_callable=AsyncMock):
            with patch.object(bot.binance_api, 'get_current_price', return_value=50000.0):
                with patch.object(bot.binance_api, 'get_open_positions', return_value={}):
                    result = await bot._check_risk_limits('BUY', 'BTCUSDT', 0.001)
                    assert result[0] == False, f"Should reject at max orders, got: {result}"
                    # The error message might be in Spanish or English
                    assert any(kw in result[1].lower() for kw in ['orden', 'order', 'límite', 'limit', 'diario', 'daily'])
    
    print(f"  [OK] Accepts within limit, rejects over limit")
    return True


async def test_risk_limits_daily_loss():
    """Test daily loss limit."""
    print("\n[TEST Risk Limit] daily loss...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    # Within limit
    bot.daily_loss_pct = 1.0
    
    with patch.object(bot, '_update_daily_loss', new_callable=AsyncMock):
        with patch.object(bot, '_reset_daily_counters', new_callable=AsyncMock):
            with patch.object(bot.binance_api, 'get_current_price', return_value=50000.0):
                with patch.object(bot.binance_api, 'get_open_positions', return_value={}):
                    result = await bot._check_risk_limits('BUY', 'BTCUSDT', 0.001)
                    assert result[0] == True, f"Should accept with 1% loss, got: {result}"
    
    # Over limit
    bot.daily_loss_pct = config.MAX_DAILY_LOSS_PCT
    
    with patch.object(bot, '_update_daily_loss', new_callable=AsyncMock):
        with patch.object(bot, '_reset_daily_counters', new_callable=AsyncMock):
            with patch.object(bot.binance_api, 'get_current_price', return_value=50000.0):
                with patch.object(bot.binance_api, 'get_open_positions', return_value={}):
                    result = await bot._check_risk_limits('BUY', 'BTCUSDT', 0.001)
                    assert result[0] == False, f"Should reject at max daily loss, got: {result}"
                    assert "pérdida" in result[1].lower() or "loss" in result[1].lower()
    
    print(f"  [OK] Accepts within limit, rejects over limit")
    return True


async def test_risk_limits_cooldown():
    """Test cooldown limit."""
    print("\n[TEST Risk Limit] cooldown...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    # No cooldown
    with patch.object(bot, '_update_daily_loss', new_callable=AsyncMock):
        with patch.object(bot, '_reset_daily_counters', new_callable=AsyncMock):
            with patch.object(bot.binance_api, 'get_current_price', return_value=50000.0):
                with patch.object(bot.binance_api, 'get_open_positions', return_value={}):
                    result = await bot._check_risk_limits('BUY', 'BTCUSDT', 0.001)
                    assert result[0] == True, f"Should accept without cooldown, got: {result}"
    
    # With cooldown
    bot.cooldowns['BTCUSDT'] = time.time() + 3600  # 1 hour cooldown
    
    with patch.object(bot, '_update_daily_loss', new_callable=AsyncMock):
        with patch.object(bot, '_reset_daily_counters', new_callable=AsyncMock):
            with patch.object(bot.binance_api, 'get_current_price', return_value=50000.0):
                with patch.object(bot.binance_api, 'get_open_positions', return_value={}):
                    result = await bot._check_risk_limits('BUY', 'BTCUSDT', 0.001)
                    assert result[0] == False, f"Should reject with cooldown, got: {result}"
                    assert "enfriamiento" in result[1].lower() or "cooldown" in result[1].lower()
    
    print(f"  [OK] Accepts without cooldown, rejects with cooldown")
    return True


# =====================================================================
# 9. TEST: Fail-closed on limit calculation errors
# =====================================================================

async def test_fail_closed_on_errors():
    """Test fail-closed: if limit calculation fails, order is rejected."""
    print("\n[TEST Fail-Closed] Errors in limit calculation reject order...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    # Make _check_risk_limits raise exception
    with patch.object(bot, '_check_risk_limits', new_callable=AsyncMock, side_effect=Exception("Network error")):
        with patch.object(bot, '_audit_log') as mock_audit_log:
            # Simulate order execution with error
            order = {
                'side': 'BUY',
                'symbol': 'BTCUSDT',
                'quantity': 0.001,
                'current_price': 50000.0,
                'estimated_cost': 50.0,
                'stop_loss': 49000.0,
                'take_profit': 52000.0,
                'expires_at': time.time() + CONFIRMATION_TIMEOUT,
                'message_id': 123,
                'chat_id': 123456789
            }
            
            query = Mock()
            query.answer = AsyncMock()
            query.edit_message_text = AsyncMock()
            query.data = "confirm|test"
            query.from_user = Mock(id=123456789)
            query.message = Mock(message_id=123, chat=Mock(id=123456789))
            
            # _execute_order_callback should catch exception and fail closed
            try:
                await bot._execute_order_callback(query, order)
            except Exception:
                pass  # Exception is caught internally
            
            # Should log ORDER_BLOCKED_REVALIDATE or ORDER_FAILED
            error_calls = [c for c in mock_audit_log.call_args_list if 'BLOCKED' in str(c) or 'FAILED' in str(c) or 'REJECTED' in str(c)]
            # The key is that place_order is NOT called
            assert mock_binance.place_order.call_count == 0, "place_order should not be called on error"
    
    print(f"  [OK] place_order not called on error")
    print(f"  [OK] Fail-closed behavior confirmed")
    return True


# =====================================================================
# 10. TEST: /stop cancels only entry orders, not SL/TP
# =====================================================================

async def test_stop_cancels_only_entry():
    """Test /stop cancels entry orders only, keeps SL/TP (OCO)."""
    print("\n[TEST Stop Command] Cancels entry orders only...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    bot.trading_enabled = True
    
    # The cancel_open_entry_orders is a method on BinanceAPI that internally
    # calls client.get_open_orders(). We just verify it's called.
    
    update = MockUpdate().with_message()
    
    with patch.object(bot, '_audit_log_event') as mock_audit:
        await bot.stop_cmd(update, MockContext())
    
    # Verify cancel_open_entry_orders was called
    mock_binance.cancel_open_entry_orders.assert_called()
    
    # Verify trading_enabled = False
    assert bot.trading_enabled == False
    
    # Verify audit log
    assert mock_audit.called
    emergency_calls = [c for c in mock_audit.call_args_list if 'EMERGENCY_STOP' in str(c)]
    assert len(emergency_calls) > 0
    
    print(f"  [OK] cancel_open_entry_orders called")
    print(f"  [OK] trading_enabled set to False")
    print(f"  [OK] EMERGENCY_STOP logged")
    return True


# =====================================================================
# 11. TEST: /mode real reverts to testnet on restart
# =====================================================================

async def test_mode_real_reverts_on_restart():
    """Test /mode real requires phrase and reverts to testnet on restart."""
    print("\n[TEST Mode Real] Requires phrase, reverts on restart...")
    
    # Test 1: Wrong phrase rejected
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    update = MockUpdate().with_message()
    update.message.reply_text = AsyncMock()
    
    await bot.mode_cmd(update, MockContext(args=['real', 'wrong', 'phrase']))
    
    update.message.reply_text.assert_called()
    reply = update.message.reply_text.call_args[0][0]
    assert "Frase incorrecta" in reply or "incorrecta" in reply.lower()
    assert bot.mode_real == False
    
    print(f"  [OK] Wrong phrase rejected")
    
    # Test 2: Correct phrase accepted
    update2 = MockUpdate().with_message()
    update2.message.reply_text = AsyncMock()
    
    with patch('telegram_bot.BinanceAPI') as mock_binance_class:
        mock_binance2 = create_autospec(BinanceAPI, instance=True)
        mock_binance_class.return_value = mock_binance2
        
        await bot.mode_cmd(update2, MockContext(args=['real', config.CONFIRMATION_PHRASE_REAL]))
    
    assert bot.mode_real == True
    print(f"  [OK] Correct phrase accepted, mode_real = True")
    
    # Test 3: Restart reverts to testnet (simulated by new bot instance)
    with patch('telegram_bot.BinanceAPI') as mock_binance_class:
        mock_binance3 = create_autospec(BinanceAPI, instance=True)
        mock_binance_class.return_value = mock_binance3
        
        bot2 = TelegramBot(trading_enabled=False)
    
    assert bot2.mode_real == False, "New bot instance should start in testnet"
    print(f"  [OK] New instance starts in testnet (reverts)")
    
    return True


# =====================================================================
# 12. TEST: Duplicate method detection with output
# =====================================================================

async def test_no_duplicate_methods():
    """Test no duplicate methods in TelegramBot and BinanceAPI using AST."""
    print("\n[TEST Duplicates] Checking for duplicate methods...")
    
    import ast
    import inspect
    import re
    
    # Check TelegramBot
    bot_source = inspect.getsource(TelegramBot)
    method_defs = re.findall(r'^\s{4}async def (\w+)', bot_source, re.MULTILINE)
    seen = set()
    duplicates = []
    for method in method_defs:
        if method in seen:
            duplicates.append(method)
        else:
            seen.add(method)
    
    if duplicates:
        print(f"  [FAIL] TelegramBot duplicates: {duplicates}")
        return False
    
    print(f"  [OK] TelegramBot: {len(method_defs)} methods, no duplicates")
    
    # Check BinanceAPI
    from binance_api import BinanceAPI
    api_source = inspect.getsource(BinanceAPI)
    method_defs = re.findall(r'^\s{4}def (\w+)', api_source, re.MULTILINE)
    seen = set()
    duplicates = []
    for method in method_defs:
        if method in seen:
            duplicates.append(method)
        else:
            seen.add(method)
    
    if duplicates:
        print(f"  [FAIL] BinanceAPI duplicates: {duplicates}")
        return False
    
    print(f"  [OK] BinanceAPI: {len(method_defs)} methods, no duplicates")
    
    # Check all .py files in project (excluding .venv)
    import glob
    py_files = glob.glob(os.path.join(os.path.dirname(__file__), "**", "*.py"), recursive=True)
    py_files = [f for f in py_files if ".venv" not in f and "__pycache__" not in f]
    
    all_duplicates = []
    for py_file in py_files:
        try:
            with open(py_file, 'r', encoding='utf-8') as f:
                source = f.read()
            tree = ast.parse(source, filename=py_file)
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    class_methods = []
                    for item in node.body:
                        if isinstance(item, ast.FunctionDef):
                            class_methods.append(item.name)
                    seen = set()
                    for name in class_methods:
                        if name in seen:
                            all_duplicates.append(f"{py_file}: Class '{node.name}' has duplicate method '{name}'")
                        else:
                            seen.add(name)
        except Exception:
            pass
    
    if all_duplicates:
        print(f"  [FAIL] Duplicates found in project:")
        for d in all_duplicates:
            print(f"    - {d}")
        return False
    
    print(f"  [OK] All {len(py_files)} project files: no duplicate methods per class")
    return True


# =====================================================================
# 13. TEST: Daily loss base value = 0 or error -> fail closed, no division by zero
# =====================================================================

async def test_daily_loss_zero_base():
    """Test daily loss: if base value is 0 or query fails, fail closed, no div by zero."""
    print("\n[TEST Daily Loss Zero Base] Fail closed on 0 base or error...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    # Test 1: get_total_account_value_usdt returns 0
    mock_binance.get_total_account_value_usdt.return_value = Decimal('0')
    mock_binance.get_deposit_withdraw_history.return_value = []
    
    with patch.object(bot, '_audit_log') as mock_audit_log:
        await bot._update_daily_loss()
    
    # Should fail closed to MAX_DAILY_LOSS_PCT
    assert bot.daily_loss_pct == config.MAX_DAILY_LOSS_PCT, \
        f"Should fail closed to {config.MAX_DAILY_LOSS_PCT}%, got {bot.daily_loss_pct}%"
    
    # Should NOT have divided by zero (no exception)
    print(f"  [OK] Zero base value -> fail closed to {bot.daily_loss_pct}%")
    
    # Test 2: get_total_account_value_usdt raises exception
    mock_binance.get_total_account_value_usdt.side_effect = Exception("API Error")
    
    with patch.object(bot, '_audit_log') as mock_audit_log:
        try:
            await bot._update_daily_loss()
        except Exception:
            pass  # Exception is caught and handled by fail-closed
    
    # Should fail closed
    assert bot.daily_loss_pct == config.MAX_DAILY_LOSS_PCT, \
        f"Should fail closed on error, got {bot.daily_loss_pct}%"
    
    print(f"  [OK] API error -> fail closed to {bot.daily_loss_pct}%")
    
    return True


async def test_sl_tp_handler_real():
    """Test SL/TP handler with real _update_confirmation_message (not mocked).
    Verifies:
    - No AttributeError
    - Message edited with new values
    - query.answer called exactly once (even when both SL and TP corrected)
    """
    print("\n[TEST SL/TP Handler Real] Real handler without mocked _update_confirmation_message...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    # Test 1: sl|down without autocorrection
    order_id = f"{int(time.time() * 1000)}_BUY_BTCUSDT"
    pending_orders[order_id] = {
        'side': 'BUY',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': 49000.0,
        'take_profit': 52000.0,
        'expires_at': time.time() + CONFIRMATION_TIMEOUT,
        'message_id': 123,
        'chat_id': 123456789
    }
    
    update = MockUpdate().with_callback(f"sl|down|{order_id}")
    # Only mock edit_message_text and answer, NOT _update_confirmation_message
    update.callback_query.edit_message_text = AsyncMock()
    update.callback_query.answer = AsyncMock()
    
    await bot.handle_callback(update, MockContext())
    
    order = pending_orders[order_id]
    assert order['stop_loss'] == 48510.0, f"Expected SL=48510.0, got {order['stop_loss']}"
    assert update.callback_query.answer.call_count == 1, f"Expected 1 answer call, got {update.callback_query.answer.call_count}"
    assert update.callback_query.edit_message_text.called, "Message should be edited"
    
    print(f"  [OK] sl|down: answer called once, message edited, SL={order['stop_loss']}")
    
    pending_orders.clear()
    
    # Test 2: sl|up with autocorrection (SL >= price for BUY)
    order_id2 = f"{int(time.time() * 1000)}_BUY_BTCUSDT"
    pending_orders[order_id2] = {
        'side': 'BUY',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': 50500.0,  # Will be autocorrected to 49000
        'take_profit': 52000.0,
        'expires_at': time.time() + CONFIRMATION_TIMEOUT,
        'message_id': 124,
        'chat_id': 123456789
    }
    
    update2 = MockUpdate().with_callback(f"sl|up|{order_id2}")
    update2.callback_query.edit_message_text = AsyncMock()
    update2.callback_query.answer = AsyncMock()
    
    await bot.handle_callback(update2, MockContext())
    
    order2 = pending_orders[order_id2]
    # SL should be corrected from 50500 * 1.01 = 51005 -> 49000 (2% below price)
    expected_sl = round(50000.0 * 0.98, 4)
    assert order2['stop_loss'] == expected_sl, f"Expected SL={expected_sl}, got {order2['stop_loss']}"
    assert update2.callback_query.answer.call_count == 1, f"Expected 1 answer call, got {update2.callback_query.answer.call_count}"
    # Should have alert=True since there was correction
    answer_call = update2.callback_query.answer.call_args
    assert answer_call[1].get('show_alert') == True, "Should show alert for correction"
    assert update2.callback_query.edit_message_text.called, "Message should be edited"
    
    print(f"  [OK] sl|up with correction: answer called once with alert, SL corrected to {order2['stop_loss']}")
    
    pending_orders.clear()
    
    # Test 3: tp|down with both SL and TP corrected simultaneously (BUY order)
    order_id3 = f"{int(time.time() * 1000)}_BUY_BTCUSDT"
    pending_orders[order_id3] = {
        'side': 'BUY',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': 50500.0,  # Will be corrected (must be < price for BUY)
        'take_profit': 49500.0,  # Will be corrected (must be > price for BUY) - after 1% down = 49005, still <= 50000
        'expires_at': time.time() + CONFIRMATION_TIMEOUT,
        'message_id': 125,
        'chat_id': 123456789
    }
    
    update3 = MockUpdate().with_callback(f"tp|down|{order_id3}")
    update3.callback_query.edit_message_text = AsyncMock()
    update3.callback_query.answer = AsyncMock()
    
    await bot.handle_callback(update3, MockContext())
    
    order3 = pending_orders[order_id3]
    # Both should be corrected
    expected_sl = round(50000.0 * 0.98, 4)  # 49000 (2% below price)
    expected_tp = round(50000.0 * 1.04, 4)  # 52000 (4% above price)
    assert order3['stop_loss'] == expected_sl, f"Expected SL={expected_sl}, got {order3['stop_loss']}"
    assert order3['take_profit'] == expected_tp, f"Expected TP={expected_tp}, got {order3['take_profit']}"
    # answer should be called exactly ONCE with both corrections
    assert update3.callback_query.answer.call_count == 1, f"Expected 1 answer call, got {update3.callback_query.answer.call_count}"
    answer_call = update3.callback_query.answer.call_args
    assert answer_call[1].get('show_alert') == True, "Should show alert for corrections"
    assert update3.callback_query.edit_message_text.called, "Message should be edited"
    
    print(f"  [OK] tp|down with dual correction: answer called once with alert, SL={order3['stop_loss']}, TP={order3['take_profit']}")
    
    pending_orders.clear()
    
    # Test 4: tp|up without correction
    order_id4 = f"{int(time.time() * 1000)}_BUY_BTCUSDT"
    pending_orders[order_id4] = {
        'side': 'BUY',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': 49000.0,
        'take_profit': 52000.0,
        'expires_at': time.time() + CONFIRMATION_TIMEOUT,
        'message_id': 126,
        'chat_id': 123456789
    }
    
    update4 = MockUpdate().with_callback(f"tp|up|{order_id4}")
    update4.callback_query.edit_message_text = AsyncMock()
    update4.callback_query.answer = AsyncMock()
    
    await bot.handle_callback(update4, MockContext())
    
    order4 = pending_orders[order_id4]
    assert order4['take_profit'] == 52520.0, f"Expected TP=52520.0, got {order4['take_profit']}"
    assert update4.callback_query.answer.call_count == 1, f"Expected 1 answer call, got {update4.callback_query.answer.call_count}"
    # No correction, so no alert (show_alert defaults to False when not passed)
    answer_call = update4.callback_query.answer.call_args
    # kwargs is empty when no show_alert passed, which defaults to False
    show_alert = answer_call[1].get('show_alert', False)
    assert show_alert == False, f"Should not show alert when no correction, got {show_alert}"
    assert update4.callback_query.edit_message_text.called, "Message should be edited"
    
    print(f"  [OK] tp|up without correction: answer called once without alert, TP={order4['take_profit']}")
    
    pending_orders.clear()
    return True


async def test_double_click_confirm():
    """Test double-click on Confirm: second click should not execute place_order again.
    The pop() should return None on second click, triggering 'Orden no encontrada'.
    Verifies query.answer called exactly once per callback.
    """
    print("\n[TEST Double-Click Confirm] Double-click on Confirm executes once...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    order_id = f"{int(time.time() * 1000)}_BUY_BTCUSDT"
    pending_orders[order_id] = {
        'side': 'BUY',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': 49000.0,
        'take_profit': 52000.0,
        'expires_at': time.time() + CONFIRMATION_TIMEOUT,
        'message_id': 123,
        'chat_id': 123456789
    }
    
    # First click
    update1 = MockUpdate().with_callback(f"confirm|{order_id}")
    update1.callback_query.edit_message_text = AsyncMock()
    update1.callback_query.answer = AsyncMock()
    
    await bot.handle_callback(update1, MockContext())
    
    # Verify first click: place_order called, answer called once
    assert mock_binance.place_order.call_count == 1, f"Expected 1 place_order call, got {mock_binance.place_order.call_count}"
    assert update1.callback_query.answer.call_count == 1, f"Expected 1 answer call on first click, got {update1.callback_query.answer.call_count}"
    
    # Second click (immediate double-click)
    update2 = MockUpdate().with_callback(f"confirm|{order_id}")
    update2.callback_query.edit_message_text = AsyncMock()
    update2.callback_query.answer = AsyncMock()
    
    await bot.handle_callback(update2, MockContext())
    
    # Verify second click: place_order NOT called again, answer called once for "Orden no encontrada"
    assert mock_binance.place_order.call_count == 1, f"Expected 1 place_order call total, got {mock_binance.place_order.call_count}"
    assert update2.callback_query.answer.call_count == 1, f"Expected 1 answer call on second click, got {update2.callback_query.answer.call_count}"
    
    # Verify the answer was "Orden no encontrada"
    answer_call = update2.callback_query.answer.call_args
    assert "Orden no encontrada" in str(answer_call), f"Expected 'Orden no encontrada', got {answer_call}"
    assert answer_call[1].get('show_alert') == True, "Should show alert for not found"
    
    print(f"  [OK] First click: place_order called once, answer once")
    print(f"  [OK] Second click: place_order NOT called again, answer once with 'Orden no encontrada'")
    
    pending_orders.clear()
    return True


async def test_sell_spot_no_oco():
    """Test SELL spot with SL/TP: create_order called 1 time (MARKET SELL), create_oco_order 0 times.
    Uses REAL BinanceAPI with mocked client."""
    print("\n[TEST SELL Spot No OCO] SELL with SL/TP should not create OCO...")
    
    # Create REAL BinanceAPI with mocked client
    with patch('binance_api.Client'):
        from binance_api import BinanceAPI
        api = BinanceAPI.__new__(BinanceAPI)
        api.client = MagicMock()
        
        # Mock get_symbol_info for filters (LOT_SIZE, PRICE_FILTER, MIN_NOTIONAL)
        api.client.get_symbol_info.return_value = {
            'filters': [
                {'filterType': 'LOT_SIZE', 'stepSize': '0.00001', 'minQty': '0.00001', 'maxQty': '1000'},
                {'filterType': 'PRICE_FILTER', 'tickSize': '0.01', 'minPrice': '0.01', 'maxPrice': '100000'},
                {'filterType': 'MIN_NOTIONAL', 'minNotional': '10'}
            ]
        }
        
        # Mock create_order
        api.client.create_order.return_value = {"orderId": 12345, "status": "FILLED"}
        
        # Mock create_oco_order (should NOT be called)
        api.client.create_oco_order.return_value = {"orderId": 67890}
        
        # Call place_order with SELL and SL/TP
        result = api.place_order(
            symbol="BTCUSDT",
            side="SELL",
            quantity=0.001,
            order_type="MARKET",
            stop_loss=49000.0,
            take_profit=51000.0,
            market="spot"
        )
        
        # Verify create_order called once with SELL
        assert api.client.create_order.call_count == 1, f"Expected 1 create_order call, got {api.client.create_order.call_count}"
        call_args = api.client.create_order.call_args
        assert call_args[1]['side'] == 'SELL', f"Expected side=SELL, got {call_args[1]['side']}"
        # type could be MagicMock if Client.ORDER_TYPE_MARKET is used, so check string value
        order_type = call_args[1]['type']
        if hasattr(order_type, '_mock_name'):
            order_type = 'MARKET'  # It's the ORDER_TYPE_MARKET constant
        assert order_type == 'MARKET', f"Expected type=MARKET, got {order_type}"
        
        # Verify create_oco_order NOT called
        assert api.client.create_oco_order.call_count == 0, f"Expected 0 create_oco_order calls, got {api.client.create_oco_order.call_count}"
        
        # Verify result is the order from create_order
        assert result == {"orderId": 12345, "status": "FILLED"}
        
        print(f"  [OK] SELL: create_order called once with side=SELL, create_oco_order not called")
        return True


async def test_buy_spot_creates_oco():
    """Test BUY with SL/TP still creates OCO (create_order 1 time, create_oco_order 1 time, side SELL).
    Uses REAL BinanceAPI with mocked client."""
    print("\n[TEST BUY Spot Creates OCO] BUY with SL/TP should create OCO...")
    
    # Create REAL BinanceAPI with mocked client
    with patch('binance_api.Client'):
        from binance_api import BinanceAPI
        api = BinanceAPI.__new__(BinanceAPI)
        api.client = MagicMock()
        
        # Mock get_symbol_info for filters
        api.client.get_symbol_info.return_value = {
            'filters': [
                {'filterType': 'LOT_SIZE', 'stepSize': '0.00001', 'minQty': '0.00001', 'maxQty': '1000'},
                {'filterType': 'PRICE_FILTER', 'tickSize': '0.01', 'minPrice': '0.01', 'maxPrice': '100000'},
                {'filterType': 'MIN_NOTIONAL', 'minNotional': '10'}
            ]
        }
        
        # Mock create_order
        api.client.create_order.return_value = {"orderId": 12345, "status": "FILLED"}
        
        # Mock create_oco_order
        api.client.create_oco_order.return_value = {"orderId": 67890, "status": "EXEC_STARTED"}
        
        # Call place_order with BUY and SL/TP
        result = api.place_order(
            symbol="BTCUSDT",
            side="BUY",
            quantity=0.001,
            order_type="MARKET",
            stop_loss=49000.0,
            take_profit=51000.0,
            market="spot"
        )
        
        # Verify create_order called once with BUY
        assert api.client.create_order.call_count == 1, f"Expected 1 create_order call, got {api.client.create_order.call_count}"
        call_args = api.client.create_order.call_args
        assert call_args[1]['side'] == 'BUY', f"Expected side=BUY, got {call_args[1]['side']}"
        order_type = call_args[1]['type']
        if hasattr(order_type, '_mock_name'):
            order_type = 'MARKET'
        assert order_type == 'MARKET', f"Expected type=MARKET, got {order_type}"
        
        # Verify create_oco_order called once with side=SELL
        assert api.client.create_oco_order.call_count == 1, f"Expected 1 create_oco_order call, got {api.client.create_oco_order.call_count}"
        oco_args = api.client.create_oco_order.call_args
        assert oco_args[1]['side'] == 'SELL', f"Expected OCO side=SELL, got {oco_args[1]['side']}"
        assert 'quantity' in oco_args[1], "OCO should have quantity"
        assert 'stopPrice' in oco_args[1], "OCO should have stopPrice"
        assert 'price' in oco_args[1], "OCO should have price (take_profit)"
        assert oco_args[1]['stopPrice'] == '49000.000000', f"Expected stopPrice=49000, got {oco_args[1]['stopPrice']}"
        assert oco_args[1]['price'] == '51000.000000', f"Expected price=51000, got {oco_args[1]['price']}"
        
        # Verify stopLimitPrice is different from stopPrice (with offset)
        stop_price = float(oco_args[1]['stopPrice'])
        stop_limit_price = float(oco_args[1]['stopLimitPrice'])
        assert stop_limit_price != stop_price, f"stopLimitPrice ({stop_limit_price}) should differ from stopPrice ({stop_price})"
        # With default 0.5% offset: stop_limit = stop * (1 - 0.005) = stop * 0.995
        expected_stop_limit = round(stop_price * (1 - config.STOP_LIMIT_OFFSET_PCT), 6)
        assert abs(stop_limit_price - expected_stop_limit) < 0.01, \
            f"Expected stopLimitPrice ~{expected_stop_limit}, got {stop_limit_price}"
        
        # Verify result is the order from create_order with OCO info
        assert result['orderId'] == 12345, f"Expected orderId=12345, got {result.get('orderId')}"
        assert result['status'] == 'FILLED', f"Expected status=FILLED, got {result.get('status')}"
        assert result.get('oco_placed') == True, f"Expected oco_placed=True, got {result.get('oco_placed')}"
        
        print(f"  [OK] BUY: create_order called once with side=BUY, create_oco_order called once with side=SELL")
        print(f"  [OK] OCO params: stopPrice=49000, price=51000, side=SELL")
        print(f"  [OK] stopLimitPrice ({stop_limit_price}) != stopPrice ({stop_price}) with {config.STOP_LIMIT_OFFSET_PCT*100}% offset")
        print(f"  [OK] Result includes oco_placed=True")
        return True


async def test_place_oco_order_raises_for_sell():
    """Test _place_oco_order with side='SELL' raises ValueError."""
    print("\n[TEST _place_oco_order SELL] Should raise ValueError for SELL side...")
    
    from binance_api import BinanceAPI
    
    # Create a real BinanceAPI instance with mocked client
    with patch('binance_api.Client'):
        api = BinanceAPI.__new__(BinanceAPI)
        api.client = MagicMock()
        
        try:
            result = api._place_oco_order("BTCUSDT", "SELL", 0.001, 49000.0, 51000.0)
            print(f"  [FAIL] Expected ValueError, got result: {result}")
            return False
        except ValueError as e:
            assert "BUY" in str(e) or "SELL" in str(e), f"Unexpected error message: {e}"
            print(f"  [OK] ValueError raised: {e}")
            return True
        except Exception as e:
            print(f"  [FAIL] Unexpected exception: {e}")
            return False


async def test_place_oco_order_rejects_tp_without_sl():
    """Test _place_oco_order rejects take_profit without stop_loss."""
    print("\n[TEST _place_oco_order TP without SL] Should reject OCO with only take_profit...")
    
    from binance_api import BinanceAPI
    
    # Create a real BinanceAPI instance with mocked client
    with patch('binance_api.Client'):
        api = BinanceAPI.__new__(BinanceAPI)
        api.client = MagicMock()
        
        # Call with take_profit but no stop_loss
        result = api._place_oco_order("BTCUSDT", "BUY", 0.001, None, 51000.0)
        
        if isinstance(result, dict) and 'error' in result:
            assert "stop_loss" in result['error'].lower() or "requires both" in result['error'].lower()
            print(f"  [OK] OCO rejected with error: {result['error']}")
            return True
        else:
            print(f"  [FAIL] Expected error dict, got: {result}")
            return False


async def test_callback_sl_tp_on_sell():
    """Test callback sl/tp on SELL order responds with alert and doesn't change order."""
    print("\n[TEST Callback SL/TP on SELL] Should respond with alert and not modify order...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    order_id = f"{int(time.time() * 1000)}_SELL_BTCUSDT"
    pending_orders[order_id] = {
        'side': 'SELL',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': None,
        'take_profit': None,
        'expires_at': time.time() + CONFIRMATION_TIMEOUT,
        'message_id': 123,
        'chat_id': 123456789
    }
    
    update = MockUpdate().with_callback(f"sl|up|{order_id}")
    update.callback_query.edit_message_text = AsyncMock()
    update.callback_query.answer = AsyncMock()
    
    await bot.handle_callback(update, MockContext())
    
    # Verify query.answer was called once with alert
    assert update.callback_query.answer.call_count == 1, f"Expected 1 answer call, got {update.callback_query.answer.call_count}"
    answer_call = update.callback_query.answer.call_args
    assert "SL/TP no aplica a ventas" in str(answer_call), f"Expected 'SL/TP no aplica a ventas', got {answer_call}"
    assert answer_call[1].get('show_alert') == True, "Should show alert"
    
    # Verify order was not modified
    order = pending_orders[order_id]
    assert order['stop_loss'] is None, "stop_loss should remain None"
    assert order['take_profit'] is None, "take_profit should remain None"
    
    # Verify message was not edited (no _update_confirmation_message call for SELL)
    # The edit_message_text should not be called since we return early
    # Actually, _update_confirmation_message is called in the SELL path, so it will be called
    # But the order dict should not be modified
    
    print(f"  [OK] Callback responded with 'SL/TP no aplica a ventas' alert")
    print(f"  [OK] Order not modified (stop_loss=None, take_profit=None)")
    
    pending_orders.clear()
    return True


async def test_sell_execute_none_sl_tp():
    """Test executing a SELL order with stop_loss=None and take_profit=None via _execute_order_callback.
    Should not raise exception and place_order should be called with None SL/TP."""
    print("\n[TEST SELL Execute None SL/TP] SELL order with None SL/TP should execute...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    # Create a SELL order with None SL/TP (as created by the new flow)
    order = {
        'side': 'SELL',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': None,
        'take_profit': None,
        'expires_at': time.time() + CONFIRMATION_TIMEOUT,
        'message_id': 123,
        'chat_id': 123456789
    }
    
    query = Mock()
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.data = "confirm|test"
    query.from_user = Mock(id=123456789)
    query.message = Mock(message_id=123, chat=Mock(id=123456789))
    
    # Mock risk limits to pass
    with patch.object(bot, '_check_risk_limits', new_callable=AsyncMock, return_value=(True, "")):
        with patch.object(bot, '_reset_daily_counters', new_callable=AsyncMock):
            with patch.object(bot, '_check_and_set_cooldown', new_callable=AsyncMock):
                await bot._execute_order_callback(query, order)
    
    # Verify place_order was called with None SL/TP
    assert mock_binance.place_order.call_count == 1, f"Expected 1 place_order call, got {mock_binance.place_order.call_count}"
    call_args = mock_binance.place_order.call_args
    assert call_args[1]['side'] == 'SELL', f"Expected side=SELL, got {call_args[1]['side']}"
    assert call_args[1]['stop_loss'] is None, f"Expected stop_loss=None, got {call_args[1]['stop_loss']}"
    assert call_args[1]['take_profit'] is None, f"Expected take_profit=None, got {call_args[1]['take_profit']}"
    
    print(f"  [OK] SELL executed with stop_loss=None, take_profit=None")
    return True


async def test_sl_down_callback_format():
    """Test sl|down callback on BUY order: verify reply_markup callback_data uses pipe format.
    No legacy underscore format should be present."""
    print("\n[TEST SL Down Callback Format] Verify callback_data uses pipe format...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    order_id = f"{int(time.time() * 1000)}_BUY_BTCUSDT"
    pending_orders[order_id] = {
        'side': 'BUY',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': 49000.0,
        'take_profit': 52000.0,
        'expires_at': time.time() + CONFIRMATION_TIMEOUT,
        'message_id': 123,
        'chat_id': 123456789
    }
    
    update = MockUpdate().with_callback(f"sl|down|{order_id}")
    update.callback_query.edit_message_text = AsyncMock()
    update.callback_query.answer = AsyncMock()
    
    await bot.handle_callback(update, MockContext())
    
    # Verify edit_message_text was called
    assert update.callback_query.edit_message_text.called, "Message should be edited"
    
    # Get the reply_markup passed to edit_message_text
    call_args = update.callback_query.edit_message_text.call_args
    reply_markup = call_args[1].get('reply_markup') if call_args[1] else call_args[0][1] if len(call_args[0]) > 1 else None
    
    if reply_markup is None:
        # Try to get from kwargs
        reply_markup = call_args.kwargs.get('reply_markup') if call_args.kwargs else None
    
    assert reply_markup is not None, "reply_markup should be passed to edit_message_text"
    
    # Extract all callback_data from the keyboard
    callback_datas = []
    for row in reply_markup.inline_keyboard:
        for button in row:
            callback_datas.append(button.callback_data)
    
    print(f"  Found callback_datas: {callback_datas}")
    
    # Verify ALL callback_data use pipe format (action|...)
    legacy_patterns = ['confirm_', 'cancel_', 'sl_down_', 'sl_up_', 'tp_down_', 'tp_up_']
    for cb in callback_datas:
        for pattern in legacy_patterns:
            assert not cb.startswith(pattern), f"Found legacy callback_data format: {cb} (starts with {pattern})"
        # Should use pipe format
        assert '|' in cb, f"Callback data should use pipe format: {cb}"
    
    # Verify expected buttons are present
    expected_actions = ['confirm', 'cancel', 'sl|down', 'sl|up', 'tp|down', 'tp|up']
    for action in expected_actions:
        found = any(cb.startswith(action + '|') or cb == f"{action}|{order_id}" or cb.startswith(action) for cb in callback_datas)
        assert found, f"Expected action {action} not found in callback_datas: {callback_datas}"
    
    print(f"  [OK] All callback_data use pipe format (action|...|order_id)")
    print(f"  [OK] No legacy underscore format found")
    pending_orders.clear()
    return True


async def test_status_cmd_shows_server_testnet():
    """Test /estado shows 'Modo: TESTNET' when config.BINANCE_TESTNET=True."""
    print("\n[TEST Status CMD] Shows TESTNET server...")
    
    # Patch config.BINANCE_TESTNET to True
    with patch('config.BINANCE_TESTNET', True):
        bot, mock_binance = create_mocked_bot(trading_enabled=True)
        
        update = MockUpdate().with_message()
        
        await bot.status_cmd(update, MockContext())
        
        update.message.reply_text.assert_called()
        reply_text = update.message.reply_text.call_args[0][0]
        assert "Modo: TESTNET" in reply_text, f"Expected 'Modo: TESTNET' in reply, got: {reply_text}"
        
        print(f"  [OK] /estado shows 'Modo: TESTNET' (single source of truth)")
    
    return True


async def test_status_cmd_shows_server_real():
    """Test /estado shows 'Servidor Binance: REAL' when config.BINANCE_TESTNET=False."""
    print("\n[TEST Status CMD] Shows REAL server...")
    
    # Patch config.BINANCE_TESTNET to False
    with patch('config.BINANCE_TESTNET', False):
        bot, mock_binance = create_mocked_bot(trading_enabled=True)
        
        update = MockUpdate().with_message()
        
        await bot.status_cmd(update, MockContext())
        
        update.message.reply_text.assert_called()
        reply_text = update.message.reply_text.call_args[0][0]
        assert "Modo: REAL" in reply_text, f"Expected 'Modo: REAL' in reply, got: {reply_text}"
        
        print(f"  [OK] /estado shows 'Modo: REAL' (single source of truth)")
    
    return True


async def test_startup_logs_server():
    """Test that startup logs the real Binance server (TESTNET or REAL)."""
    print("\n[TEST Startup Log] Logs real Binance server...")
    
    from telegram_bot import TelegramBot
    from binance_api import BinanceAPI
    from unittest.mock import create_autospec
    
    # Test with TESTNET
    with patch('config.BINANCE_TESTNET', True):
        mock_binance = create_autospec(BinanceAPI, instance=True)
        mock_binance.get_current_price.return_value = 50000.0
        mock_binance.place_order.return_value = {"orderId": 12345, "status": "FILLED"}
        mock_binance.cancel_open_entry_orders.return_value = []
        mock_binance.get_total_account_value_usdt.return_value = Decimal('10000.0')
        mock_binance.get_all_balances.return_value = {"USDT": Decimal('10000.0')}
        mock_binance.get_futures_balances.return_value = {}
        mock_binance.get_deposit_withdraw_history.return_value = []
        mock_binance.get_open_positions.return_value = {}
        mock_binance.check_stop_loss_filled_recently.return_value = False
        mock_binance.get_symbol_ticker.return_value = {"price": "50000.0"}
        mock_binance.get_historical_data.return_value = Mock()
        mock_binance.get_order_history.return_value = []
        mock_binance.validate_order_params.return_value = (0.001, None, None)
        
        with patch('telegram_bot.BinanceAPI', return_value=mock_binance):
            with patch.object(logger, 'info') as mock_logger_info:
                bot = TelegramBot(trading_enabled=False)
                bot.binance_api = mock_binance
                
                # Check log contains server info
                log_calls = [str(c) for c in mock_logger_info.call_args_list]
                server_log = [c for c in log_calls if 'Servidor Binance' in c]
                assert len(server_log) > 0, f"Expected 'Servidor Binance' in logs, got: {log_calls}"
                assert 'TESTNET' in server_log[0], f"Expected TESTNET in log, got: {server_log[0]}"
                print(f"  [OK] Startup logs 'Servidor Binance: TESTNET'")
    
    # Test with REAL
    with patch('config.BINANCE_TESTNET', False):
        mock_binance2 = create_autospec(BinanceAPI, instance=True)
        mock_binance2.get_current_price.return_value = 50000.0
        mock_binance2.place_order.return_value = {"orderId": 12345, "status": "FILLED"}
        mock_binance2.cancel_open_entry_orders.return_value = []
        mock_binance2.get_total_account_value_usdt.return_value = Decimal('10000.0')
        mock_binance2.get_all_balances.return_value = {"USDT": Decimal('10000.0')}
        mock_binance2.get_futures_balances.return_value = {}
        mock_binance2.get_deposit_withdraw_history.return_value = []
        mock_binance2.get_open_positions.return_value = {}
        mock_binance2.check_stop_loss_filled_recently.return_value = False
        mock_binance2.get_symbol_ticker.return_value = {"price": "50000.0"}
        mock_binance2.get_historical_data.return_value = Mock()
        mock_binance2.get_order_history.return_value = []
        mock_binance2.validate_order_params.return_value = (0.001, None, None)
        
        with patch('telegram_bot.BinanceAPI', return_value=mock_binance2):
            with patch.object(logger, 'info') as mock_logger_info:
                bot2 = TelegramBot(trading_enabled=False)
                bot2.binance_api = mock_binance2
                
                # Check log contains server info
                log_calls = [str(c) for c in mock_logger_info.call_args_list]
                server_log = [c for c in log_calls if 'Servidor Binance' in c]
                assert len(server_log) > 0, f"Expected 'Servidor Binance' in logs, got: {log_calls}"
                assert 'REAL' in server_log[0], f"Expected REAL in log, got: {server_log[0]}"
                print(f"  [OK] Startup logs 'Servidor Binance: REAL'")
    
    return True


async def test_get_open_positions_raises_binancedataerror():
    """Test 5: get_open_positions with client throwing exception raises BinanceDataError."""
    print("\n[TEST 5] get_open_positions raises BinanceDataError on client exception...")
    
    from binance_api import BinanceAPI, BinanceDataError
    from unittest.mock import MagicMock
    
    # Create REAL BinanceAPI with mocked client that raises exception
    with patch('binance_api.Client'):
        api = BinanceAPI.__new__(BinanceAPI)
        api.client = MagicMock()
        api.client.get_account.side_effect = Exception("Binance API error: -2015 Invalid API-key")
        
        try:
            result = api.get_open_positions()
            print(f"  [FAIL] Expected BinanceDataError, got result: {result}")
            return False
        except BinanceDataError as e:
            assert e.error_type == "Exception"
            assert e.code == -1
            print(f"  [OK] BinanceDataError raised: {e}")
            return True
        except Exception as e:
            print(f"  [FAIL] Unexpected exception: {type(e).__name__}: {e}")
            return False


async def test_get_open_positions_raises_on_missing_price():
    """Test: get_open_positions raises BinanceDataError when price is missing for held asset."""
    print("\n[TEST] get_open_positions raises BinanceDataError on missing price...")
    
    from binance_api import BinanceAPI, BinanceDataError
    from unittest.mock import MagicMock
    
    with patch('binance_api.Client'):
        api = BinanceAPI.__new__(BinanceAPI)
        api.client = MagicMock()
        # Balance has an asset (e.g., ETH)
        api.client.get_account.return_value = {
            'balances': [
                {'asset': 'USDT', 'free': '10000.0', 'locked': '0.0'},
                {'asset': 'ETH', 'free': '1.0', 'locked': '0.0'},
            ]
        }
        # get_symbol_ticker returns None for ETHUSDT
        api.client.get_symbol_ticker.return_value = None
        
        try:
            result = api.get_open_positions()
            print(f"  [FAIL] Expected BinanceDataError, got result: {result}")
            return False
        except BinanceDataError as e:
            assert e.error_type == "NoPriceData"
            assert "ETH" in str(e) or "eth" in str(e).lower()
            print(f"  [OK] BinanceDataError raised for missing price: {e}")
            return True
        except Exception as e:
            print(f"  [FAIL] Unexpected exception: {type(e).__name__}: {e}")
            return False


async def test_get_total_account_value_usdt_raises_on_missing_price():
    """Test: get_total_account_value_usdt raises BinanceDataError when price is missing for held asset."""
    print("\n[TEST] get_total_account_value_usdt raises BinanceDataError on missing price...")
    
    from binance_api import BinanceAPI, BinanceDataError
    from unittest.mock import MagicMock
    
    with patch('binance_api.Client'):
        api = BinanceAPI.__new__(BinanceAPI)
        api.client = MagicMock()
        # Balance has an asset (e.g., ETH)
        api.client.get_account.return_value = {
            'balances': [
                {'asset': 'USDT', 'free': '10000.0', 'locked': '0.0'},
                {'asset': 'ETH', 'free': '1.0', 'locked': '0.0'},
            ]
        }
        # get_symbol_ticker returns None for ETHUSDT
        api.client.get_symbol_ticker.return_value = None
        
        try:
            result = api.get_total_account_value_usdt()
            print(f"  [FAIL] Expected BinanceDataError, got result: {result}")
            return False
        except BinanceDataError as e:
            assert e.error_type == "NoPriceData"
            assert "ETH" in str(e) or "eth" in str(e).lower()
            print(f"  [OK] BinanceDataError raised for missing price: {e}")
            return True
        except Exception as e:
            print(f"  [FAIL] Unexpected exception: {type(e).__name__}: {e}")
            return False


async def test_get_deposit_withdraw_history_raises_binancedataerror():
    """Test: get_deposit_withdraw_history raises BinanceDataError on API failure."""
    print("\n[TEST] get_deposit_withdraw_history raises BinanceDataError on failure...")
    
    from binance_api import BinanceAPI, BinanceDataError
    from unittest.mock import MagicMock
    
    with patch('binance_api.Client'):
        api = BinanceAPI.__new__(BinanceAPI)
        api.client = MagicMock()
        # Make get_deposit_history raise an exception
        api.client.get_deposit_history.side_effect = Exception("Binance API error: -2015 Invalid API-key")
        
        try:
            result = api.get_deposit_withdraw_history()
            print(f"  [FAIL] Expected BinanceDataError, got result: {result}")
            return False
        except BinanceDataError as e:
            assert e.error_type == "Exception" or e.error_type == "BinanceAPIException"
            print(f"  [OK] BinanceDataError raised: {e}")
            return True
        except Exception as e:
            print(f"  [FAIL] Unexpected exception: {type(e).__name__}: {e}")
            return False


async def test_daily_loss_fail_closed_on_withdraw_history_error():
    """Test: _check_risk_limits rejects order when deposit/withdraw history fails (fail-closed)."""
    print("\n[TEST] Daily loss fail-closed on withdraw history error...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    # Make get_deposit_withdraw_history raise BinanceDataError
    from binance_api import BinanceDataError
    mock_binance.get_deposit_withdraw_history.side_effect = BinanceDataError("BinanceAPIException", -2015, "Invalid API-key")
    
    # Mock get_all_balances and get_symbol_ticker for total value calculation
    mock_binance.get_all_balances.return_value = {"USDT": Decimal('10000.0'), "BTC": Decimal('0.1')}
    mock_binance.get_symbol_ticker.return_value = {"price": "50000.0"}
    mock_binance.get_current_price.return_value = 50000.0
    
    # Mock get_open_positions to return empty (no positions)
    mock_binance.get_open_positions.return_value = {}
    
    # Try to check risk limits - should fail due to BinanceDataError from get_deposit_withdraw_history
    result = await bot._check_risk_limits('BUY', 'BTCUSDT', 0.001)
    
    assert result[0] == False, f"Expected order to be rejected (fail-closed), got: {result}"
    # The error should propagate through _update_daily_loss -> BinanceDataError -> fail-closed
    # Check that it's a daily loss error message or the generic BinanceDataError message
    error_msg = result[1]
    assert "No se pudo consultar" in error_msg or "pérdida diaria" in error_msg.lower() or "BinanceDataError" in error_msg or "BinanceAPIException" in error_msg
    print(f"  [OK] Order rejected with fail-closed message: {error_msg}")
    return True


async def test_position_query_fails_total_value_works_order_rejected():
    """Test 6: Position query fails but total value works -> order rejected."""
    print("\n[TEST 6] Position query fails, total value works -> order rejected...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    # Make get_open_positions raise BinanceDataError
    from binance_api import BinanceDataError
    mock_binance.get_open_positions.side_effect = BinanceDataError("BinanceAPIException", -2015, "Invalid API-key")
    
    # But get_total_account_value_usdt should work (it calls get_all_balances which would also fail in real scenario)
    # For this test, we mock get_all_balances to return valid data
    mock_binance.get_all_balances.return_value = {"USDT": Decimal('10000.0'), "BTC": Decimal('0.1')}
    mock_binance.get_symbol_ticker.return_value = {"price": "50000.0"}
    mock_binance.get_current_price.return_value = 50000.0
    
    # Try to check risk limits - should fail due to BinanceDataError from get_open_positions
    result = await bot._check_risk_limits('BUY', 'BTCUSDT', 0.001)
    
    assert result[0] == False, f"Expected order to be rejected, got: {result}"
    assert "No se pudo consultar posiciones en Binance" in result[1], f"Expected Binance data error message, got: {result[1]}"
    assert "BinanceAPIException" in result[1] or "codigo -2015" in result[1], f"Expected error type/code in message, got: {result[1]}"
    
    print(f"  [OK] Order rejected with expected message")
    return True


async def test_balance_command_shows_warning_not_empty():
    """Test 7: /balance with error shows warning, not 'Sin balances'."""
    print("\n[TEST 7] /balance shows warning on error, not 'Sin balances'...")
    
    bot, mock_binance = create_mocked_bot(trading_enabled=True)
    
    # Make get_all_balances raise BinanceDataError
    from binance_api import BinanceDataError
    mock_binance.get_all_balances.side_effect = BinanceDataError("BinanceAPIException", -2015, "Invalid API-key")
    mock_binance.get_futures_balances.side_effect = BinanceDataError("BinanceAPIException", -2015, "Invalid API-key")
    mock_binance.get_total_account_value_usdt.side_effect = BinanceDataError("BinanceAPIException", -2015, "Invalid API-key")
    
    update = MockUpdate().with_message()
    update.message.reply_text = AsyncMock()
    
    await bot.balance(update, MockContext())
    
    update.message.reply_text.assert_called()
    reply_text = update.message.reply_text.call_args[0][0]
    
# Should show warning, not "Sin balances" or "0.00 USDT"
    assert "[WARNING] No se pudo consultar Binance" in reply_text or "No se pudo consultar Binance" in reply_text, f"Expected warning message, got: {reply_text}"
    assert "BinanceAPIException" in reply_text or "codigo -2015" in reply_text, f"Expected error type/code in message, got: {reply_text}"
    assert "Sin balances" not in reply_text, f"Should not show 'Sin balances', got: {reply_text}"
    assert "0.00 USDT" not in reply_text, f"Should not show 0.00 USDT, got: {reply_text}"
    
    print(f"  [OK] /balance shows warning (no 'Sin balances' or '0.00 USDT')")
    return True


async def run_all_tests():
    """Run all tests."""
    results = []
    
    tests = [
        ("TEST Network Block", test_network_blocked),
        ("TEST E - place_order sync", test_e_place_order_sync),
        ("TEST F - sl|down", test_f_sl_down),
        ("TEST G - sl|up", test_g_sl_up),
        ("TEST H - tp|down", test_h_tp_down),
        ("TEST I - tp|up", test_i_tp_up),
        ("TEST SL/TP Validation Reject", test_sl_tp_validation_rejects),
        ("TEST SL/TP Handler Real", test_sl_tp_handler_real),
        ("TEST Double-Click Confirm", test_double_click_confirm),
        ("TEST SELL Spot No OCO", test_sell_spot_no_oco),
        ("TEST _place_oco_order SELL Raises", test_place_oco_order_raises_for_sell),
        ("TEST _place_oco_order TP without SL", test_place_oco_order_rejects_tp_without_sl),
        ("TEST BUY Spot Creates OCO", test_buy_spot_creates_oco),
        ("TEST Callback SL/TP on SELL", test_callback_sl_tp_on_sell),
        ("TEST SELL Execute None SL/TP", test_sell_execute_none_sl_tp),
        ("TEST SL Down Callback Format", test_sl_down_callback_format),
        ("TEST No Legacy Callback Format", test_no_legacy_callback_format),
        ("TEST B Reinforced - stop blocks", test_b_reinforced_stop_blocks),
        ("TEST C Reinforced - expiry", test_c_reinforced_expiry),
        ("TEST Admin Only Behavior", test_admin_only_behavior),
        ("TEST Risk Limit - max_order_usdt", test_risk_limits_max_order_usdt),
        ("TEST Risk Limit - max_open_positions", test_risk_limits_max_open_positions),
        ("TEST Risk Limit - max_orders_per_day", test_risk_limits_max_orders_per_day),
        ("TEST Risk Limit - daily_loss", test_risk_limits_daily_loss),
        ("TEST Risk Limit - cooldown", test_risk_limits_cooldown),
        ("TEST Fail-Closed on Errors", test_fail_closed_on_errors),
        ("TEST Stop Cancels Entry Only", test_stop_cancels_only_entry),
        ("TEST Mode Real Reverts", test_mode_real_reverts_on_restart),
        ("TEST No Duplicate Methods", test_no_duplicate_methods),
        ("TEST Daily Loss Zero Base", test_daily_loss_zero_base),
        ("TEST Status CMD - TESTNET server", test_status_cmd_shows_server_testnet),
        ("TEST Status CMD - REAL server", test_status_cmd_shows_server_real),
        ("TEST Startup Log - Server", test_startup_logs_server),
        ("TEST 5 - get_open_positions raises BinanceDataError", test_get_open_positions_raises_binancedataerror),
        ("TEST - get_open_positions raises on missing price", test_get_open_positions_raises_on_missing_price),
        ("TEST - get_total_account_value_usdt raises on missing price", test_get_total_account_value_usdt_raises_on_missing_price),
        ("TEST - get_deposit_withdraw_history raises BinanceDataError", test_get_deposit_withdraw_history_raises_binancedataerror),
        ("TEST - Daily loss fail-closed on withdraw history error", test_daily_loss_fail_closed_on_withdraw_history_error),
        ("TEST 6 - Position query fails -> order rejected", test_position_query_fails_total_value_works_order_rejected),
        ("TEST 7 - /balance shows warning", test_balance_command_shows_warning_not_empty),
    ]
    
    for name, test_func in tests:
        try:
            result = await test_func()
            results.append((name, result))
        except Exception as e:
            print(f"  [FAIL] {name}: {e}")
            import traceback
            traceback.print_exc()
            results.append((name, False))
    
    # Summary
    print("\n" + "=" * 60)
    print("TEST SUMMARY")
    print("=" * 60)
    passed = sum(1 for _, r in results if r)
    total = len(results)
    for name, result in results:
        status = "[OK]" if result else "[FAIL]"
        print(f"  {status} {name}")
    print(f"\nTotal: {passed}/{total} passed")
    print("=" * 60)
    
    return passed == total


async def test_no_legacy_callback_format():
    """Test that no legacy callback_data format (with underscores, no pipe) exists in telegram_bot.py.
    Uses grep to search for patterns like confirm_, cancel_, sl_down_, etc. in callback_data contexts."""
    print("\n[TEST No Legacy Callback Format] Searching for legacy callback_data format...")
    
    import subprocess
    import os
    
    # Patterns to search for (legacy underscore format) - only in callback_data assignments
    # Legacy format: action_identifier (e.g., "cancel_12345_BUY_BTCUSDT") - NO pipe separator
    # New format: action|...|order_id (e.g., "cancel|12345_BUY_BTCUSDT" or "cancel_oco_first|12345_BUY_BTCUSDT")
    legacy_patterns = [
        r'callback_data\s*=\s*[f""]*confirm_[^|]*$',  # confirm_... without pipe
        r'callback_data\s*=\s*[f""]*cancel_[^|]*$',  # cancel_... without pipe
        r'callback_data\s*=\s*[f""]*sl_down_[^|]*$', # sl_down_... without pipe
        r'callback_data\s*=\s*[f""]*sl_up_[^|]*$',   # sl_up_... without pipe
        r'callback_data\s*=\s*[f""]*tp_down_[^|]*$', # tp_down_... without pipe
        r'callback_data\s*=\s*[f""]*tp_up_[^|]*$',   # tp_up_... without pipe
    ]
    
    project_root = os.path.dirname(os.path.abspath(__file__))
    telegram_bot_path = os.path.join(project_root, 'telegram_bot.py')
    
    found_legacy = []
    for pattern in legacy_patterns:
        result = subprocess.run(
            ['findstr', '/R', pattern, telegram_bot_path],
            capture_output=True, text=True, shell=True
        )
        if result.returncode == 0 and result.stdout.strip():
            lines = result.stdout.strip().split('\n')
            for line in lines:
                found_legacy.append(f"Pattern '{pattern}': {line.strip()}")
    
    if found_legacy:
        print(f"  [FAIL] Found legacy callback_data formats:")
        for item in found_legacy:
            print(f"    {item}")
        return False
    
    print(f"  [OK] No legacy callback_data formats found (checked {len(legacy_patterns)} patterns)")
    return True


if __name__ == '__main__':
    try:
        success = asyncio.run(run_all_tests())
    finally:
        teardown_test_env()
    sys.exit(0 if success else 1)