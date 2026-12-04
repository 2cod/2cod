"""
storage_manager/integrity.py - Registro de integridad (manifest) con SHA256 por archivo.

Proporciona un sistema de verificación de integridad para archivos almacenados,
detectando modificaciones, borrados y corrupciones mediante hashes SHA256.
"""

import hashlib
import json
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Tuple, Optional, Dict
from storage_manager.schema import DIRECTORY_SCHEMA


@dataclass
class Manifest:
    """
    Entrada de un archivo en el manifest de integridad.
    
    Attributes:
        file_path: Ruta relativa a la raíz de la categoría.
        sha256: Hash SHA256 del contenido del archivo.
        size_bytes: Tamaño del archivo en bytes.
        mtime_iso: Fecha de modificación en formato ISO8601 UTC.
        category: Categoría del DIRECTORY_SCHEMA a la que pertenece.
        created_at: Timestamp de creación del registro.
    """
    file_path: str
    sha256: str
    size_bytes: int
    mtime_iso: str
    category: str
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Manifest":
        return cls(**data)


class ManifestManager:
    """
    Gestor de manifiestos de integridad para cada categoría de almacenamiento.
    
    Cada categoría (ej: "historical_data/binance", "memory/brain") tiene su propio
    archivo manifest.json dentro de su directorio raíz.
    
    Operaciones:
    - update(): Registra o actualiza la entrada de un archivo.
    - verify(): Verifica que todos los archivos registrados coincidan con su hash,
      tamaño y mtime.
    - remove(): Elimina la entrada de un archivo (para borrados intencionales).
    """

    def __init__(self, root: Path):
        """
        Inicializa el gestor de manifiestos para una categoría.
        
        Args:
            root: Ruta raíz de la categoría (ej: Path("D:/TRADING_AI/historical_data/binance")).
        """
        self.root = Path(root).resolve()
        self.manifest_path = self.root / "manifest.json"
        self._manifest: Dict[str, Manifest] = {}
        self._loaded = False

    def _load(self):
        """Carga el manifest desde disco si existe."""
        if self._loaded:
            return
        
        if self.manifest_path.exists():
            try:
                with open(self.manifest_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self._manifest = {
                    k: Manifest.from_dict(v) for k, v in data.items()
                }
            except (json.JSONDecodeError, OSError):
                self._manifest = {}
        else:
            self._manifest = {}
        self._loaded = True

    def _save(self):
        """Persiste el manifest a disco."""
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        data = {k: v.to_dict() for k, v in self._manifest.items()}
        with open(self.manifest_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, sort_keys=True)

    @staticmethod
    def _compute_sha256(file_path: Path) -> str:
        """Calcula SHA256 de un archivo."""
        h = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
        return h.hexdigest()

    def update(self, path: Path, category: str) -> Manifest:
        """
        Registra o actualiza la entrada de un archivo en el manifest.
        
        Args:
            path: Ruta absoluta del archivo.
            category: Categoría del DIRECTORY_SCHEMA a la que pertenece.
            
        Returns:
            El Manifest creado o actualizado.
        """
        self._load()
        
        path = Path(path).resolve()
        if not path.exists():
            raise FileNotFoundError(f"El archivo no existe: {path}")
        
        # Calcular hash y metadatos
        sha256 = self._compute_sha256(path)
        stat = path.stat()
        
        # Ruta relativa a la raíz de la categoría
        try:
            rel_path = path.relative_to(self.root)
        except ValueError:
            # Si no está dentro de la raíz, usar el nombre del archivo
            rel_path = path.name
        
        manifest_entry = Manifest(
            file_path=str(rel_path).replace("\\", "/"),
            sha256=sha256,
            size_bytes=stat.st_size,
            mtime_iso=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            category=category,
        )
        
        self._manifest[manifest_entry.file_path] = manifest_entry
        self._save()
        return manifest_entry

    def verify(self, category: str) -> Tuple[bool, List[str]]:
        """
        Verifica la integridad de todos los archivos registrados en una categoría.
        
        Args:
            category: Categoría del DIRECTORY_SCHEMA a verificar.
            
        Returns:
            Tupla (es_válido, lista_de_errores).
            Los errores incluyen: archivo faltante, hash distinto, tamaño distinto.
        """
        self._load()
        errors: List[str] = []
        
        if not self._manifest:
            return True, []  # No hay nada que verificar
        
        for rel_path, entry in self._manifest.items():
            # Solo verificar entradas de esta categoría
            if entry.category != category:
                continue
            
            # Reconstruir la ruta absoluta
            abs_path = self.root / rel_path
            
            # Verificar existencia
            if not abs_path.exists():
                errors.append(
                    f"Archivo faltante: {rel_path} (categoría: {category})"
                )
                continue
            
            # Verificar hash
            actual_sha256 = self._compute_sha256(abs_path)
            if actual_sha256 != entry.sha256:
                errors.append(
                    f"Hash distinto: {rel_path} "
                    f"(esperado: {entry.sha256[:16]}..., obtenido: {actual_sha256[:16]}...)"
                )
            
            # Verificar tamaño
            actual_size = abs_path.stat().st_size
            if actual_size != entry.size_bytes:
                errors.append(
                    f"Tamaño distinto: {rel_path} "
                    f"(esperado: {entry.size_bytes}, obtenido: {actual_size})"
                )
            
            # Verificar mtime (tolerante: permitir diferencia de hasta 1 segundo)
            actual_mtime = datetime.fromtimestamp(
                abs_path.stat().st_mtime, tz=timezone.utc
            ).isoformat()
            if actual_mtime != entry.mtime_iso:
                # Permitir diferencia de hasta 1 segundo (resolución del sistema de archivos)
                actual_dt = datetime.fromtimestamp(
                    abs_path.stat().st_mtime, tz=timezone.utc
                )
                entry_dt = datetime.fromisoformat(entry.mtime_iso)
                if abs((actual_dt - entry_dt).total_seconds()) > 1:
                    errors.append(
                        f"Mtime distinto: {rel_path} "
                        f"(esperado: {entry.mtime_iso}, obtenido: {actual_mtime})"
                    )
        
        return len(errors) == 0, errors

    def remove(self, path: Path) -> bool:
        """
        Elimina la entrada de un archivo del manifest.
        
        Args:
            path: Ruta del archivo a eliminar del manifest.
            
        Returns:
            True si se eliminó la entrada, False si no existía.
        """
        self._load()
        
        path = Path(path).resolve()
        try:
            rel_path = path.relative_to(self.root)
        except ValueError:
            rel_path = path.name
        
        rel_path_str = str(rel_path).replace("\\", "/")
        
        if rel_path_str in self._manifest:
            del self._manifest[rel_path_str]
            self._save()
            return True
        return False

    def get_all(self) -> Dict[str, Manifest]:
        """Retorna todas las entradas del manifest."""
        self._load()
        return dict(self._manifest)

    def get_stats(self) -> dict:
        """Retorna estadísticas del manifest."""
        self._load()
        categories = {}
        for entry in self._manifest.values():
            cat = entry.category
            if cat not in categories:
                categories[cat] = 0
            categories[cat] += 1
        
        return {
            "total_entries": len(self._manifest),
            "categories": categories,
            "manifest_path": str(self.manifest_path),
        }