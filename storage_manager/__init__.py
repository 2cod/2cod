"""
storage_manager - Sistema de almacenamiento persistente para el sistema multiagente.

Módulos:
- schema: Definición de directorios y rutas (STORAGE_ROOT, DIRECTORY_SCHEMA).
- integrity: Registro de integridad con SHA256 (Manifest, ManifestManager).
- storage: Operaciones de lectura/escritura seguras (save_json, load_json, append_jsonl).
"""

from storage_manager.schema import (
    STORAGE_ROOT,
    DIRECTORY_SCHEMA,
    resolve_root,
    get_dir,
    ensure_structure,
    list_all_dirs,
)
from storage_manager.integrity import (
    Manifest,
    ManifestManager,
)
from storage_manager.storage import (
    StorageError,
    StorageCorruptionError,
    StorageSecurityError,
    save_json,
    load_json,
    append_jsonl,
)

__all__ = [
    # schema
    "STORAGE_ROOT",
    "DIRECTORY_SCHEMA",
    "resolve_root",
    "get_dir",
    "ensure_structure",
    "list_all_dirs",
    # integrity
    "Manifest",
    "ManifestManager",
    # storage
    "StorageError",
    "StorageCorruptionError",
    "StorageSecurityError",
    "save_json",
    "load_json",
    "append_jsonl",
]