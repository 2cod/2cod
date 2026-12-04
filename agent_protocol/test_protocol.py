"""
Test Suite for Agent Protocol - Validates all 7 protocol rules.
Tests both valid and invalid messages for each rule.
"""

import pytest
import json
from datetime import datetime, timedelta, timezone
from agent_protocol.schemas import (
    Message, AgentID, MessageType, Evidence, ValidationStatus,
    Origin, Destination, Trace, Abstention, create_hypothesis_message,
    create_evaluation_message, create_risk_verdict_message
)
from agent_protocol.validate import ProtocolValidator, ValidationError
from agent_protocol.audit_log import AuditLog, audit_message, verify_audit_chain


# =============================================================================
# FIXTURES
# =============================================================================

@pytest.fixture
def valid_evidence():
    """Evidencia válida con estado VALIDATED."""
    return Evidence(
        source="binance_api",
        captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
        timeframe="1h",
        validation_status=ValidationStatus.VALIDATED,
        data_id="data_001"
    )


@pytest.fixture
def unvalidated_evidence():
    """Evidencia no validada."""
    return Evidence(
        source="test_source",
        captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
        timeframe="1h",
        validation_status=ValidationStatus.UNVALIDATED,
        data_id="data_002"
    )


@pytest.fixture
def stale_evidence():
    """Evidencia STALE."""
    return Evidence(
        source="test_source",
        captured_at=datetime.now(timezone.utc) - timedelta(days=2),
        timeframe="1h",
        validation_status=ValidationStatus.STALE,
        data_id="data_stale"
    )


@pytest.fixture
def contradictory_evidence():
    """Evidencia CONTRADICTORY."""
    return Evidence(
        source="test_source",
        captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
        timeframe="1h",
        validation_status=ValidationStatus.CONTRADICTORY,
        data_id="data_contra"
    )


# =============================================================================
# TESTS REGLA 1: evidence obligatorio para HYPOTHESIS, EVALUATION, CONTRADICTION
# =============================================================================

