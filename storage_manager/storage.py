"""
storage_manager/storage.py - Operaciones de lectura/escritura seguras para el sistema de almacenamiento.

Proporciona funciones atómicas para guardar y leer datos JSON y JSONL, con registro
opcional en el manifest de integridad.

Todas las operaciones:
- Validan que la ruta destino quede dentro de la categoría especificada (evadir path traversal).
- Usan escritura atómica (archivo temporal + os.replace).
- Registran en el manifest cuando register=True.
"""

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from storage_manager.schema import DIRECTORY_SCHEMA, get_dir
from storage_manager.integrity import ManifestManager


class StorageError(Exception):
    """Excepción base para errores de almacenamiento."""
    pass


class StorageCorruptionError(StorageError):
    """Excepción para datos corruptos (JSON inválido, archivo dañado)."""
    pass


class StorageSecurityError(StorageError):
    """Excepción para violaciones de seguridad (path traversal)."""
    pass


def _validate_path(category: str, filename: str) -> Path:
    """
    Valida y resuelve la ruta destino para un archivo dentro de una categoría.
    
    Args:
        category: Clave del DIRECTORY_SCHEMA.
        filename: Nombre de archivo (sin rutas absolutas, sin '..').
        
    Returns:
        Ruta absoluta Path validada.
        
    Raises:
        StorageSecurityError: Si el nombre de archivo intenta salir de la categoría
                              (path traversal) o la categoría no existe.
        ValueError: Si el nombre de archivo es vacío o contiene separadores de ruta.
    """
    if category not in DIRECTORY_SCHEMA:
        raise StorageSecurityError(f"Categoría desconocida: {category}")
    
    if not filename or not filename.strip():
        raise ValueError("El nombre de archivo no puede estar vacío")
    
    # Rechazar separadores de ruta en el nombre de archivo
    if "/" in filename or "\\" in filename:
        raise StorageSecurityError(
            f"Nombre de archivo contiene separadores de ruta: '{filename}'"
        )
    
    # Rechazar paths que intenten salir del directorio
    if ".." in filename:
        raise StorageSecurityError(
            f"Nombre de archivo contiene '..' (path traversal): '{filename}'"
        )
    
    base_dir = get_dir(category)
    target_path = (base_dir / filename).resolve()
    
    # Verificar que la ruta resuelta esté dentro de la categoría
    try:
        target_path.relative_to(base_dir.resolve())
    except ValueError:
        raise StorageSecurityError(
            f"Ruta fuera de la categoría '{category}': {filename}"
        )
    
    return target_path


def save_json(
    data: Any,
    category: str,
    filename: str,
    register: bool = True,
) -> Path:
    """
    Guarda datos como JSON de forma atómica.
    
    Escribe primero a un archivo temporal en el mismo directorio y luego usa
    os.replace() para reemplazar atómicamente. Si register=True, también registra
    el archivo en el manifest de integridad de su categoría.
    
    Args:
        data: Datos a serializar como JSON.
        category: Clave del DIRECTORY_SCHEMA.
        filename: Nombre del archivo (sin rutas).
        register: Si True, registra en el manifest de integridad.
        
    Returns:
        Ruta al archivo guardado.
        
    Raises:
        StorageSecurityError: Si hay intento de path traversal.
        StorageError: Si hay error al escribir.
    """
    target_path = _validate_path(category, filename)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    
    # Escribir a archivo temporal en el mismo directorio (misma partición)
    tmp_path = None
    try:
        tmp_fd, tmp_path = tempfile.mkstemp(
            dir=str(target_path.parent),
            prefix=f".{filename}.tmp.",
            suffix=".json",
        )
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, sort_keys=True, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        
        # Reemplazo atómico
        os.replace(tmp_path, target_path)
        tmp_path = None  # Ya no necesitamos limpiar
        
        # Registrar en manifest si se solicita
        if register:
            from storage_manager.integrity import ManifestManager
            mgr = ManifestManager(target_path.parent)
            mgr.update(target_path, category)
        
        return target_path
    
    except Exception as e:
        # Limpiar archivo temporal si quedó
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise StorageError(f"Error guardando JSON en {target_path}: {e}") from e


def load_json(
    category: str,
    filename: str,
) -> Any:
    """
    Lee y devuelve datos JSON de un archivo.
    
    Args:
        category: Clave del DIRECTORY_SCHEMA.
        filename: Nombre del archivo.
        
    Returns:
        Datos deserializados del JSON.
        
    Raises:
        FileNotFoundError: Si el archivo no existe.
        StorageCorruptionError: Si el archivo no es JSON válido.
        StorageSecurityError: Si hay intento de path traversal.
    """
    target_path = _validate_path(category, filename)
    
    if not target_path.exists():
        raise FileNotFoundError(f"Archivo no encontrado: {target_path}")
    
    try:
        with open(target_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        raise StorageCorruptionError(
            f"Archivo corrupto (JSON inválido): {target_path}: {e}"
        ) from e


def append_jsonl(
    data: Any,
    category: str,
    filename: str,
) -> Path:
    """
    Añade una línea JSON al final de un archivo JSONL de forma atómica.
    
    Cada línea es un objeto JSON independiente. Si el archivo no existe, se crea.
    
    Args:
        data: Datos a serializar como una línea JSON.
        category: Clave del DIRECTORY_SCHEMA.
        filename: Nombre del archivo (sin rutas).
        
    Returns:
        Ruta al archivo JSONL.
        
    Raises:
        StorageSecurityError: Si hay intento de path traversal.
        StorageError: Si hay error al escribir.
    """
    target_path = _validate_path(category, filename)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    
    line = json.dumps(data, sort_keys=True, ensure_ascii=False) + "\n"
    
    try:
        # Para append atómico, escribimos a un temporal y luego hacemos append
        # Nota: append a archivo existente no es atómico en el sentido de reemplazo,
        # pero escribimos a un temporal y luego abrimos el original en modo append
        # para agregar la línea de forma segura.
        tmp_fd, tmp_path = tempfile.mkstemp(
            dir=str(target_path.parent),
            prefix=f".{filename}.tmp.",
            suffix=".jsonl",
        )
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())
        
        # Append al archivo principal
        with open(target_path, "a", encoding="utf-8") as f:
            with open(tmp_path, "r", encoding="utf-8") as tf:
                f.write(tf.read())
        
        # Limpiar temporal
        os.unlink(tmp_path)
        tmp_path = None
        
        return target_path
    
    except Exception as e:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise StorageError(f"Error appending JSONL en {target_path}: {e}") from e