#!/usr/bin/env python3
"""
Tests for BinanceAPI class - locked balance handling and duplicate detection.
Run with: python test_binance_api.py
"""

# MUST be first import - sets up test environment before any project imports
from test_helpers import setup_test_env
setup_test_env()

import os
import sys
import ast
import unittest
from unittest.mock import Mock, patch, MagicMock
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Import config and patch it
import config
from test_helpers import patch_config_settings
patch_config_settings()

print("=" * 60)
print("BINANCE API TESTS")
print("=" * 60)


class TestBinanceAPILockedBalances(unittest.TestCase):
    """Tests for locked balance handling in get_all_balances, get_open_positions, get_total_account_value_usdt"""

    def setUp(self):
        """Set up mock BinanceAPI with mocked client"""
        from binance_api import BinanceAPI
        self.api = BinanceAPI.__new__(BinanceAPI)
        self.api.client = Mock()

    def test_get_all_balances_includes_locked(self):
        """get_all_balances should return free + locked balances"""
        # Mock account info with locked balance
        self.api.client.get_account.return_value = {
            'balances': [
                {'asset': 'BTC', 'free': '0.0', 'locked': '0.01'},
                {'asset': 'USDT', 'free': '100.0', 'locked': '0.0'},
                {'asset': 'ETH', 'free': '0.5', 'locked': '0.5'},
                {'asset': 'BNB', 'free': '0.0', 'locked': '0.0'},
            ]
        }

        balances = self.api.get_all_balances()

        # BTC: 0.0 + 0.01 = 0.01 (should be included)
        self.assertEqual(balances['BTC'], Decimal('0.01'))
        # USDT: 100.0 + 0.0 = 100.0
        self.assertEqual(balances['USDT'], Decimal('100.0'))
        # ETH: 0.5 + 0.5 = 1.0
        self.assertEqual(balances['ETH'], Decimal('1.0'))
        # BNB: 0.0 + 0.0 = 0.0 (should NOT be included)
        self.assertNotIn('BNB', balances)

    def test_get_open_positions_includes_locked_position(self):
        """get_open_positions should count positions with only locked balance"""
        from binance_api import BinanceAPI

        # Mock get_all_balances to return total balances (free + locked)
        with patch.object(self.api, 'get_all_balances') as mock_balances:
            mock_balances.return_value = {
                'BTC': Decimal('0.01'),  # Only locked
                'USDT': Decimal('100.0'),
                'ETH': Decimal('1.0'),
            }

            # Mock get_symbol_ticker for BTC and ETH
            def mock_ticker(symbol):
                if symbol == 'BTCUSDT':
                    return {'price': '50000.0'}
                elif symbol == 'ETHUSDT':
                    return {'price': '3000.0'}
                return None

            self.api.get_symbol_ticker = mock_ticker

            # Test with default min_value_usdt (from config, assume 10)
            positions = self.api.get_open_positions(min_value_usdt=10.0)

            # BTC: 0.01 * 50000 = 500 USDT > 10 -> should be included
            self.assertIn('BTC', positions)
            self.assertEqual(positions['BTC']['amount'], Decimal('0.01'))
            self.assertEqual(positions['BTC']['usdt_value'], Decimal('500.0'))

            # ETH: 1.0 * 3000 = 3000 USDT > 10 -> should be included
            self.assertIn('ETH', positions)
            self.assertEqual(positions['ETH']['amount'], Decimal('1.0'))
            self.assertEqual(positions['ETH']['usdt_value'], Decimal('3000.0'))

    def test_get_total_account_value_usdt_includes_locked(self):
        """get_total_account_value_usdt should include locked balances in total"""
        with patch.object(self.api, 'get_all_balances') as mock_balances:
            mock_balances.return_value = {
                'BTC': Decimal('0.01'),  # Only locked
                'USDT': Decimal('100.0'),
                'ETH': Decimal('1.0'),
            }

            def mock_ticker(symbol):
                if symbol == 'BTCUSDT':
                    return {'price': '50000.0'}
                elif symbol == 'ETHUSDT':
                    return {'price': '3000.0'}
                return None

            self.api.get_symbol_ticker = mock_ticker

            total = self.api.get_total_account_value_usdt()

            # USDT: 100
            # BTC: 0.01 * 50000 = 500
            # ETH: 1.0 * 3000 = 3000
            # Total: 3600
            self.assertEqual(total, Decimal('3600.0'))

    def test_locked_only_position_does_not_trigger_false_daily_loss(self):
        """
        A position with only locked balance (e.g., 0.01 BTC locked by OCO order)
        should be counted in account value and positions, NOT trigger false daily loss.
        """
        with patch.object(self.api, 'get_all_balances') as mock_balances:
            # Simulate account with 0.01 BTC locked (OCO order protection)
            # and 100 USDT free
            mock_balances.return_value = {
                'BTC': Decimal('0.01'),  # Locked by OCO
                'USDT': Decimal('100.0'),
            }

            def mock_ticker(symbol):
                if symbol == 'BTCUSDT':
                    return {'price': '50000.0'}
                return None

            self.api.get_symbol_ticker = mock_ticker

            # Get total value
            total = self.api.get_total_account_value_usdt()
            # Should be 100 + 0.01 * 50000 = 600 USDT
            self.assertEqual(total, Decimal('600.0'))

            # Get open positions
            positions = self.api.get_open_positions(min_value_usdt=10.0)
            # BTC position should be counted (0.01 * 50000 = 500 > 10)
            self.assertIn('BTC', positions)
            self.assertEqual(positions['BTC']['amount'], Decimal('0.01'))

            # This means max_open_positions will correctly count this position
            # and daily loss calculation will use correct total value (600 USDT)
            # instead of underestimated value (100 USDT) that would trigger false loss


