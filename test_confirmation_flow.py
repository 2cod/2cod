#!/usr/bin/env python3
"""
Mock tests for order confirmation flow.
Tests the four critical scenarios:
(a) Double-click Confirm executes place_order once
(b) /stop between confirmation and execution blocks place_order
(c) Confirming after expiry doesn't call place_order
(d) Valid confirmation from start to finish calls place_order once
"""

# MUST be first import - sets up test environment before any project imports
from test_helpers import setup_test_env, teardown_test_env
setup_test_env()

import os
import sys
import asyncio
import time
from pathlib import Path
from unittest.mock import Mock, patch, AsyncMock, MagicMock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Import config and patch it
import config
from test_helpers import patch_config_settings
patch_config_settings()

# Now import modules that depend on config
from binance_api import BinanceAPI
from telegram_bot import TelegramBot, pending_orders, CONFIRMATION_TIMEOUT
import config


class MockUpdate:
    def __init__(self, user_id=123456789):
        self.effective_user = Mock(id=user_id)
        self.effective_chat = Mock(id=user_id)
        self.message = Mock()
        self.message.reply_text = AsyncMock()
        self.message.edit_text = AsyncMock()
        self.callback_query = Mock()
        self.callback_query.answer = AsyncMock()
        self.callback_query.edit_message_text = AsyncMock()
        self.callback_query.data = ""
        self.callback_query.from_user = Mock(id=user_id)


class MockContext:
    def __init__(self):
        self.args = []


def create_bot(trading_enabled=True):
    """Create a bot instance with mocked BinanceAPI."""
    # Clean up state file to avoid interference between tests (use temp path)
    state_file = Path(config.STATE_FILE)
    if state_file.exists():
        state_file.unlink()
    
    with patch('telegram_bot.BinanceAPI') as mock_binance_class:
        mock_binance = Mock()
        mock_binance_class.return_value = mock_binance
        
        # Configure mock BinanceAPI - all methods are synchronous
        mock_binance.get_current_price.return_value = 50000.0
        mock_binance.place_order = Mock(return_value={"orderId": 12345, "status": "FILLED"})
        mock_binance.cancel_open_entry_orders.return_value = []
        mock_binance.get_total_account_value_usdt.return_value = 10000.0
        mock_binance.get_all_balances.return_value = {"USDT": 10000.0}
        mock_binance.get_futures_balances.return_value = {}
        mock_binance.get_deposit_withdraw_history.return_value = []
        mock_binance.get_open_positions.return_value = {}
        mock_binance.check_stop_loss_filled_recently.return_value = False
        mock_binance.get_symbol_ticker.return_value = {"price": "50000.0"}
        mock_binance.get_all_balances.return_value = {"USDT": 10000.0}
        mock_binance.get_futures_balances.return_value = {}
        mock_binance.get_deposit_withdraw_history.return_value = []
        mock_binance.get_open_positions.return_value = {}
        mock_binance.check_stop_loss_filled_recently.return_value = False
        mock_binance.get_historical_data.return_value = Mock()
        mock_binance.get_order_history.return_value = []
        
        bot = TelegramBot(trading_enabled=trading_enabled)
        bot.binance_api = mock_binance
        # Force trading enabled for tests
        bot.trading_enabled = True
        return bot, mock_binance


async def test_a_double_click_confirm():
    """Test (a): Double-click Confirm executes place_order only once."""
    print("\n[TEST A] Double-click Confirm executes place_order once...")
    
    bot, mock_binance = create_bot(trading_enabled=True)
    
    # Create a pending order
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
    
    # Create mock query
    query = Mock()
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.data = f"confirm|{order_id}"
    query.from_user = Mock(id=123456789)
    query.message = Mock(message_id=123, chat=Mock(id=123456789))
    
    # Simulate double-click: call handle_callback twice rapidly
    update1 = MockUpdate()
    update1.callback_query = query
    context = MockContext()
    
    update2 = MockUpdate()
    update2.callback_query = query
    context2 = MockContext()
    
    # First click
    await bot.handle_callback(update1, MockContext())
    print(f"After first click, place_order call_count: {mock_binance.place_order.call_count}")
    print(f"  pending_orders after first click: {list(pending_orders.keys())}")
    # Second click (immediate)
    await bot.handle_callback(update2, MockContext())
    print(f"After second click, place_order call_count: {mock_binance.place_order.call_count}")
    print(f"  pending_orders after second click: {list(pending_orders.keys())}")
    
    # Check place_order was called only once
    call_count = mock_binance.place_order.call_count
    assert call_count == 1, f"Expected 1 call, got {call_count}"
    print(f"  [OK] place_order called {call_count} time(s)")
    
    # Clean up
    pending_orders.clear()
    return True


