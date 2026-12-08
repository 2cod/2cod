#!/usr/bin/env python3
"""
AST-based test to detect unauthorized order calls.
Scans all production .py files (excluding .venv, tests, __pycache__) for forbidden order methods.
Run with: python test_order_routes.py
"""

# MUST be first import - sets up test environment before any project imports
from test_helpers import setup_test_env, teardown_test_env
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

# Files where forbidden methods ARE allowed (central order functions)
ALLOWED_FILES = {
    'binance_api.py',  # Central place_order() and _place_oco_order()
}

# Method names allowed inside ALLOWED_FILES
ALLOWED_IN_BINANCE_API = {
    'place_order',
    '_place_oco_order',
}

# Test files that should be excluded from scanning
TEST_FILE_PATTERNS = [
    'test_*.py',
    '*_test.py',
]

def is_test_file(filename: str) -> bool:
    """Check if a file is a test file."""
    for pattern in TEST_FILE_PATTERNS:
        if fnmatch.fnmatch(filename, pattern):
            return True
    return False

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
    # Find all production .py files (excluding test files, .venv, __pycache__, .git)
    python_files = []
    for root, dirs, files in os.walk('.'):
        # Skip .venv, __pycache__, .git, .github
        dirs[:] = [d for d in dirs if d not in ('.venv', '__pycache__', '.git', '.github')]
        
        for f in files:
            if f.endswith('.py'):
                full = os.path.join(root, f)
                # Skip test files
                if not is_test_file(f):
                    python_files.append(full)
    
    print(f"Scanning {len(python_files)} Python files (production only)...")
    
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