class TestNoDuplicateMethods(unittest.TestCase):
    """Test that no class has duplicate method definitions across all .py files (excluding .venv)"""

    def test_no_duplicate_methods_in_all_py_files(self):
        """Scan all .py files for duplicate method definitions per class using AST"""
        import glob
        import os

        project_root = os.path.dirname(os.path.abspath(__file__))
        py_files = glob.glob(os.path.join(project_root, "**", "*.py"), recursive=True)

        # Filter out .venv and __pycache__
        py_files = [f for f in py_files if ".venv" not in f and "__pycache__" not in f]

        all_errors = []

        for py_file in py_files:
            try:
                with open(py_file, 'r', encoding='utf-8') as f:
                    source = f.read()

                tree = ast.parse(source, filename=py_file)

                for node in ast.walk(tree):
                    if isinstance(node, ast.ClassDef):
                        class_name = node.name
                        method_names = []
                        for item in node.body:
                            if isinstance(item, ast.FunctionDef):
                                method_names.append(item.name)

                        # Check for duplicates
                        seen = set()
                        duplicates = []
                        for name in method_names:
                            if name in seen:
                                duplicates.append(name)
                            else:
                                seen.add(name)

                        if duplicates:
                            all_errors.append(
                                f"{py_file}: Class '{class_name}' has duplicate methods: {duplicates}"
                            )

            except SyntaxError:
                # Skip files with syntax errors
                pass
            except Exception as e:
                # Skip files that can't be parsed
                pass

        if all_errors:
            self.fail("Duplicate methods found:\n" + "\n".join(all_errors))

    def test_binance_api_no_duplicates(self):
        """Specific test for binance_api.py - should have no duplicate methods"""
        import binance_api
        import inspect

        source = inspect.getsource(binance_api.BinanceAPI)

        # Find all method definitions
        import re
        method_defs = re.findall(r'^\s{4}(?:async\s+)?def (\w+)', source, re.MULTILINE)

        seen = set()
        duplicates = []
        for method in method_defs:
            if method in seen:
                duplicates.append(method)
            else:
                seen.add(method)

        self.assertEqual(
            len(duplicates), 0,
            f"BinanceAPI has duplicate methods: {duplicates}"
        )


if __name__ == "__main__":
    # Run tests
    suite = unittest.TestLoader().loadTestsFromTestCase(TestBinanceAPILockedBalances)
    suite.addTests(unittest.TestLoader().loadTestsFromTestCase(TestNoDuplicateMethods))

    runner = unittest.TextTestRunner(verbosity=2)
    try:
        result = runner.run(suite)
    finally:
        from test_helpers import teardown_test_env
        teardown_test_env()

    print("\n" + "=" * 60)
    if result.wasSuccessful():
        print("ALL TESTS PASSED [OK]")
        sys.exit(0)
    else:
        print("SOME TESTS FAILED [FAIL]")
        teardown_test_env()
        sys.exit(1)