class TestRule1_EvidenceRequired:
    """Regla 1: evidence obligatorio para HYPOTHESIS, EVALUATION, CONTRADICTION."""

    def test_hypothesis_without_evidence_fails(self):
        """HYPOTHESIS sin evidence debe fallar."""
        from agent_protocol.schemas import Message, MessageType, Origin, Destination, Trace, AgentID
        msg = Message(
            origin=Origin(agent_id=AgentID.BRAIN),
            destination=Destination(agent_id=AgentID.JEV),
            message_type=MessageType.HYPOTHESIS,
            content={"hypothesis": "Test"},
            evidence=[],
            confidence=0.8,
            trace=Trace(workflow_id="wf_test")
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert not is_valid
        assert "Regla 1" in str(errors)

    def test_evaluation_without_evidence_fails(self):
        """EVALUATION sin evidence debe fallar."""
        from agent_protocol.schemas import Message, MessageType, Origin, Destination, Trace, AgentID
        msg = Message(
            origin=Origin(agent_id=AgentID.JEV),
            destination=Destination(agent_id=AgentID.AUDITOR),
            message_type=MessageType.EVALUATION,
            content={"evaluation": "Test"},
            evidence=[],
            confidence=0.8,
            trace=Trace(workflow_id="wf_test")
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert not is_valid
        assert "Regla 1" in str(errors)

    def test_contradiction_without_evidence_fails(self):
        """CONTRADICTION sin evidence debe fallar."""
        from agent_protocol.schemas import Message, MessageType, Origin, Destination, Trace, AgentID
        msg = Message(
            origin=Origin(agent_id=AgentID.AUDITOR),
            destination=Destination(agent_id=AgentID.BRAIN),
            message_type=MessageType.CONTRADICTION,
            content={"contradiction": "Test"},
            evidence=[],
            confidence=0.9,
            trace=Trace(workflow_id="wf_test")
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert not is_valid
        assert "Regla 1" in str(errors)

    def test_data_request_without_evidence_passes(self):
        """DATA_REQUEST sin evidence debe pasar (no requerido)."""
        from agent_protocol.schemas import Message, MessageType, Origin, Destination, Trace, AgentID
        msg = Message(
            origin=Origin(agent_id=AgentID.JEV),
            destination=Destination(agent_id=AgentID.BRAIN),
            message_type=MessageType.DATA_REQUEST,
            content={"request": "precio actual BTCUSDT"},
            evidence=[],
            confidence=0.5,
            trace=Trace(workflow_id="wf_test")
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert is_valid

    def test_final_recommendation_without_evidence_passes(self):
        """FINAL_RECOMMENDATION sin evidence pasa (no requerido)."""
        from agent_protocol.schemas import Message, MessageType, Origin, Destination, Trace, AgentID
        msg = Message(
            origin=Origin(agent_id=AgentID.COORDINATOR),
            destination=Destination(agent_id=AgentID.COORDINATOR),
            message_type=MessageType.FINAL_RECOMMENDATION,
            content={"recommendation": "COMPRAR"},
            evidence=[],
            confidence=0.95,
            trace=Trace(workflow_id="wf_test")
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert is_valid


# =============================================================================
# TESTS REGLA 2: abstention obligatoria si evidence no validada
# =============================================================================

class TestRule2_AbstentionRequired:
    """Regla 2: abstention obligatoria si evidence no validada."""

    def test_unvalidated_evidence_without_abstention_fails(self):
        """Evidencia UNVALIDATED sin abstention debe fallar."""
        unvalidated_ev = Evidence(
            source="test_source",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.UNVALIDATED,
            data_id="data_002"
        )
        from agent_protocol.schemas import Message, MessageType, Origin, Destination, Trace, AgentID
        msg = Message(
            origin=Origin(agent_id=AgentID.BRAIN),
            destination=Destination(agent_id=AgentID.JEV),
            message_type=MessageType.HYPOTHESIS,
            content={"hypothesis": "Test"},
            evidence=[unvalidated_ev],
            confidence=0.8,
            trace=Trace(workflow_id="wf_test")
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert not is_valid
        assert "Regla 2" in str(errors)

    def test_stale_evidence_without_abstention_fails(self):
        """Evidencia STALE sin abstention debe fallar."""
        stale_ev = Evidence(
            source="test",
            captured_at=datetime.now(timezone.utc) - timedelta(days=2),
            timeframe="1h",
            validation_status=ValidationStatus.STALE,
            data_id="data_stale"
        )
        from agent_protocol.schemas import Message, MessageType, Origin, Destination, Trace, AgentID
        msg = Message(
            origin=Origin(agent_id=AgentID.BRAIN),
            destination=Destination(agent_id=AgentID.JEV),
            message_type=MessageType.HYPOTHESIS,
            content={"hypothesis": "Test"},
            evidence=[stale_ev],
            confidence=0.8,
            trace=Trace(workflow_id="wf_test")
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert not is_valid
        assert "Regla 2" in str(errors)

    def test_contradictory_evidence_without_abstention_fails(self):
        """Evidencia CONTRADICTORY sin abstention debe fallar."""
        contra_ev = Evidence(
            source="test",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.CONTRADICTORY,
            data_id="data_contra"
        )
        from agent_protocol.schemas import Message, MessageType, Origin, Destination, Trace, AgentID
        msg = Message(
            origin=Origin(agent_id=AgentID.BRAIN),
            destination=Destination(agent_id=AgentID.JEV),
            message_type=MessageType.HYPOTHESIS,
            content={"hypothesis": "Test"},
            evidence=[contra_ev],
            confidence=0.8,
            trace=Trace(workflow_id="wf_test")
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert not is_valid
        assert "Regla 2" in str(errors)

    def test_unvalidated_evidence_with_abstention_passes(self):
        """Evidencia UNVALIDATED CON abstention debe pasar."""
        unvalidated_ev = Evidence(
            source="test_source",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.UNVALIDATED,
            data_id="data_002"
        )
        from agent_protocol.schemas import Message, MessageType, Origin, Destination, Trace, AgentID, Abstention
        msg = Message(
            origin=Origin(agent_id=AgentID.BRAIN),
            destination=Destination(agent_id=AgentID.JEV),
            message_type=MessageType.HYPOTHESIS,
            content={"hypothesis": "Test"},
            evidence=[unvalidated_ev],
            confidence=0.8,
            trace=Trace(workflow_id="wf_test"),
            abstention=Abstention(is_abstaining=True, reason="Datos no validados por motor de riesgos")
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert is_valid

    def test_stale_evidence_with_abstention_passes(self):
        """Evidencia STALE CON abstention pasa."""
        stale_ev = Evidence(
            source="test",
            captured_at=datetime.now(timezone.utc) - timedelta(days=2),
            timeframe="1h",
            validation_status=ValidationStatus.STALE,
            data_id="data_stale"
        )
        from agent_protocol.schemas import Message, MessageType, Origin, Destination, Trace, AgentID, Abstention
        msg = Message(
            origin=Origin(agent_id=AgentID.BRAIN),
            destination=Destination(agent_id=AgentID.JEV),
            message_type=MessageType.HYPOTHESIS,
            content={"hypothesis": "Test"},
            evidence=[stale_ev],
            confidence=0.8,
            trace=Trace(workflow_id="wf_test"),
            abstention=Abstention(is_abstaining=True, reason="Datos antiguos, requieren revalidación")
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert is_valid

    def test_validated_evidence_without_abstention_passes(self):
        """Evidencia VALIDATED sin abstention pasa (no requerida)."""
        from agent_protocol.schemas import create_hypothesis_message
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_hypothesis_message(
            agent=AgentID.BRAIN,
            hypothesis="BTCUSDT muestra convergencia RSI/EMA alcista",
            evidence_list=[ev],
            confidence=0.85,
            workflow_id="wf_test_001"
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert is_valid


# =============================================================================
# TESTS REGLA 3: captured_at nunca posterior al timestamp
# =============================================================================

class TestRule3_CapturedAtNotFuture:
    """Regla 3: captured_at nunca posterior al timestamp del mensaje."""

    def test_captured_at_future_fails(self):
        """captured_at en el futuro debe fallar."""
        future_ev = Evidence(
            source="test",
            captured_at=datetime.now(timezone.utc) + timedelta(hours=1),  # Futuro
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_future"
        )
        from agent_protocol.schemas import Message, MessageType, Origin, Destination, Trace, AgentID
        msg = Message(
            origin=Origin(agent_id=AgentID.BRAIN),
            destination=Destination(agent_id=AgentID.JEV),
            message_type=MessageType.HYPOTHESIS,
            content={"hypothesis": "Test"},
            evidence=[future_ev],
            confidence=0.8,
            trace=Trace(workflow_id="wf_test")
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert not is_valid
        assert "Regla 3" in str(errors)

    def test_captured_at_past_passes(self):
        """captured_at en el pasado pasa."""
        from agent_protocol.schemas import create_hypothesis_message
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_hypothesis_message(
            agent=AgentID.BRAIN,
            hypothesis="BTCUSDT muestra convergencia RSI/EMA alcista",
            evidence_list=[ev],
            confidence=0.85,
            workflow_id="wf_test_001"
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert is_valid

    def test_captured_at_equal_timestamp_passes(self):
        """captured_at igual al timestamp pasa."""
        now = datetime.now(timezone.utc)
        ev = Evidence(
            source="test",
            captured_at=now,
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_now"
        )
        from agent_protocol.schemas import Message, MessageType, Origin, Destination, Trace, AgentID
        msg = Message(
            origin=Origin(agent_id=AgentID.BRAIN),
            destination=Destination(agent_id=AgentID.JEV),
            message_type=MessageType.HYPOTHESIS,
            content={"hypothesis": "Test"},
            evidence=[ev],
            confidence=0.8,
            trace=Trace(workflow_id="wf_test"),
            timestamp=now
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert is_valid


# =============================================================================
# TESTS REGLA 4: confidence no sustituye validación motor de riesgos
# =============================================================================

class TestRule4_ConfidenceNotSubstitute:
    """Regla 4: confidence no sustituye validación motor de riesgos."""

    def test_confidence_1_without_abstention_fails(self):
        """Confidence 1.0 sin abstention en HYPOTHESIS falla."""
        from agent_protocol.schemas import create_hypothesis_message
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_hypothesis_message(
            agent=AgentID.BRAIN,
            hypothesis="Test",
            evidence_list=[ev],
            confidence=1.0,  # Certeza absoluta
            workflow_id="wf_test"
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert not is_valid
        assert "Regla 4" in str(errors)

    def test_confidence_1_with_abstention_passes(self):
        """Confidence 1.0 CON abstention explicativa pasa."""
        from agent_protocol.schemas import create_hypothesis_message
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_hypothesis_message(
            agent=AgentID.BRAIN,
            hypothesis="Test",
            evidence_list=[ev],
            confidence=1.0,
            workflow_id="wf_test"
        )
        msg = Message(
            origin=msg.origin,
            destination=msg.destination,
            message_type=msg.message_type,
            content=msg.content,
            evidence=msg.evidence,
            confidence=msg.confidence,
            abstention=Abstention(is_abstaining=True, pre_validation_exemption=True, reason="Pre-validación por motor de riesgos externo"),
            trace=msg.trace,
            message_id=msg.message_id,
            timestamp=msg.timestamp,
            schema_version=msg.schema_version
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert is_valid

    def test_confidence_normal_passes(self):
        """Confidence normal (0.8) pasa."""
        from agent_protocol.schemas import create_hypothesis_message
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_hypothesis_message(
            agent=AgentID.BRAIN,
            hypothesis="BTCUSDT muestra convergencia RSI/EMA alcista",
            evidence_list=[ev],
            confidence=0.85,
            workflow_id="wf_test_001"
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert is_valid


# =============================================================================
# TESTS REGLA 5: solo RISK_ENGINE emite RISK_VERDICT
# =============================================================================

class TestRule5_AuthorizedSenders:
    """Regla 5: solo agentes autorizados para ciertos tipos."""

    def test_risk_verdict_from_brain_fails(self):
        """RISK_VERDICT desde BRAIN debe fallar."""
        from agent_protocol.schemas import create_risk_verdict_message
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_risk_verdict_message(
            verdict="APROBADO",
            evidence_list=[ev],
            confidence=0.9,
            workflow_id="wf_test"
        )
        msg = Message(
            origin=Origin(agent_id=AgentID.BRAIN),
            destination=msg.destination,
            message_type=msg.message_type,
            content=msg.content,
            evidence=msg.evidence,
            confidence=msg.confidence,
            abstention=msg.abstention,
            trace=msg.trace,
            message_id=msg.message_id,
            timestamp=msg.timestamp,
            schema_version=msg.schema_version
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert not is_valid
        assert "Regla 5" in str(errors)

    def test_risk_verdict_from_jev_fails(self):
        """RISK_VERDICT desde JEV debe fallar."""
        from agent_protocol.schemas import create_risk_verdict_message
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_risk_verdict_message(
            verdict="APROBADO",
            evidence_list=[ev],
            confidence=0.9,
            workflow_id="wf_test"
        )
        msg = Message(
            origin=Origin(agent_id=AgentID.JEV),
            destination=msg.destination,
            message_type=msg.message_type,
            content=msg.content,
            evidence=msg.evidence,
            confidence=msg.confidence,
            abstention=msg.abstention,
            trace=msg.trace,
            message_id=msg.message_id,
            timestamp=msg.timestamp,
            schema_version=msg.schema_version
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert not is_valid
        assert "Regla 5" in str(errors)

    def test_risk_verdict_from_risk_engine_passes(self):
        """RISK_VERDICT desde RISK_ENGINE pasa."""
        from agent_protocol.schemas import create_risk_verdict_message
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_risk_verdict_message(
            verdict="APROBADO",
            evidence_list=[ev],
            confidence=0.9,
            workflow_id="wf_test"
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert is_valid

    def test_final_recommendation_to_coordinator_passes(self):
        """FINAL_RECOMMENDATION a COORDINATOR pasa."""
        from agent_protocol.schemas import Message, MessageType, Origin, Destination, Trace, AgentID
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = Message(
            origin=Origin(agent_id=AgentID.COORDINATOR),
            destination=Destination(agent_id=AgentID.COORDINATOR),
            message_type=MessageType.FINAL_RECOMMENDATION,
            content={"recommendation": "COMPRAR"},
            evidence=[ev],
            confidence=0.95,
            trace=Trace(workflow_id="wf_test")
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert is_valid


# =============================================================================
# TESTS REGLA 6: write-ahead log (message_id existe)
# =============================================================================

class TestRule6_MessageIdExists:
    """Regla 6: message_id debe existir para write-ahead log."""

    def test_missing_message_id_fails(self):
        """message_id vacío debe fallar."""
        from agent_protocol.schemas import Message, MessageType, Origin, Destination, Trace, AgentID
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = Message(
            origin=Origin(agent_id=AgentID.BRAIN),
            destination=Destination(agent_id=AgentID.JEV),
            message_type=MessageType.HYPOTHESIS,
            content={"hypothesis": "Test"},
            evidence=[ev],
            confidence=0.8,
            trace=Trace(workflow_id="wf_test"),
            message_id=""
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert not is_valid
        assert "Regla 6" in str(errors)

    def test_valid_message_id_passes(self):
        """message_id UUID válido pasa."""
        from agent_protocol.schemas import create_hypothesis_message
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_hypothesis_message(
            agent=AgentID.BRAIN,
            hypothesis="BTCUSDT muestra convergencia RSI/EMA alcista",
            evidence_list=[ev],
            confidence=0.85,
            workflow_id="wf_test_001"
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert is_valid


# =============================================================================
# TESTS REGLA 7: inmutabilidad (parent_message_id válido)
# =============================================================================

class TestRule7_Immutability:
    """Regla 7: inmutabilidad - parent_message_id válido."""

    def test_invalid_parent_message_id_fails(self):
        """parent_message_id inválido debe fallar."""
        from agent_protocol.schemas import create_hypothesis_message
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_hypothesis_message(
            agent=AgentID.BRAIN,
            hypothesis="Test",
            evidence_list=[ev],
            confidence=0.8,
            workflow_id="wf_test",
            parent_id="invalid-id"
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert not is_valid
        assert "Regla 7" in str(errors)

    def test_valid_parent_message_id_passes(self):
        """parent_message_id UUID válido pasa."""
        from agent_protocol.schemas import create_hypothesis_message
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_hypothesis_message(
            agent=AgentID.BRAIN,
            hypothesis="Test",
            evidence_list=[ev],
            confidence=0.8,
            workflow_id="wf_test",
            parent_id="550e8400-e29b-41d4-a716-446655440000"
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert is_valid

    def test_no_parent_message_id_passes(self):
        """Sin parent_message_id pasa (primer mensaje)."""
        from agent_protocol.schemas import create_hypothesis_message
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_hypothesis_message(
            agent=AgentID.BRAIN,
            hypothesis="BTCUSDT muestra convergencia RSI/EMA alcista",
            evidence_list=[ev],
            confidence=0.85,
            workflow_id="wf_test_001"
        )
        is_valid, errors = ProtocolValidator.validate(msg)
        assert is_valid


# =============================================================================
# TESTS AUDIT LOG: write-ahead + hash chaining
# =============================================================================

class TestAuditLog:
    """Tests del log de auditoría con hash encadenado."""

    def test_append_creates_record(self, tmp_path):
        """Append crea registro con hash correcto."""
        from agent_protocol.schemas import create_hypothesis_message
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_hypothesis_message(
            agent=AgentID.BRAIN,
            hypothesis="BTCUSDT muestra convergencia RSI/EMA alcista",
            evidence_list=[ev],
            confidence=0.85,
            workflow_id="wf_test_001"
        )
        log = AuditLog(log_dir=str(tmp_path / "audit"))
        record = log.append(msg)

        assert record.index == 1
        assert record.message_id == msg.message_id
        assert record.previous_hash == "0" * 64
        assert len(record.record_hash) == 64

    def test_chain_integrity_multiple_records(self, valid_evidence, tmp_path):
        """Múltiples registros mantienen cadena de hashes."""
        from agent_protocol.schemas import create_hypothesis_message
        log = AuditLog(log_dir=str(tmp_path / "audit2"))

        # Crear 3 mensajes
        for i in range(3):
            ev = Evidence(
                source=f"source_{i}",
                captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
                timeframe="1h",
                validation_status=ValidationStatus.VALIDATED,
                data_id=f"data_{i}"
            )
            msg = create_hypothesis_message(
                agent=AgentID.BRAIN,
                hypothesis=f"Hipótesis {i}",
                evidence_list=[ev],
                confidence=0.8,
                workflow_id="wf_test"
            )
            log.append(msg)

        # Verificar cadena
        valid, errors = log.verify_chain()
        assert valid, f"Errores en cadena: {errors}"

    def test_tamper_detection(self, valid_evidence, tmp_path):
        """Modificación de registro histórico detectada."""
        from agent_protocol.schemas import create_hypothesis_message
        log = AuditLog(log_dir=str(tmp_path / "audit3"))
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_hypothesis_message(
            agent=AgentID.BRAIN,
            hypothesis="Test",
            evidence_list=[ev],
            confidence=0.8,
            workflow_id="wf_test"
        )
        log.append(msg)

        # Modificar archivo directamente (simular manipulación)
        with open(log.log_file, "r") as f:
            lines = f.readlines()
        # Corromper primer registro
        corrupted = lines[0].replace('"index": 1', '"index": 999')
        lines[0] = corrupted
        with open(log.log_file, "w") as f:
            f.writelines(lines)

        # Verificar debe detectar corrupción
        valid, errors = log.verify_chain()
        assert not valid
        assert any("hash del registro no coincide" in e or "ruptura en cadena" in e for e in errors)

    def test_audit_message_function(self, tmp_path):
        """Función audit_message registra correctamente."""
        from agent_protocol.schemas import create_hypothesis_message
        import agent_protocol.audit_log as audit_module
        original_log = audit_module._global_audit_log
        audit_module._global_audit_log = AuditLog(log_dir=str(tmp_path / "audit_global"))

        try:
            ev = Evidence(
                source="binance_api",
                captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
                timeframe="1h",
                validation_status=ValidationStatus.VALIDATED,
                data_id="data_001"
            )
            msg = create_hypothesis_message(
                agent=AgentID.BRAIN,
                hypothesis="Test",
                evidence_list=[ev],
                confidence=0.8,
                workflow_id="wf_test"
            )
            record = audit_message(msg)
            assert record.index == 1
        finally:
            audit_module._global_audit_log = original_log

    def test_verify_chain_empty_log(self, tmp_path):
        """Log vacío verifica como válido."""
        log = AuditLog(log_dir=str(tmp_path / "audit_empty"))
        valid, errors = log.verify_chain()
        assert valid


# =============================================================================
# TESTS FIX 1: parent_message_id debe existir en el log
# =============================================================================

class TestRule7_ParentMessageExists:
    """FIX 1: parent_message_id debe existir en el log de auditoría."""

    def test_append_with_nonexistent_parent_raises(self, tmp_path):
        """Append con parent_message_id inexistente debe lanzar ValueError."""
        from agent_protocol.schemas import create_hypothesis_message
        log = AuditLog(log_dir=str(tmp_path / "audit_fix1"))
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_hypothesis_message(
            agent=AgentID.BRAIN,
            hypothesis="Test con parent inexistente",
            evidence_list=[ev],
            confidence=0.8,
            workflow_id="wf_test",
            parent_id="nonexistent-uuid-1234"
        )
        try:
            log.append(msg)
            assert False, "Debería haber lanzado ValueError"
        except ValueError as e:
            assert "no existe en el log" in str(e)

    def test_append_with_existent_parent_passes(self, tmp_path):
        """Append con parent_message_id existente debe pasar."""
        from agent_protocol.schemas import create_hypothesis_message
        log = AuditLog(log_dir=str(tmp_path / "audit_fix1b"))
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        parent_msg = create_hypothesis_message(
            agent=AgentID.BRAIN,
            hypothesis="Mensaje padre",
            evidence_list=[ev],
            confidence=0.8,
            workflow_id="wf_test"
        )
        log.append(parent_msg)

        child_msg = create_hypothesis_message(
            agent=AgentID.JEV,
            hypothesis="Mensaje hijo",
            evidence_list=[ev],
            confidence=0.8,
            workflow_id="wf_test",
            parent_id=parent_msg.message_id
        )
        record = log.append(child_msg)
        assert record.index == 2

    def test_append_without_parent_passes(self, tmp_path):
        """Append sin parent_message_id debe pasar."""
        from agent_protocol.schemas import create_hypothesis_message
        log = AuditLog(log_dir=str(tmp_path / "audit_fix1c"))
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_hypothesis_message(
            agent=AgentID.BRAIN,
            hypothesis="Mensaje sin padre",
            evidence_list=[ev],
            confidence=0.8,
            workflow_id="wf_test"
        )
        record = log.append(msg)
        assert record.index == 1


# =============================================================================
# TESTS FIX 2: verify_chain con start_index > 1
# =============================================================================

class TestFix2_VerifyChainPartial:
    """FIX 2: verify_chain(start_index=N) debe leer registro anterior como prev_hash."""

    def test_verify_chain_from_index_3_valid(self, tmp_path):
        """verify_chain(start_index=3) con 5 registros debe ser válido (sin falsa ruptura)."""
        from agent_protocol.schemas import create_hypothesis_message
        log = AuditLog(log_dir=str(tmp_path / "audit_fix2"))

        # Crear 5 registros
        for i in range(5):
            ev = Evidence(
                source=f"source_{i}",
                captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
                timeframe="1h",
                validation_status=ValidationStatus.VALIDATED,
                data_id=f"data_{i}"
            )
            msg = create_hypothesis_message(
                agent=AgentID.BRAIN,
                hypothesis=f"Hipótesis {i}",
                evidence_list=[ev],
                confidence=0.8,
                workflow_id="wf_test"
            )
            log.append(msg)

        # verify_chain(start_index=3) debe ser válido
        valid, errors = log.verify_chain(start_index=3)
        assert valid, f"verify_chain(start_index=3) debería ser válido: {errors}"

    def test_verify_chain_start_index_3_with_tampered_record_3(self, tmp_path):
        """verify_chain(start_index=3) tras manipular registro 3 debe detectar corrupción."""
        from agent_protocol.schemas import create_hypothesis_message
        log = AuditLog(log_dir=str(tmp_path / "audit_fix2b"))

        # Crear 5 registros
        for i in range(5):
            ev = Evidence(
                source=f"source_{i}",
                captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
                timeframe="1h",
                validation_status=ValidationStatus.VALIDATED,
                data_id=f"data_{i}"
            )
            msg = create_hypothesis_message(
                agent=AgentID.BRAIN,
                hypothesis=f"Hipótesis {i}",
                evidence_list=[ev],
                confidence=0.8,
                workflow_id="wf_test"
            )
            log.append(msg)

        # Modificar el payload_hash del tercer registro (tercera línea en el archivo)
        with open(log.log_file, "r") as f:
            lines = f.readlines()
        import json as json_mod
        record = json_mod.loads(lines[2])
        record["payload_hash"] = "tampered_" + record["payload_hash"]
        lines[2] = json_mod.dumps(record, sort_keys=True) + "\n"
        with open(log.log_file, "w") as f:
            f.writelines(lines)

        # verify_chain(start_index=3) debe detectar la corrupción
        valid, errors = log.verify_chain(start_index=3)
        assert not valid, f"verify_chain(start_index=3) debería detectar corrupción: {errors}"
        assert any("hash del registro no coincide" in e for e in errors), f"Error esperado: {errors}"

    def test_verify_chain_from_index_1_valid(self, tmp_path):
        """verify_chain(start_index=1) debe ser válido (equivalente a verify_chain())."""
        from agent_protocol.schemas import create_hypothesis_message
        log = AuditLog(log_dir=str(tmp_path / "audit_fix2c"))

        for i in range(3):
            ev = Evidence(
                source=f"source_{i}",
                captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
                timeframe="1h",
                validation_status=ValidationStatus.VALIDATED,
                data_id=f"data_{i}"
            )
            msg = create_hypothesis_message(
                agent=AgentID.BRAIN,
                hypothesis=f"Hipótesis {i}",
                evidence_list=[ev],
                confidence=0.8,
                workflow_id="wf_test"
            )
            log.append(msg)

        valid, errors = log.verify_chain(start_index=1)
        assert valid, f"verify_chain(start_index=1) debería ser válido: {errors}"

    def test_verify_chain_start_index_1_equal_full(self, tmp_path):
        """verify_chain(start_index=1) debe ser igual a verify_chain()."""
        from agent_protocol.schemas import create_hypothesis_message
        log = AuditLog(log_dir=str(tmp_path / "audit_fix2d"))

        for i in range(3):
            ev = Evidence(
                source=f"source_{i}",
                captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
                timeframe="1h",
                validation_status=ValidationStatus.VALIDATED,
                data_id=f"data_{i}"
            )
            msg = create_hypothesis_message(
                agent=AgentID.BRAIN,
                hypothesis=f"Hipótesis {i}",
                evidence_list=[ev],
                confidence=0.8,
                workflow_id="wf_test"
            )
            log.append(msg)

        valid_1, errors_1 = log.verify_chain(start_index=1)
        valid_all, errors_all = log.verify_chain()
        assert valid_1 == valid_all
        assert errors_1 == errors_all


# =============================================================================
# TESTS FIX 5: modelo congelado (frozen=True)
# =============================================================================

class TestFix5_FrozenModel:
    """FIX 5: Mensaje congelado no debe permitir mutación post-creación."""

    def test_message_is_frozen(self):
        """Intentar mutar un Message congelado debe lanzar ValidationError."""
        from agent_protocol.schemas import create_hypothesis_message
        ev = Evidence(
            source="binance_api",
            captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
            timeframe="1h",
            validation_status=ValidationStatus.VALIDATED,
            data_id="data_001"
        )
        msg = create_hypothesis_message(
            agent=AgentID.BRAIN,
            hypothesis="Test",
            evidence_list=[ev],
            confidence=0.8,
            workflow_id="wf_test"
        )
        from pydantic import ValidationError
        try:
            msg.confidence = 0.99
            assert False, "Debería haber lanzado ValidationError"
        except Exception as e:
            assert "frozen" in str(type(e).__name__) or "frozen" in str(e).lower(), f"Esperaba ValidationError, got {type(e).__name__}: {e}"

    def test_audit_record_is_frozen(self):
        """AuditRecord congelado no debe permitir mutación."""
        import agent_protocol.audit_log as audit_module
        record = audit_module.AuditRecord(
            index=1,
            timestamp=datetime.now(timezone.utc).isoformat(),
            message_id="test-id",
            message_type="TEST",
            origin_agent="BRAIN",
            destination_agent="JEV",
            payload_hash="abc123",
            previous_hash="0" * 64,
            record_hash="xyz789",
            metadata={}
        )
        try:
            record.message_id = "new-id"
            assert False, "Debería haber lanzado FrozenInstanceError"
        except Exception as e:
            assert "frozen" in str(type(e).__name__).lower() or "frozen" in str(e).lower(), f"Esperaba FrozenInstanceError, got {type(e).__name__}: {e}"


# =============================================================================
# INTEGRATION TESTS
# =============================================================================

class TestIntegration:
    """Tests de integración completos."""

    def test_full_workflow_valid(self, tmp_path):
        """Flujo completo válido: BRAIN -> JEV -> AUDITOR -> RISK_ENGINE."""
        from agent_protocol.audit_log import audit_message, AuditLog

        # Usar un AuditLog dedicado para este test
        test_log = AuditLog(log_dir=str(tmp_path / "audit_workflow"))

        # Reemplazar global temporalmente
        import agent_protocol.audit_log as audit_module
        original_log = audit_module._global_audit_log
        audit_module._global_audit_log = test_log

        try:
            ev = Evidence(
                source="binance_api",
                captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
                timeframe="1h",
                validation_status=ValidationStatus.VALIDATED,
                data_id="data_001"
            )

            # 1. BRAIN emite HYPOTHESIS
            hyp = create_hypothesis_message(
                agent=AgentID.BRAIN,
                hypothesis="BTCUSDT tendencia alcista",
                evidence_list=[ev],
                confidence=0.85,
                workflow_id="wf_integration_001"
            )
            audit_message(hyp)

            # 2. JEV emite EVALUATION
            eval_msg = Message(
                origin=Origin(agent_id=AgentID.JEV),
                destination=Destination(agent_id=AgentID.AUDITOR),
                message_type=MessageType.EVALUATION,
                content={"evaluation": "Confirmado: RSI 1h y 4h en zona de compra"},
                evidence=[ev],
                confidence=0.8,
                trace=Trace(workflow_id="wf_integration_001", parent_message_id=hyp.message_id)
            )
            audit_message(eval_msg)

            # 3. RISK_ENGINE emite RISK_VERDICT
            verdict = create_risk_verdict_message(
                verdict="APROBADO: riesgo controlado, SL/TP definidos",
                evidence_list=[ev],
                confidence=0.9,
                workflow_id="wf_integration_001",
                parent_id=eval_msg.message_id
            )
            audit_message(verdict)

            # Verificar cadena completa
            valid, errors = test_log.verify_chain()
            assert valid, f"Errores en workflow: {errors}"
            assert test_log._index == 3
        finally:
            audit_module._global_audit_log = original_log


# =============================================================================
# MAIN
# =============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])