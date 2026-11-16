#!/usr/bin/env python3
"""
AST-based test to detect unauthorized order calls.
Scans all .py files (excluding .venv, tests) for forbidden order methods.
Run with: python test_order_routes.py
"""

# MUST be first import - sets up test environment before any project imports
from test_helpers import setup_test_env
setup_test_env()

import os
import sys
import ast
import fnmatch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Import config and patch it
import config
from test_helpers import patch_config_settings
patch_config_settings()

FORBIDDEN_METHODS = {
    'create_order',
    'order_market',
    'order_limit', 
    'create_oco_order',
    'futures_create_order',
    'futures_create_oco_order',
}

ALLOWED_FILES = {
    'binance_api.py',  # Central place_order() and _place_oco_order()
}

ALLOWED_IN_BINANCE_API = {
    'place_order',
    '_place_oco_order',
}

def scan_file(filepath: str) -> list:
    """Scan a Python file for forbidden method calls."""
    violations = []
    
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            content = f.read()
    except Exception as e:
        return [f"Could not read {filepath}: {e}"]
    
    try:
        tree = ast.parse(content, filename=filepath)
    except SyntaxError as e:
        return [f"Syntax error in {filepath}: {e}"]
    
    filename = os.path.basename(filepath)
    is_binance_api = filename == 'binance_api.py'
    
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            # Check for method calls: obj.method(...)
            if isinstance(node.func, ast.Attribute):
                method_name = node.func.attr
                if method_name in FORBIDDEN_METHODS:
                    # Get line number
                    line = node.lineno
                    
                    # Check if allowed
                    allowed = False
                    
                    if is_binance_api:
                        # In binance_api.py, only allowed inside place_order or _place_oco_order
                        # Find containing function
                        for parent in ast.walk(tree):
                            if isinstance(parent, ast.FunctionDef):
                                # Check if this call is inside this function
                                for n in ast.walk(parent):
                                    if n is node:
                                        if parent.name in ALLOWED_IN_BINANCE_API:
                                            allowed = True
                                        break
                    
                    if not allowed:
                        # Get context (function name)
                        func_name = "module level"
                        for parent in ast.walk(tree):
                            if isinstance(parent, ast.FunctionDef):
                                for n in ast.walk(parent):
                                    if n is node:
                                        func_name = parent.name
                                        break
                        
                        violations.append(
                            f"{filepath}:{line} in {func_name}: "
                            f"forbidden call to .{method_name}()"
                        )
    
    return violations

def main():
    # Find all .py files
    python_files = []
    for root, dirs, files in os.walk('.'):
        # Skip .venv, __pycache__, .git
        dirs[:] = [d for d in dirs if d not in ('.venv', '__pycache__', '.git', '.github')]
        
        for f in files:
            if f.endswith('.py'):
                full = os.path.join(root, f)
                # Skip test files
                if not (f.startswith('test_') or f.endswith('_test.py')):
                    python_files.append(full)
    
    print(f"Scanning {len(python_files)} Python files...")
    
    all_violations = []
    for f in python_files:
        violations = scan_file(f)
        if violations:
            all_violations.extend(violations)
    
    if all_violations:
        print("\n[FAIL] FORBIDDEN ORDER CALLS DETECTED:")
        for v in all_violations:
            print(f"  {v}")
        print(f"\nTotal violations: {len(all_violations)}")
        return 1
    else:
        print("\n[OK] No forbidden order calls found.")
        print("All order calls go through binance_api.place_order() or _place_oco_order()")
        return 0

if __name__ == '__main__':
    try:
        sys.exit(main())
    finally:
        from test_helpers import teardown_test_env
        teardown_test_env()