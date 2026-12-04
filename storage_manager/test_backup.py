"""
storage_manager/test_backup.py - Tests para el sistema de backups.

Todos los tests usan tmp_path de pytest y NO tocan discos reales (D: o C:).
"""

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from storage_manager import schema, storage
from storage_manager.backup import BackupManager, create_backup
from storage_manager.integrity import ManifestManager


# =============================================================================
# FIXTURES
# =============================================================================

@pytest.fixture
def temp_root(tmp_path, monkeypatch):
    """Crea un directorio temporal y hace que resolve_root() lo retorne."""
    import storage_manager.schema as schema_mod
    monkeypatch.setattr(schema_mod, "resolve_root", lambda: tmp_path)
    return tmp_path


@pytest.fixture
def backup_mgr(temp_root):
    """Crea un BackupManager apuntando a temp_root."""
    return BackupManager(temp_root)


# =============================================================================
# TESTS DE BACKUP MANAGER
# =============================================================================

class TestBackupManager:
    """Tests para la clase BackupManager."""

    def test_create_backup_basic(self, temp_root, backup_mgr):
        """create_backup debe crear directorio y copiar archivos."""
        # Crear archivos en una categoría
        cat_dir = schema.get_dir("historical_data/binance")
        cat_dir.mkdir(parents=True, exist_ok=True)
        (cat_dir / "data1.json").write_text('{"a": 1}', encoding="utf-8")
        (cat_dir / "data2.json").write_text('{"b": 2}', encoding="utf-8")

        backup_path = backup_mgr.create_backup("historical_data/binance")

        # Verificar que se creó el directorio de backup
        assert backup_path.exists()
        assert backup_path.is_dir()
        assert backup_path.name != ""  # Tiene timestamp

        # Verificar que los archivos se copiaron
        assert (backup_path / "data1.json").exists()
        assert (backup_path / "data2.json").exists()

        # Verificar backup_manifest.json
        manifest_path = backup_path / "backup_manifest.json"
        assert manifest_path.exists()

        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)

        assert manifest["category"] == "historical_data/binance"
        assert "timestamp" in manifest
        assert len(manifest["files"]) == 2

        # Verificar hashes en el manifest
        for file_info in manifest["files"]:
            assert "path" in file_info
            assert "sha256" in file_info
            assert "size_bytes" in file_info

    def test_create_backup_empty_category(self, temp_root, backup_mgr):
        """create_backup con categoría vacía debe crear backup vacío."""
        cat_dir = schema.get_dir("historical_data/binance")
        cat_dir.mkdir(parents=True, exist_ok=True)

        backup_path = backup_mgr.create_backup("historical_data/binance")

        assert backup_path.exists()
        assert backup_path.is_dir()

        manifest_path = backup_path / "backup_manifest.json"
        assert manifest_path.exists()

        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)

        assert manifest["category"] == "historical_data/binance"
        assert manifest["files"] == []

    def test_list_backups(self, temp_root, backup_mgr):
        """list_backups debe retornar backups en orden cronológico."""
        cat_dir = schema.get_dir("historical_data/binance")
        cat_dir.mkdir(parents=True, exist_ok=True)
        (cat_dir / "data.json").write_text('{"x": 1}', encoding="utf-8")

        import time
        b1 = backup_mgr.create_backup("historical_data/binance")
        time.sleep(1)
        b2 = backup_mgr.create_backup("historical_data/binance")

        backups = backup_mgr.list_backups("historical_data/binance")
        assert len(backups) == 2

        # El más reciente debe ser primero
        assert backups[0]["timestamp"] >= backups[1]["timestamp"]
        assert backups[0]["category"] == "historical_data/binance"
        assert backups[0]["file_count"] == 1

    def test_list_backups_empty_category(self, temp_root, backup_mgr):
        """list_backups con categoría vacía debe retornar lista vacía."""
        backups = backup_mgr.list_backups("historical_data/binance")
        assert backups == []

    def test_verify_backup_valid(self, temp_root, backup_mgr):
        """verify_backup debe retornar True para backup válido."""
        cat_dir = schema.get_dir("historical_data/binance")
        cat_dir.mkdir(parents=True, exist_ok=True)
        (cat_dir / "data.json").write_text('{"x": 1}', encoding="utf-8")

        backup_path = backup_mgr.create_backup("historical_data/binance")

        valid, errors = backup_mgr.verify_backup(backup_path)
        assert valid is True
        assert errors == []

    def test_verify_backup_detects_tampering(self, temp_root, backup_mgr):
        """verify_backup debe detectar archivo modificado después del backup."""
        cat_dir = schema.get_dir("historical_data/binance")
        cat_dir.mkdir(parents=True, exist_ok=True)
        (cat_dir / "data.json").write_text('{"x": 1}', encoding="utf-8")

        backup_path = backup_mgr.create_backup("historical_data/binance")

        # Modificar un archivo en el backup
        backup_data_file = backup_path / "data.json"
        backup_data_file.write_text('{"x": 999}', encoding="utf-8")

        valid, errors = backup_mgr.verify_backup(backup_path)
        assert valid is False
        assert any("hash" in e.lower() for e in errors)

    def test_restore_backup_overwrite_false_skips_existing(self, temp_root, backup_mgr):
        """restore_backup con overwrite=False no debe sobrescribir archivos existentes."""
        cat_dir = schema.get_dir("historical_data/binance")
        cat_dir.mkdir(parents=True, exist_ok=True)
        (cat_dir / "existing.json").write_text('{"original": true}', encoding="utf-8")

        # Crear backup con datos diferentes
        (cat_dir / "new.json").write_text('{"new": true}', encoding="utf-8")
        backup_path = backup_mgr.create_backup("historical_data/binance")

        # Borrar new.json del destino para que se restaure desde backup
        (cat_dir / "new.json").unlink()

        # Modificar el archivo existente en el destino para que sea diferente
        (cat_dir / "existing.json").write_text('{"modified": true}', encoding="utf-8")

        result = backup_mgr.restore_backup(backup_path, "historical_data/binance", overwrite=False)

        assert result["files_restored"] == 1  # solo new.json
        assert result["files_skipped"] == 1  # existing.json se omitió
        assert len(result["errors"]) == 0

        # Verificar que existing.json no se sobrescribió
        existing = cat_dir / "existing.json"
        assert existing.read_text(encoding="utf-8") == '{"modified": true}'

        # Verificar que new.json se restauró
        new_file = cat_dir / "new.json"
        assert new_file.read_text(encoding="utf-8") == '{"new": true}'

    def test_restore_backup_overwrite_true(self, temp_root, backup_mgr):
        """restore_backup con overwrite=True debe sobrescribir y crear backup de seguridad."""
        cat_dir = schema.get_dir("historical_data/binance")
        cat_dir.mkdir(parents=True, exist_ok=True)
        (cat_dir / "data.json").write_text('{"original": true}', encoding="utf-8")

        # Crear backup con datos diferentes
        (cat_dir / "data.json").write_text('{"updated": true}', encoding="utf-8")
        backup_path = backup_mgr.create_backup("historical_data/binance")

        # Modificar el destino para que sea diferente del backup
        (cat_dir / "data.json").write_text('{"changed": true}', encoding="utf-8")

        result = backup_mgr.restore_backup(backup_path, "historical_data/binance", overwrite=True)

        assert result["files_restored"] == 1
        assert result["backup_created"] is not None
        assert len(result["errors"]) == 0

        # Verificar que se restauró el contenido del backup
        assert (cat_dir / "data.json").read_text(encoding="utf-8") == '{"updated": true}'

        # Verificar que se creó backup de seguridad
        assert Path(result["backup_created"]).exists()

    def test_restore_backup_category_not_found(self, temp_root, backup_mgr):
        """restore_backup con categoría inexistente debe lanzar KeyError."""
        backup_path = temp_root / "fake_backup"
        backup_path.mkdir(parents=True)
        (backup_path / "backup_manifest.json").write_text('{}', encoding="utf-8")

        try:
            backup_mgr.restore_backup(backup_path, "categoria_inexistente")
            assert False, "Debería haber lanzado KeyError"
        except KeyError:
            pass

    def test_backup_mgr_create_backup_convenience(self, temp_root):
        """create_backup función de conveniencia debe funcionar."""
        from storage_manager.backup import create_backup
        from storage_manager.schema import resolve_root

        cat_dir = schema.get_dir("historical_data/binance")
        cat_dir.mkdir(parents=True, exist_ok=True)
        (cat_dir / "data.json").write_text('{"x": 1}', encoding="utf-8")

        backup_path = create_backup("historical_data/binance", root=temp_root)

        assert backup_path.exists()
        assert (backup_path / "data.json").exists()
        assert (backup_path / "backup_manifest.json").exists()