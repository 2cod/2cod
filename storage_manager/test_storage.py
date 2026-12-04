"""
storage_manager/test_storage.py - Tests del sistema de almacenamiento.

Todos los tests usan tmp_path de pytest y monkeypanean la raíz de almacenamiento
para no tocar el disco real (D: o C:).
"""

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

import storage_manager.schema as schema_mod
from storage_manager import schema, integrity, storage
from storage_manager.integrity import Manifest, ManifestManager
from storage_manager.storage import (
    save_json,
    load_json,
    append_jsonl,
    StorageError,
    StorageCorruptionError,
    StorageSecurityError,
)


# =============================================================================
# FIXTURES
# =============================================================================

@pytest.fixture
def temp_root(tmp_path, monkeypatch):
    """Crea un directorio temporal y hace que resolve_root() lo retorne."""
    monkeypatch.setattr(schema_mod, "resolve_root", lambda: tmp_path)
    return tmp_path


@pytest.fixture
def manifest_mgr(temp_root):
    """Crea un ManifestManager apuntando a temp_root."""
    return ManifestManager(temp_root)


# =============================================================================
# TESTS DE SCHEMA
# =============================================================================

class TestSchema:
    """Tests para schema.py"""

    def test_resolve_root_uses_tmp_path(self, temp_root):
        """resolve_root debe retornar el tmp_path cuando se monkeypatchea."""
        result = schema.resolve_root()
        assert result == temp_root

    def test_get_dir_returns_correct_path(self, temp_root):
        """get_dir debe combinar root con la ruta relativa del schema."""
        result = schema.get_dir("historical_data/binance")
        expected = temp_root / "Historical_Data" / "Binance"
        assert result == expected

    def test_get_dir_unknown_key_raises(self):
        """get_dir con clave inexistente debe lanzar KeyError."""
        try:
            schema.get_dir("categoria_inexistente")
            assert False, "Debería haber lanzado KeyError"
        except KeyError:
            pass

    def test_ensure_structure_creates_all_dirs(self, temp_root):
        """ensure_structure debe crear todas las carpetas del schema."""
        created = schema.ensure_structure()
        assert len(created) == len(schema.DIRECTORY_SCHEMA)

        # Verificar que todas las carpetas existen
        for key, rel_path in schema.DIRECTORY_SCHEMA.items():
            expected_path = temp_root / rel_path
            assert expected_path.exists(), f"Falta carpeta: {expected_path}"
            assert expected_path.is_dir(), f"No es directorio: {expected_path}"

    def test_ensure_structure_is_idempotent(self, temp_root):
        """Llamar ensure_structure dos veces no debe fallar."""
        result1 = schema.ensure_structure()
        result2 = schema.ensure_structure()
        assert result1 == result2
        # Todas las carpetas siguen existiendo
        for key in schema.DIRECTORY_SCHEMA:
            assert (temp_root / schema.DIRECTORY_SCHEMA[key]).is_dir()

    def test_resolve_root_d_unavailable_falls_back_to_c(self, monkeypatch, tmp_path):
        """resolve_root() debe retornar C:/TRADING_AI cuando D:/ no existe."""
        import pathlib
        original_exists = Path.exists

        def fake_exists(self):
            if str(self) in ("D:/", "D:\\"):
                return False
            return original_exists(self)

        monkeypatch.setattr(pathlib.Path, "exists", fake_exists)

        result = schema.resolve_root()
        assert result == Path("C:/TRADING_AI")

    def test_resolve_root_d_available_returns_d(self, monkeypatch):
        """resolve_root() debe retornar D:/TRADING_AI cuando D: existe y es escribible."""
        import pathlib
        import os

        original_exists = Path.exists
        original_access = os.access

        def fake_exists(self):
            if str(self) == "D:/":
                return True
            return original_exists(self)

        def fake_access(path, mode):
            if str(path) in ("D:/", "D:\\"):
                return os.W_OK
            return original_access(path, mode)

        monkeypatch.setattr(pathlib.Path, "exists", fake_exists)
        monkeypatch.setattr(os, "access", fake_access)

        result = schema.resolve_root()
        assert result == Path("D:/TRADING_AI")

    def test_list_all_dirs(self, temp_root):
        """list_all_dirs debe retornar todas las rutas."""
        result = schema.list_all_dirs()
        assert len(result) == len(schema.DIRECTORY_SCHEMA)
        for key in schema.DIRECTORY_SCHEMA:
            assert key in result
            assert result[key] == temp_root / schema.DIRECTORY_SCHEMA[key]


