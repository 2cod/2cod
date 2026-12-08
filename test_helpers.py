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

# Test environment state
_test_temp_dir = None

# Real file paths (recorded at setup_test_env time)
_REAL_STATE_FILE = None
_REAL_AUDIT_LOG = None

# Recorded file states for change detection
_real_state_hash = None
_real_state_mtime = None
_real_audit_hash = None
_real_audit_mtime = None


def setup_test_env():
    """Setup test environment - redirects STATE_FILE and AUDIT_LOG_PATH to temp directory."""
    global _test_temp_dir, STATE_FILE, AUDIT_LOG_PATH
    global _REAL_STATE_FILE, _REAL_AUDIT_LOG

    # Record original paths if not already recorded
    if _REAL_STATE_FILE is None:
        _REAL_STATE_FILE = Path("bot_state.json")
    if _REAL_AUDIT_LOG is None:
        _REAL_AUDIT_LOG = Path("audit.log")

    # Create temp directory
    _test_temp_dir = Path(tempfile.mkdtemp())

    # Override paths to temp directory
    STATE_FILE = _test_temp_dir / "bot_state.json"
    AUDIT_LOG_PATH = _test_temp_dir / "audit.log"


def teardown_test_env():
    """Restore original environment."""
    global _test_temp_dir, STATE_FILE, AUDIT_LOG_PATH
    _test_temp_dir = None
    STATE_FILE = Path("bot_state.json")
    AUDIT_LOG_PATH = Path("audit.log")


# Record real file states for change detection
_real_state_hash = None
_real_state_mtime = None
_real_audit_hash = None
_real_audit_mtime = None

# Record current real file state
def _record_real_file_state():
    global _real_state_hash, _real_state_mtime
    global _real_audit_hash, _real_audit_mtime
    
    if _REAL_STATE_FILE.exists():
        _real_state_hash = hashlib.md5(_REAL_STATE_FILE.read_bytes()).hexdigest()
        _real_state_mtime = _REAL_STATE_FILE.stat().st_mtime
    
    if _REAL_AUDIT_LOG.exists():
        _real_audit_hash = hashlib.md5(_REAL_AUDIT_LOG.read_bytes()).hexdigest()
        _real_audit_mtime = _REAL_AUDIT_LOG.stat().st_mtime


def patch_config_settings():
    """Patch config module to use test environment settings."""
    import config as config_module
    config_module.STATE_FILE = str(_test_temp_dir / "bot_state.json")
    config_module.AUDIT_LOG_PATH = str(_test_temp_dir / "audit.log")


def _hash_file(filepath):
    """Compute MD5 hash of a file."""
    h = hashlib.md5()
    with open(filepath, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


# Global references for use by test modules
STATE_FILE = None
AUDIT_LOG_PATH = None


def _check_real_files_unchanged():
    """Check that real project files were not modified during tests."""
    changed = []
    
    if _REAL_STATE_FILE.exists():
        current_hash = hashlib.md5(_REAL_STATE_FILE.read_bytes()).hexdigest()
        current_mtime = _REAL_STATE_FILE.stat().st_mtime
        if _real_state_hash != current_hash:
            changed.append(f"STATE_FILE: hash changed from {_real_state_hash[:8]}... to {current_hash[:8]}...")
        if _real_state_mtime != current_mtime:
            changed.append(f"STATE_FILE: mtime changed from {current_mtime} to {current_mtime}")
    
    if _REAL_AUDIT_LOG.exists():
        current_hash = hashlib.md5(_REAL_AUDIT_LOG.read_bytes()).hexdigest()
        current_mtime = _REAL_AUDIT_LOG.stat().st_mtime
        if _real_audit_hash != current_hash:
            changed.append(f"AUDIT_LOG: hash changed from {_real_audit_hash[:8]}... to {current_hash[:8]}...")
        if _real_audit_mtime != current_mtime:
            changed.append(f"AUDIT_LOG: mtime changed from {_real_audit_mtime} to {current_mtime}")
    
    if changed:
        raise RuntimeError(f"REAL PROJECT FILES MODIFIED DURING TESTS:\n  - " + "\n  - ".join(changed))