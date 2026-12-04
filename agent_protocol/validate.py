"""
Agent Protocol Validator - Enforces the 7 protocol rules.
Separated from schemas for clear separation of concerns.
"""

from datetime import datetime, timezone
from typing import List, Optional, Tuple
from agent_protocol.schemas import (
    Message, MessageType, AgentID, Evidence, ValidationStatus, Abstention
)


class ValidationError(Exception):
    """Excepción para errores de validación del protocolo."""
    def __init__(self, rule: str, message: str):
        self.rule = rule
        self.message = message
        super().__init__(f"[Regla {rule}] {message}")


class ProtocolValidator:
    """
    Validador estricto del protocolo de comunicación entre agentes.
    Aplica las 7 reglas del protocolo de forma independiente a los schemas Pydantic.
    """

    @staticmethod
    def validate(message: Message) -> Tuple[bool, List[str]]:
        """
        Valida un mensaje contra las 7 reglas del protocolo.
        Retorna (es_válido, lista_de_errores).
        """
        errors = []

        # Regla 1: evidence obligatorio para HYPOTHESIS, EVALUATION, CONTRADICTION
        if not ProtocolValidator._validate_rule1(message):
            errors.append("Regla 1: evidence obligatorio para HYPOTHESIS, EVALUATION, CONTRADICTION")

        # Regla 2: abstention obligatoria si evidencia no validada
        if not ProtocolValidator._validate_rule2(message):
            errors.append("Regla 2: evidence no validada requiere abstention.is_abstaining=true con reason")

        # Regla 3: captured_at nunca posterior al timestamp
        if not ProtocolValidator._validate_rule3(message):
            errors.append("Regla 3: evidence captured_at no puede ser posterior al timestamp del mensaje")

        # Regla 4: confidence no sustituye validación motor de riesgos
        if not ProtocolValidator._validate_rule4(message):
            errors.append("Regla 4: confidence no sustituye validación del motor de riesgos")

        # Regla 5: solo RISK_ENGINE emite RISK_VERDICT
        if not ProtocolValidator._validate_rule5(message):
            errors.append("Regla 5: solo RISK_ENGINE puede emitir RISK_VERDICT; solo COORDINATOR recibe FINAL_RECOMMENDATION")

        # Regla 6: write-ahead log (se valida en audit_log, aquí verificamos que message_id existe)
        if not ProtocolValidator._validate_rule6(message):
            errors.append("Regla 6: message_id debe existir para write-ahead log")

        # Regla 7: inmutabilidad (se valida en audit_log, aquí verificamos trace.parent_message_id)
        if not ProtocolValidator._validate_rule7(message):
            errors.append("Regla 7: trace.parent_message_id debe referenciar mensaje existente (verificar en audit_log)")

        return len(errors) == 0, errors

    @staticmethod
    def _validate_rule1(message: Message) -> bool:
        """Regla 1: evidence obligatorio para HYPOTHESIS, EVALUATION, CONTRADICTION."""
        if message.message_type in (MessageType.HYPOTHESIS, MessageType.EVALUATION, MessageType.CONTRADICTION):
            return len(message.evidence) > 0
        return True  # Otros tipos pueden no tener evidence

    @staticmethod
    def _validate_rule2(message: Message) -> bool:
        """Regla 2: abstention obligatoria si evidence no validada."""
        if not message.evidence:
            return True

        has_unvalidated = any(
            e.validation_status != ValidationStatus.VALIDATED
            for e in message.evidence
        )

        if has_unvalidated:
            # Debe tener abstention.is_abstaining=True y reason no vacío
            return (
                message.abstention.is_abstaining is True
                and message.abstention.reason is not None
                and len(message.abstention.reason.strip()) > 0
            )
        return True

    @staticmethod
    def _validate_rule3(message: Message) -> bool:
        """Regla 3: captured_at nunca posterior al timestamp del mensaje."""
        for ev in message.evidence:
            # Asegurar que ambos son timezone-aware para comparación
            captured = ev.captured_at
            msg_ts = message.timestamp

            # Normalizar a UTC si son naive
            if captured.tzinfo is None:
                captured = captured.replace(tzinfo=timezone.utc)
            if msg_ts.tzinfo is None:
                msg_ts = msg_ts.replace(tzinfo=timezone.utc)

            if captured > msg_ts:
                return False
        return True

    @staticmethod
    def _validate_rule4(message: Message) -> bool:
        """
        FIX 3: Regla 4: confidence no sustituye validación motor de riesgos.
        Verificación: si message_type requiere validación de riesgos (HYPOTHESIS, EVALUATION),
        el confidence no puede ser 1.0 (certeza absoluta) sin validación externa.
        FIX 3: Usa campo estructurado pre_validation_exemption en lugar de matching de texto.
        """
        if message.message_type in (MessageType.HYPOTHESIS, MessageType.EVALUATION):
            # Confidence 1.0 implica certeza absoluta, lo cual requiere validación de riesgos
            if message.confidence >= 1.0:
                # Permitido solo si hay abstention explicando que es pre-validación
                # FIX 3: Usar campo estructurado pre_validation_exemption en lugar de matching de texto
                if not (message.abstention.is_abstaining and message.abstention.pre_validation_exemption):
                    return False
        return True

    @staticmethod
    def _validate_rule5(message: Message) -> bool:
        """Regla 5: solo RISK_ENGINE emite RISK_VERDICT; solo COORDINATOR recibe FINAL_RECOMMENDATION."""
        if message.message_type == MessageType.RISK_VERDICT:
            return message.origin.agent_id == AgentID.RISK_ENGINE

        if message.message_type == MessageType.FINAL_RECOMMENDATION:
            # El humano es externo, pero el mensaje pasa por COORDINATOR
            return message.destination.agent_id == AgentID.COORDINATOR

        return True

    @staticmethod
    def _validate_rule6(message: Message) -> bool:
        """Regla 6: message_id debe existir para write-ahead log."""
        return bool(message.message_id and len(message.message_id) == 36)  # UUID v4

    @staticmethod
    def _validate_rule7(message: Message) -> bool:
        """
        Regla 7: inmutabilidad - trace.parent_message_id debe ser válido si existe.
        La verificación real se hace en audit_log verificando que el parent existe.
        Aquí solo validamos formato.
        """
        if message.trace.parent_message_id:
            return len(message.trace.parent_message_id) == 36  # UUID v4
        return True


