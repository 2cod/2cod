"""
Agent Protocol Audit Log - Write-ahead log with chained hashes.
Append-only log with hash chaining for tamper detection.
"""

import os
import json
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
from dataclasses import dataclass, asdict
from agent_protocol.schemas import Message


@dataclass(frozen=True)
class AuditRecord:
    """Registro de auditoría inmutable con hash encadenado."""
    index: int                              # Número de secuencia
    timestamp: str                          # ISO8601 UTC
    message_id: str                         # UUID del mensaje
    message_type: str                       # Tipo de mensaje
    origin_agent: str                       # Agente origen
    destination_agent: str                  # Agente destino
    payload_hash: str                       # SHA256 del mensaje completo
    previous_hash: str                      # Hash del registro anterior (cadena)
    record_hash: str                        # SHA256 de este registro (incluye previous_hash)
    metadata: Dict[str, Any]                # Metadatos adicionales

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)

    @staticmethod
    def from_json(json_str: str) -> "AuditRecord":
        data = json.loads(json_str)
        return AuditRecord(**data)


class AuditLog:
    """
    Log de auditoría append-only con hash encadenado.
    Cada registro incluye hash del anterior para detectar modificación retroactiva.
    """

    def __init__(self, log_dir: str = "D:/binance_backtest_data/audit_logs"):
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.log_file = self.log_dir / "audit_log.jsonl"
        self.index_file = self.log_dir / "audit_index.json"

        # Estado interno
        self._last_hash: str = "0" * 64  # Genesis hash
        self._index: int = 0
        self._loaded: bool = False

    def _load_state(self):
        """Carga el estado desde el índice si existe."""
        if self._loaded:
            return

        if self.index_file.exists():
            try:
                with open(self.index_file, "r") as f:
                    index_data = json.load(f)
                self._index = index_data.get("last_index", 0)
                self._last_hash = index_data.get("last_hash", "0" * 64)
            except Exception:
                self._index = 0
                self._last_hash = "0" * 64
        self._loaded = True

    def _save_state(self):
        """Guarda el estado en el índice."""
        index_data = {
            "last_index": self._index,
            "last_hash": self._last_hash,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }
        with open(self.index_file, "w") as f:
            json.dump(index_data, f)

    def _compute_message_hash(self, message: Message) -> str:
        """Calcula SHA256 del mensaje completo (determinista)."""
        # Serializar mensaje de forma determinista
        msg_dict = message.model_dump(mode="json")
        # Ordenar claves para determinismo
        json_str = json.dumps(msg_dict, sort_keys=True, default=str)
        return hashlib.sha256(json_str.encode()).hexdigest()

    def _compute_record_hash(self, record: AuditRecord) -> str:
        """Calcula hash del registro (incluye previous_hash para cadena)."""
        # Excluir record_hash del cálculo
        data = asdict(record)
        data.pop("record_hash", None)
        json_str = json.dumps(data, sort_keys=True, default=str)
        return hashlib.sha256(json_str.encode()).hexdigest()

    def append(self, message: Message) -> AuditRecord:
        """
        Registra un mensaje en el log de auditoría (write-ahead).
        Retorna el registro creado.
        FIX 1: Verifica que parent_message_id exista en el log antes de append.
        FIX 2: Calcula record_hash ANTES de crear la instancia congelada (no mutación post-creación).
        """
        self._load_state()

        # FIX 1: Validar parent_message_id existe en el log
        if message.trace.parent_message_id:
            parent_records = self.get_records_by_message_id(message.trace.parent_message_id)
            if not parent_records:
                raise ValueError(f"FIX 1: parent_message_id {message.trace.parent_message_id} no existe en el log de auditoría")

        # Calcular hash del mensaje
        payload_hash = self._compute_message_hash(message)

        # Crear registro con todos los valores listos para calcular el hash antes de instanciar
        self._index += 1
        record_data = {
            "index": self._index,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "message_id": message.message_id,
            "message_type": message.message_type.value,
            "origin_agent": message.origin.agent_id.value,
            "destination_agent": message.destination.agent_id.value,
            "payload_hash": payload_hash,
            "previous_hash": self._last_hash,
            "record_hash": "",  # placeholder para el cálculo del hash del registro
            "metadata": {
                "schema_version": message.schema_version,
                "confidence": message.confidence,
                "workflow_id": message.trace.workflow_id,
                "parent_message_id": message.trace.parent_message_id
            }
        }

        # Calcular hash del registro (incluye previous_hash, excluye record_hash)
        record_data["record_hash"] = self._compute_record_hash(AuditRecord(**record_data))

        # Crear instancia congelada con record_hash ya calculado
        record = AuditRecord(**record_data)

        # Verificar integridad de la cadena
        if record.previous_hash != self._last_hash:
            raise ValueError(f"Ruptura en cadena de hashes: expected {self._last_hash}, got {record.previous_hash}")

        # Escribir en archivo (append-only)
        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write(record.to_json() + "\n")

        # Actualizar estado
        self._last_hash = record.record_hash
        self._save_state()

        return record

    def verify_chain(self, start_index: int = 1, end_index: Optional[int] = None) -> Tuple[bool, List[str]]:
        """
        Verifica la integridad completa de la cadena de hashes.
        Retorna (es_válida, lista_de_errores).
        FIX 2: Maneja correctamente start_index > 1 leyendo el registro anterior para obtener prev_hash correcto.
        """
        errors = []
        if not self.log_file.exists():
            return True, ["Log vacío, cadena válida"]

        self._load_state()
        end_idx = end_index or self._index

        # FIX 2: Si start_index > 1, leer el registro anterior para obtener el prev_hash correcto
        prev_hash = "0" * 64
        if start_index > 1:
            prev_record = self.get_record(start_index - 1)
            if not prev_record:
                return False, [f"FIX 2: No se puede verificar desde start_index={start_index} porque el registro {start_index - 1} no existe"]
            prev_hash = prev_record.record_hash

        with open(self.log_file, "r", encoding="utf-8") as f:
            for line_num, line in enumerate(f, 1):
                if line_num < start_index:
                    continue
                if end_index and line_num > end_index:
                    break

                try:
                    record = AuditRecord.from_json(line.strip())
                except json.JSONDecodeError as e:
                    errors.append(f"Línea {line_num}: JSON inválido - {e}")
                    continue

                # Verificar hash del registro
                expected_hash = self._compute_record_hash(record)
                if record.record_hash != expected_hash:
                    errors.append(f"Línea {line_num} (idx {record.index}): hash del registro no coincide")

                # Verificar cadena
                if record.previous_hash != prev_hash:
                    errors.append(f"Línea {line_num} (idx {record.index}): ruptura en cadena - expected {prev_hash}, got {record.previous_hash}")

                prev_hash = record.record_hash

                if end_index and record.index >= end_index:
                    break

        # Verificar que el último hash coincide con el estado
        if prev_hash != self._last_hash:
            errors.append(f"Hash final no coincide con estado guardado: log={prev_hash}, state={self._last_hash}")

        return len(errors) == 0, errors

    def get_record(self, index: int) -> Optional[AuditRecord]:
        """Obtiene un registro por índice (1-based)."""
        if not self.log_file.exists() or index < 1 or index > self._index:
            return None

        with open(self.log_file, "r", encoding="utf-8") as f:
            for line_num, line in enumerate(f, 1):
                if line_num == index:
                    return AuditRecord.from_json(line.strip())
        return None

    def get_records_by_message_id(self, message_id: str) -> List[AuditRecord]:
        """Busca registros por message_id."""
        results = []
        if not self.log_file.exists():
            return results

        with open(self.log_file, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    record = AuditRecord.from_json(line.strip())
                    if record.message_id == message_id:
                        results.append(record)
                except json.JSONDecodeError:
                    continue
        return results

    def get_records_by_workflow(self, workflow_id: str) -> List[AuditRecord]:
        """Busca registros por workflow_id."""
        results = []
        if not self.log_file.exists():
            return results

        with open(self.log_file, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    record = AuditRecord.from_json(line.strip())
                    if record.metadata.get("workflow_id") == workflow_id:
                        results.append(record)
                except json.JSONDecodeError:
                    continue
        return results

    def get_stats(self) -> Dict[str, Any]:
        """Estadísticas del log."""
        return {
            "total_records": self._index,
            "last_hash": self._last_hash,
            "log_file_size_mb": round(self.log_file.stat().st_size / (1024 * 1024), 2) if self.log_file.exists() else 0,
            "log_file": str(self.log_file)
        }


# Instancia global para uso sencillo
_global_audit_log: Optional["AuditLog"] = None


def get_audit_log() -> "AuditLog":
    """Obtiene la instancia global del log de auditoría."""
    global _global_audit_log
    if _global_audit_log is None:
        _global_audit_log = AuditLog()
    return _global_audit_log


def audit_message(message: Message) -> AuditRecord:
    """
    Función de conveniencia: registra un mensaje en el log global.
    Debe llamarse ANTES de entregar el mensaje al destino (write-ahead).
    """
    log = get_audit_log()
    return log.append(message)


def verify_audit_chain() -> Tuple[bool, List[str]]:
    """Verifica la cadena completa del log global."""
    log = get_audit_log()
    return log.verify_chain()