# =============================================================================
# TESTS DE STORAGE
# =============================================================================

class TestStorage:
    """Tests para storage.py"""

    def test_save_and_load_json_roundtrip(self, temp_root):
        """save_json escribe y load_json lee exactamente lo mismo."""
        data = {"clave": "valor", "numero": 42, "lista": [1, 2, 3]}
        path = save_json(data, "historical_data/binance", "test.json")

        assert path.exists()
        assert path.parent == schema.get_dir("historical_data/binance")

        loaded = load_json("historical_data/binance", "test.json")
        assert loaded == data

    def test_save_json_registers_in_manifest(self, temp_root):
        """save_json con register=True debe registrar en el manifest."""
        data = {"prueba": "registro"}
        path = save_json(data, "historical_data/binance", "register_test.json", register=True)

        # Verificar que se registró en el manifest
        # El ManifestManager se crea con la ruta del directorio del archivo
        mgr = ManifestManager(path.parent)
        records = mgr.get_all()
        # El hash usa la ruta relativa al directorio del archivo (no a temp_root)
        rel_path = path.name  # Solo el nombre del archivo
        assert rel_path in records
        assert records[rel_path].sha256 != ""
        assert records[rel_path].size_bytes > 0

    def test_save_json_atomic_on_os_replace_failure(self, temp_root, monkeypatch):
        """Si os.replace falla, el archivo original debe permanecer intacto."""
        import os

        # Crear archivo original primero
        original_data = {"valor": "original"}
        path = save_json(original_data, "historical_data/binance", "atomic_test.json")
        original_content = path.read_text(encoding="utf-8")

        # Hacer que os.replace falle
        original_replace = os.replace

        def failing_replace(src, dst):
            raise OSError("Simulated os.replace failure")

        monkeypatch.setattr(os, "replace", failing_replace)

        try:
            # Intentar guardar con datos nuevos - debe fallar
            new_data = {"valor": "nuevo"}
            try:
                save_json(new_data, "historical_data/binance", "atomic_test.json")
                assert False, "Debería haber lanzado StorageError"
            except StorageError:
                pass  # Esperado
        finally:
            monkeypatch.undo()

        # El archivo original debe permanecer intacto
        current_content = path.read_text(encoding="utf-8")
        assert current_content == original_content
        assert json.loads(current_content) == original_data

    def test_load_json_file_not_found(self, temp_root):
        """load_json en archivo inexistente debe lanzar FileNotFoundError."""
        try:
            load_json("historical_data/binance", "no_existe.json")
            assert False, "Debería haber lanzado FileNotFoundError"
        except FileNotFoundError:
            pass

    def test_load_json_corrupt_file(self, temp_root):
        """load_json en archivo corrupto debe lanzar StorageCorruptionError."""
        path = save_json({"valido": True}, "historical_data/binance", "corrupto.json")
        # Corromper el archivo
        path.write_text("{json mal formado}", encoding="utf-8")

        try:
            load_json("historical_data/binance", "corrupto.json")
            assert False, "Debería haber lanzado StorageCorruptionError"
        except StorageCorruptionError:
            pass

    def test_append_jsonl_appends_lines(self, temp_root):
        """append_jsonl debe agregar líneas JSON válidas."""
        # Guardar primera línea
        path = append_jsonl({"linea": 1}, "audit_logs", "test.jsonl")
        path = append_jsonl({"linea": 2}, "audit_logs", "test.jsonl")
        path = append_jsonl({"linea": 3}, "audit_logs", "test.jsonl")

        # Leer y verificar
        content = path.read_text(encoding="utf-8")
        lines = content.strip().split("\n")
        assert len(lines) == 3

        datos = [json.loads(l) for l in lines]
        assert datos[0]["linea"] == 1
        assert datos[1]["linea"] == 2
        assert datos[2]["linea"] == 3

    def test_path_traversal_rejected(self, temp_root):
        """save_json con '../evil.json' debe lanzar StorageSecurityError."""
        try:
            save_json({"malo": True}, "historical_data/binance", "../evil.json")
            assert False, "Debería haber lanzado StorageSecurityError"
        except StorageSecurityError:
            pass

    def test_path_traversal_with_dotdot(self, temp_root):
        """save_json con '../../etc/passwd' debe lanzar StorageSecurityError."""
        try:
            save_json({"malo": True}, "historical_data/binance", "../../etc/passwd")
            assert False, "Debería haber lanzado StorageSecurityError"
        except StorageSecurityError:
            pass

    def test_roundtrip_special_chars(self, temp_root):
        """save_json con caracteres especiales y dict anidado debe hacer roundtrip."""
        data = {
            "texto": "áéíóú ñ ü ¡¿",
            "anidado": {
                "nivel2": {
                    "valor": "español: café, piñata, jalapeño"
                }
            },
            "lista_con_especiales": ["café", "té", "chocolate"],
            "numero_con_decimales": 3.14159265358979,
            "booleano": True,
            "nulo": None,
        }

        path = save_json(data, "experiments/kaggle", "especiales.json")
        loaded = load_json("experiments/kaggle", "especiales.json")
        assert loaded == data
        assert loaded["texto"] == "áéíóú ñ ü ¡¿"
        assert loaded["anidado"]["nivel2"]["valor"] == "español: café, piñata, jalapeño"