def validate_message(message: Message) -> None:
    """
    Función de conveniencia: valida y lanza excepción si falla.
    """
    is_valid, errors = ProtocolValidator.validate(message)
    if not is_valid:
        raise ValidationError("MULTIPLE", "; ".join(errors))


# Tests de validación inline (para desarrollo)
if __name__ == "__main__":
    from agent_protocol.schemas import Evidence, ValidationStatus, create_hypothesis_message

    # Test 1: Mensaje válido
    print("Test 1: Mensaje HYPOTHESIS válido")
    ev = Evidence(
        source="binance_api",
        captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
        timeframe="1h",
        validation_status=ValidationStatus.VALIDATED,
        data_id="data_001"
    )
    msg = create_hypothesis_message(
        agent=AgentID.BRAIN,
        hypothesis="BTCUSDT tendencia alcista",
        evidence_list=[ev],
        confidence=0.85,
        workflow_id="wf_001"
    )
    is_valid, errors = ProtocolValidator.validate(msg)
    print(f"  Válido: {is_valid}, Errores: {errors}")

    # Test 2: Sin evidence (debe fallar Regla 1)
    print("\nTest 2: Sin evidence (Regla 1)")
    msg2 = create_hypothesis_message(
        agent=AgentID.BRAIN,
        hypothesis="Test",
        evidence_list=[],
        confidence=0.8,
        workflow_id="wf_002"
    )
    is_valid, errors = ProtocolValidator.validate(msg2)
    print(f"  Válido: {is_valid}, Errores: {errors}")

    # Test 3: Evidence no validada sin abstention (Regla 2)
    print("\nTest 3: Evidence unvalidated sin abstention (Regla 2)")
    ev_unval = Evidence(
        source="test",
        captured_at=datetime.now(timezone.utc) - timedelta(hours=1),
        timeframe="1h",
        validation_status=ValidationStatus.UNVALIDATED,
        data_id="data_002"
    )
    msg3 = create_hypothesis_message(
        agent=AgentID.BRAIN,
        hypothesis="Test",
        evidence_list=[ev_unval],
        confidence=0.8,
        workflow_id="wf_003"
    )
    is_valid, errors = ProtocolValidator.validate(msg3)
    print(f"  Válido: {is_valid}, Errores: {errors}")

    # Test 4: Evidence unvalidated CON abstention (debe pasar)
    print("\nTest 4: Evidence unvalidated CON abstention (debe pasar Regla 2)")
    msg4 = create_hypothesis_message(
        agent=AgentID.BRAIN,
        hypothesis="Test",
        evidence_list=[ev_unval],
        confidence=0.8,
        workflow_id="wf_004"
    )
    # Sobrescribir abstention - construir mensaje nuevo con abstention completa
    msg4 = Message(
        origin=msg4.origin,
        destination=msg4.destination,
        message_type=msg4.message_type,
        content=msg4.content,
        evidence=msg4.evidence,
        confidence=msg4.confidence,
        abstention=Abstention(is_abstaining=True, reason="Datos no validados por motor de riesgos"),
        trace=msg4.trace,
        message_id=msg4.message_id,
        timestamp=msg4.timestamp,
        schema_version=msg4.schema_version
    )
    is_valid, errors = ProtocolValidator.validate(msg4)
    print(f"  Válido: {is_valid}, Errores: {errors}")

    # Test 5: captured_at futuro (Regla 3)
    print("\nTest 5: captured_at futuro (Regla 3)")
    from datetime import timedelta
    ev_future = Evidence(
        source="test",
        captured_at=datetime.now(timezone.utc) + timedelta(hours=1),  # Futuro!
        timeframe="1h",
        validation_status=ValidationStatus.VALIDATED,
        data_id="data_003"
    )
    msg5 = create_hypothesis_message(
        agent=AgentID.BRAIN,
        hypothesis="Test",
        evidence_list=[ev_future],
        confidence=0.8,
        workflow_id="wf_005"
    )
    is_valid, errors = ProtocolValidator.validate(msg5)
    print(f"  Válido: {is_valid}, Errores: {errors}")

    # Test 5: RISK_VERDICT desde agente incorrecto (Regla 5)
    print("\nTest 6: RISK_VERDICT desde BRAIN (Regla 5)")
    from agent_protocol.schemas import create_risk_verdict_message
    msg6 = create_risk_verdict_message(
        verdict="RECHAZADO",
        evidence_list=[ev],
        confidence=0.9,
        workflow_id="wf_006"
    )
    # Cambiar origen a BRAIN (incorrecto) - construir nuevo mensaje
    msg6 = Message(
        origin=Origin(agent_id=AgentID.BRAIN),
        destination=msg6.destination,
        message_type=msg6.message_type,
        content=msg6.content,
        evidence=msg6.evidence,
        confidence=msg6.confidence,
        abstention=msg6.abstention,
        trace=msg6.trace,
        message_id=msg6.message_id,
        timestamp=msg6.timestamp,
        schema_version=msg6.schema_version
    )
    is_valid, errors = ProtocolValidator.validate(msg6)
    print(f"  Válido: {is_valid}, Errores: {errors}")