async def test_b_stop_between_confirm_and_execution():
    """Test (b): /stop between confirmation and execution blocks place_order."""
    print("\n[TEST B] /stop between confirmation and execution blocks place_order...")
    
    bot, mock_binance = create_bot(trading_enabled=True)
    
    # Create a pending order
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
    
    # Create mock query
    query = Mock()
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.data = f"confirm|{order_id}"
    query.from_user = Mock(id=123456789)
    query.message = Mock(message_id=123, chat=Mock(id=123456789))
    
    # Create update
    update = MockUpdate()
    update.callback_query = Mock()
    update.callback_query.answer = AsyncMock()
    update.callback_query.edit_message_text = AsyncMock()
    update.callback_query.data = f"confirm|{order_id}"
    update.callback_query.from_user = Mock(id=123456789)
    update.callback_query.message = Mock(message_id=123, chat=Mock(id=123456789))
    
    # Patch _execute_order_callback to simulate /stop between re-validation and place_order
    original_execute = bot._execute_order_callback
    
    async def patched_execute(query, order):
        # Simulate /stop being called between re-validation and place_order
        bot.trading_enabled = False
        # Continue with original execution
        return await original_execute(query, order)
    
    bot._execute_order_callback = patched_execute
    
    try:
        update = MockUpdate()
        update.callback_query = Mock()
        update.callback_query.answer = AsyncMock()
        update.callback_query.edit_message_text = AsyncMock()
        update.callback_query.data = f"confirm|{order_id}"
        update.callback_query.from_user = Mock(id=123456789)
        update.callback_query.message = Mock(message_id=123, chat=Mock(id=123456789))
        
        await bot.handle_callback(update, MockContext())
        
        # Check place_order was NOT called (trading disabled)
        call_count = mock_binance.place_order.call_count
        assert call_count == 0, f"Expected 0 calls, got {call_count}"
        print(f"  [OK] place_order called {call_count} time(s) (blocked by /stop)")
        
    finally:
        bot._execute_order_callback = original_execute
    
    pending_orders.clear()
    return True


async def test_c_confirm_after_expiry():
    """Test (c): Confirming after expiry doesn't call place_order."""
    print("\n[TEST C] Confirming after expiry doesn't call place_order...")
    
    bot, mock_binance = create_bot(trading_enabled=True)
    
    # Create an EXPIRED pending order
    order_id = f"{int(time.time() * 1000)}_BUY_BTCUSDT"
    pending_orders[order_id] = {
        'side': 'BUY',
        'symbol': 'BTCUSDT',
        'quantity': 0.001,
        'current_price': 50000.0,
        'estimated_cost': 50.0,
        'stop_loss': 49000.0,
        'take_profit': 52000.0,
        'expires_at': time.time() - 10,  # Expired 10 seconds ago
        'message_id': 123,
        'chat_id': 123456789
    }
    
    query = Mock()
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.data = f"confirm|{order_id}"
    query.from_user = Mock(id=123456789)
    query.message = Mock(message_id=123, chat=Mock(id=123456789))
    
    update = MockUpdate()
    update.callback_query = Mock()
    update.callback_query.answer = AsyncMock()
    update.callback_query.edit_message_text = AsyncMock()
    update.callback_query.data = f"confirm|{order_id}"
    update.callback_query.from_user = Mock(id=123456789)
    update.callback_query.message = Mock(message_id=123, chat=Mock(id=123456789))
    
    await bot.handle_callback(update, MockContext())
    
    # Check place_order was NOT called
    call_count = mock_binance.place_order.call_count
    assert call_count == 0, f"Expected 0 calls, got {call_count}"
    print(f"  [OK] place_order called {call_count} time(s) (expired order rejected)")
    
    pending_orders.clear()
    return True


async def test_d_valid_confirmation_flow():
    """Test (d): Valid confirmation from start to finish calls place_order once."""
    print("\n[TEST D] Valid confirmation from start to finish...")
    
    bot, mock_binance = create_bot(trading_enabled=True)
    
    # Create a valid pending order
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
    
    update = MockUpdate()
    update.callback_query = Mock()
    update.callback_query.answer = AsyncMock()
    update.callback_query.edit_message_text = AsyncMock()
    update.callback_query.data = f"confirm|{order_id}"
    update.callback_query.from_user = Mock(id=123456789)
    update.callback_query.message = Mock(message_id=123, chat=Mock(id=123456789))
    
    await bot.handle_callback(update, MockContext())
    
    # Check place_order was called exactly once
    call_count = mock_binance.place_order.call_count
    assert call_count == 1, f"Expected 1 call, got {call_count}"
    print(f"  [OK] place_order called {call_count} time(s) (valid flow)")
    
    # Verify order was removed from pending_orders
    assert order_id not in pending_orders, "Order should be removed after execution"
    print(f"  [OK] Order removed from pending_orders")
    
    pending_orders.clear()
    return True


async def run_all_tests():
    """Run all four tests."""
    print("=" * 60)
    print("MOCK TESTS FOR ORDER CONFIRMATION FLOW")
    print("=" * 60)
    
    results = []
    
    try:
        results.append(await test_a_double_click_confirm())
    except Exception as e:
        print(f"  [FAIL] {e}")
        import traceback
        traceback.print_exc()
        results.append(False)
    
    try:
        results.append(await test_b_stop_between_confirm_and_execution())
    except Exception as e:
        print(f"  [FAIL] {e}")
        import traceback
        traceback.print_exc()
        results.append(False)
    
    try:
        results.append(await test_c_confirm_after_expiry())
    except Exception as e:
        print(f"  [FAIL] {e}")
        import traceback
        traceback.print_exc()
        results.append(False)
    
    try:
        results.append(await test_d_valid_confirmation_flow())
    except Exception as e:
        print(f"  [FAIL] {e}")
        import traceback
        traceback.print_exc()
        results.append(False)
    
    print("\n" + "=" * 60)
    if all(results):
        print("ALL TESTS PASSED [OK]")
        print("=" * 60)
        return 0
    else:
        print(f"SOME TESTS FAILED: {results.count(True)}/4 passed")
        print("=" * 60)
        return 1


if __name__ == '__main__':
    try:
        sys.exit(asyncio.run(run_all_tests()))
    finally:
        from test_helpers import teardown_test_env
        teardown_test_env()