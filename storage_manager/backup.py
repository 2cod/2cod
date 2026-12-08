"""
storage_manager/backup.py - Sistema de backups para el almacenamiento persistente.

Proporciona la clase BackupManager para crear, listar, verificar y restaurar
backups de categorías del DIRECTORY_SCHEMA.

Todas las operaciones están contenidas dentro de storage_manager/ y no
tocan archivos fuera de este módulo.
"""

import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from storage_manager.integrity import ManifestManager, Manifest
from storage_manager.schema import DIRECTORY_SCHEMA, get_dir, resolve_root
from binance_api import BinanceDataError


class BackupManager:
    """
    Gestiona backups de categorías del DIRECTORY_SCHEMA.
    
    Cada backup se guarda en:
        backups/<categoria-slug>/<timestamp>/
    donde timestamp es YYYYMMDD_HHMMSS (UTC).
    
    Cada backup incluye:
    - Copia completa de todos los archivos de la categoría (incluido manifest.json)
    - Un backup_manifest.json con metadatos y SHA256 de cada archivo copiado
    """

    def __init__(self, root: Path):
        """
        Inicializa el BackupManager.
        
        Args:
            root: Ruta raíz del almacenamiento (ej: Path("D:/TRADING_AI")).
        """
        self.root = Path(root).resolve()
        self.backups_dir = self.root / "backups"
        self.backups_dir.mkdir(parents=True, exist_ok=True)

    def _category_slug(self, category: str) -> str:
        """Convierte una categoría en un slug seguro para nombres de directorio."""
        return category.replace("/", "_").replace("\\", "_")

    def _get_category_dir(self, category: str) -> Path:
        """Retorna el directorio de backups para una categoría."""
        return self.backups_dir / self._category_slug(category)

    def _get_backup_dir(self, category: str, timestamp: str) -> Path:
        """Retorna el directorio de un backup específico."""
        return self._get_category_dir(category) / timestamp

    @staticmethod
    def _compute_sha256(file_path: Path) -> str:
        """Calcula SHA256 de un archivo."""
        h = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
        return h.hexdigest()

    def create_backup(self, category: str) -> Path:
        """
        Crea un backup completo de una categoría.
        
        Copia todo el contenido de get_dir(category) (incluido manifest.json)
        hacia backups/<categoria-slug>/<timestamp>/.
        
        Args:
            category: Clave del DIRECTORY_SCHEMA.
            
        Returns:
            Ruta al directorio de backup creado.
            
        Raises:
            KeyError: Si la categoría no existe en DIRECTORY_SCHEMA.
            FileNotFoundError: Si la categoría no tiene directorio raíz.
        """
        if category not in DIRECTORY_SCHEMA:
            raise KeyError(f"Categoría desconocida: {category}")
        
        source_dir = get_dir(category)
        if not source_dir.exists():
            # Categoría sin archivos todavía; crear backup vacío
            backup_dir = self._get_backup_dir(
                category, datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            )
            backup_dir.mkdir(parents=True, exist_ok=True)
            # Crear backup_manifest.json vacío
            backup_manifest = {
                "category": category,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "source": str(source_dir),
                "files": [],
            }
            with open(backup_dir / "backup_manifest.json", "w", encoding="utf-8") as f:
                json.dump(backup_manifest, f, indent=2, sort_keys=True)
        return backup_dir

    def _verify_manifest(self, manifest_path: Path) -> bool:
        """
        Verifica la integridad de un backup_manifest.json comparando
        el hash de cada archivo listado con el almacenado en el manifiesto.
        
        Args:
            manifest_path: Ruta al archivo backup_manifest.json
            
        Returns:
            True si todos los archivos tienen el hash correcto, False en caso contrario.
        """
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)
        except (json.JSONDecodeError, OSError):
            return False
        
        for file_info in manifest.get("files", []):
            file_path = Path(manifest_path.parent) / file_info["path"]
            if not file_path.exists():
                return False
            current_hash = self._compute_sha256(file_path)
            if current_hash != file_info.get("hash"):
                return False
        return True

    def prune_backups(self, category: str, keep: int = 5) -> Dict:
        """
        Elimina backups antiguos dejando los 'keep' más recientes.
        Nunca elimina un backup con manifest corrupto.
        
        Args:
            category: Categoría del DIRECTORY_SCHEMA.
            keep: Número de backups más recientes a mantener.
            
        Returns:
            Diccionario con 'deleted', 'kept', 'corrupt_skipped'.
        """
        backups = self.list_backups(category)
        backups.sort(key=lambda b: b["timestamp"])
        
        deleted = []
        corrupt_skipped = []
        
        if len(backups) > keep:
            to_delete = backups[:-keep]
            for backup_info in to_delete:
                manifest_path = backup_info["path"] / "backup_manifest.json"
                if not manifest_path.exists() or not self._verify_manifest(manifest_path):
                    corrupt_skipped.append(str(backup_info.path))
                    continue
                shutil.rmtree(backup_info.path)
                deleted.append(str(backup_info.path))
        
        return {
            "deleted": deleted,
            "kept": len(backups) - len(deleted) - len(corrupt_skipped),
            "corrupt_skipped": corrupt_skipped,
        }

        
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        backup_dir = self._get_backup_dir(category, timestamp)
        backup_dir.mkdir(parents=True, exist_ok=True)
        
        # Copiar todo el contenido
        shutil.copytree(source_dir, backup_dir, dirs_exist_ok=True)
        
        # Generar backup_manifest.json con SHA256 de cada archivo copiado
        files_info = []
        for file_path in sorted(backup_dir.rglob("*")):
            if file_path.is_file() and file_path.name != "backup_manifest.json":
                rel_path = file_path.relative_to(backup_dir)
                sha256 = self._compute_sha256(file_path)
                size = file_path.stat().st_size
                files_info.append({
                    "path": str(rel_path).replace("\\", "/"),
                    "sha256": sha256,
                    "size_bytes": size,
                })
        
        backup_manifest = {
            "category": category,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "source": str(source_dir),
            "backup_dir": str(backup_dir),
            "files": files_info,
        }
        
        with open(backup_dir / "backup_manifest.json", "w", encoding="utf-8") as f:
            json.dump(backup_manifest, f, indent=2, sort_keys=True)
        
        return backup_dir

    def list_backups(self, category: str) -> List[Dict[str, Any]]:
        """
        Lista los backups existentes de una categoría.
        
        Args:
            category: Clave del DIRECTORY_SCHEMA.
            
        Returns:
            Lista de diccionarios con: category, timestamp, path, file_count.
            Ordenada por timestamp (más reciente primero).
        """
        if category not in DIRECTORY_SCHEMA:
            raise KeyError(f"Categoría desconocida: {category}")
        
        category_dir = self._get_category_dir(category)
        if not category_dir.exists():
            return []
        
        backups = []
        for backup_dir in sorted(category_dir.iterdir(), reverse=True):
            if not backup_dir.is_dir():
                continue
            
            manifest_path = backup_dir / "backup_manifest.json"
            if not manifest_path.exists():
                continue
            
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                backups.append({
                    "category": data.get("category", category),
                    "timestamp": data.get("timestamp", ""),
                    "path": str(backup_dir),
                    "file_count": len(data.get("files", [])),
                })
            except (json.JSONDecodeError, OSError):
                # Saltar backups corruptos
                continue
        
        return backups

    def verify_backup(self, backup_path: Path) -> Tuple[bool, List[str]]:
        """
        Verifica la integridad de un backup comparando SHA256 de cada archivo
        contra su backup_manifest.json.
        
        Args:
            backup_path: Ruta al directorio de backup.
            
        Returns:
            Tupla (es_válido, lista_de_errores).
        """
        backup_path = Path(backup_path).resolve()
        manifest_path = backup_path / "backup_manifest.json"
        
        if not manifest_path.exists():
            return False, [f"backup_manifest.json no encontrado en {backup_path}"]
        
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                backup_manifest = json.load(f)
        except json.JSONDecodeError as e:
            return False, [f"backup_manifest.json corrupto: {e}"]
        
        files_info = backup_manifest.get("files", [])
        errors = []
        
        for file_info in files_info:
            file_path = backup_path / file_info["path"]
            
            if not file_path.exists():
                errors.append(f"Archivo faltante en backup: {file_info['path']}")
                continue
            
            actual_sha256 = self._compute_sha256(file_path)
            if actual_sha256 != file_info["sha256"]:
                errors.append(
                    f"Hash distinto: {file_info['path']} "
                    f"(esperado: {file_info['sha256'][:16]}..., "
                    f"obtenido: {actual_sha256[:16]}...)"
                )
            
            actual_size = file_path.stat().st_size
            if actual_size != file_info["size_bytes"]:
                errors.append(
                    f"Tamaño distinto: {file_info['path']} "
                    f"(esperado: {file_info['size_bytes']}, obtenido: {actual_size})"
                )
        
        return len(errors) == 0, errors

    def restore_backup(
        self,
        backup_path: Path,
        category: str,
        overwrite: bool = False,
    ) -> Dict[str, Any]:
        """
        Restaura un backup a una categoría.
        
        Por defecto NO sobreescribe archivos existentes. Si overwrite=True,
        primero crea un backup de seguridad del estado actual antes de sobrescribir.
        
        Args:
            backup_path: Ruta al directorio de backup.
            category: Categoría del DIRECTORY_SCHEMA destino.
            overwrite: Si True, sobrescribe archivos existentes.
            
        Returns:
            Dict con: archivos_restaurados, archivos_omitidos, errores, backup_creado.
        """
        if category not in DIRECTORY_SCHEMA:
            raise KeyError(f"Categoría desconocida: {category}")
        
        backup_path = Path(backup_path).resolve()
        if not backup_path.exists():
            raise FileNotFoundError(f"Backup no encontrado: {backup_path}")
        
        # Verificar integridad del backup antes de restaurar
        valid, errors = self.verify_backup(backup_path)
        if not valid:
            raise StorageError(f"Backup corrupto, no se puede restaurar: {errors}")
        
        target_dir = get_dir(category)
        target_dir.mkdir(parents=True, exist_ok=True)
        
        results = {
            "files_restored": 0,
            "files_skipped": 0,
            "errors": [],
            "backup_created": None,
        }
        
        # Crear backup de seguridad antes de sobrescribir (si hay archivos existentes)
        if overwrite:
            safety_backup = self.create_backup(category)
            results["backup_created"] = str(safety_backup)
        
        # Leer el backup_manifest.json
        manifest_path = backup_path / "backup_manifest.json"
        with open(manifest_path, "r", encoding="utf-8") as f:
            backup_manifest = json.load(f)
        
        files_info = backup_manifest.get("files", [])
        
        for file_info in files_info:
            src = backup_path / file_info["path"]
            dst = target_dir / file_info["path"]
            
            if dst.exists() and not overwrite:
                results["files_skipped"] += 1
                results["errors"].append(
                    f"Omitido (ya existe): {file_info['path']}"
                )
                continue
            
            # Crear directorios padre si es necesario
            dst.parent.mkdir(parents=True, exist_ok=True)
            
            try:
                shutil.copy2(src, dst)
                results["files_restored"] += 1
            except Exception as e:
                results["errors"].append(
                    f"Error restaurando {file_info['path']}: {e}"
                )
        
        return results


def create_backup(category: str, root: Optional[Path] = None) -> Path:
    """
    Función de conveniencia para crear un backup.
    
    Args:
        category: Clave del DIRECTORY_SCHEMA.
        root: Ruta raíz opcional (usa config.STATE_FILE si no se especifica).
        
    Returns:
        Ruta al directorio de backup creado.
    """
    if root is None:
        from storage_manager.schema import resolve_root
        root = resolve_root()
    manager = BackupManager(root)
    return manager.create_backup(category)