# =============================================================================
# TESTS DE INTEGRITY / MANIFEST
# =============================================================================

class TestManifestManager:
    """Tests para ManifestManager."""

    def test_update_and_verify_ok(self, temp_root, manifest_mgr):
        """update seguido de verify debe retornar True y sin errores."""
        # Crear archivo y registrarlo
        path = temp_root / "test_file.txt"
        path.write_text("contenido de prueba", encoding="utf-8")

        manifest_mgr.update(path, "historical_data/binance")

        # Verificar
        valid, errors = manifest_mgr.verify("historical_data/binance")
        assert valid is True
        assert errors == []

    def test_update_detects_modified_file(self, temp_root, manifest_mgr):
        """update luego de modificar el archivo debe detectar hash distinto."""
        path = temp_root / "modificado.txt"
        path.write_text("contenido original", encoding="utf-8")

        manifest_mgr.update(path, "historical_data/binance")

        # Modificar el archivo
        path.write_text("contenido modificado", encoding="utf-8")

        valid, errors = manifest_mgr.verify("historical_data/binance")
        assert valid is False
        assert any("hash distinto" in e.lower() or "hash" in e.lower() for e in errors)

    def test_update_detects_deleted_file(self, temp_root, manifest_mgr):
        """update luego de borrar el archivo debe detectar que falta."""
        path = temp_root / "borrado.txt"
        path.write_text("será borrado", encoding="utf-8")

        manifest_mgr.update(path, "historical_data/binance")

        # Borrar el archivo
        path.unlink()

        valid, errors = manifest_mgr.verify("historical_data/binance")
        assert valid is False
        assert any("faltante" in e.lower() or "falta" in e.lower() for e in errors)

    def test_verify_clean_manifest(self, temp_root, manifest_mgr):
        """verify sin manipulaciones debe retornar True y lista vacía."""
        # Crear y registrar varios archivos
        for i in range(3):
            p = temp_root / f"archivo_{i}.txt"
            p.write_text(f"contenido {i}", encoding="utf-8")
            manifest_mgr.update(p, "historical_data/binance")

        valid, errors = manifest_mgr.verify("historical_data/binance")
        assert valid is True
        assert errors == []

    def test_remove_entry(self, temp_root, manifest_mgr):
        """remove debe eliminar la entrada del manifest."""
        path = temp_root / "para_borrar.txt"
        path.write_text("será borrado del manifest", encoding="utf-8")

        manifest_mgr.update(path, "historical_data/binance")
        assert path.name in manifest_mgr.get_all()

        manifest_mgr.remove(path)
        assert path.name not in manifest_mgr.get_all()


# =============================================================================
# TESTS DE INTEGRACIÓN
# =============================================================================

class TestIntegration:
    """Tests de integración entre módulos."""

    def test_save_json_registers_and_can_verify(self, temp_root):
        """save_json con register=True debe permitir verify después."""
        data = {"prueba": "integración"}
        path = save_json(data, "historical_data/binance", "integracion.json", register=True)

        # Verificar directamente en el archivo manifest
        manifest_path = path.parent / "manifest.json"
        assert manifest_path.exists()
        with open(manifest_path, "r") as f:
            manifest_data = json.load(f)
        rel_path = str(path.relative_to(temp_root)).replace("\\", "/")
        assert rel_path in manifest_data
        assert manifest_data[rel_path]["sha256"] != ""
        assert manifest_data[rel_path]["size_bytes"] > 0

    def test_save_json_without_register_not_in_manifest(self, temp_root):
        """save_json con register=False no debe aparecer en el manifest."""
        data = {"no": "registrar"}
        path = save_json(data, "historical_data/binance", "no_registro.json", register=False)

        rel_path = str(path.relative_to(temp_root)).replace("\\", "/")
        mgr = ManifestManager(path.parent)
        records = mgr.get_all()
        assert rel_path not in records