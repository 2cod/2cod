"""
Agent Protocol Schemas - Pydantic models for inter-agent communication.
Strict validation of all message fields per protocol specification.
"""

from datetime import datetime
from enum import Enum
from typing import List, Optional, Literal, Any
from pydantic import BaseModel, Field, field_validator, model_validator, ConfigDict
from uuid import UUID, uuid4
import hashlib
import json


class AgentID(str, Enum):
    BRAIN = "BRAIN"
    JEV = "JEV"
    AUDITOR = "AUDITOR"
    COORDINATOR = "COORDINATOR"
    DETERMINISTIC_ENGINE = "DETERMINISTIC_ENGINE"
    RISK_ENGINE = "RISK_ENGINE"


class MessageType(str, Enum):
    HYPOTHESIS = "HYPOTHESIS"
    EVALUATION = "EVALUATION"
    CONTRADICTION = "CONTRADICTION"
    DATA_REQUEST = "DATA_REQUEST"
    RISK_VERDICT = "RISK_VERDICT"
    FINAL_RECOMMENDATION = "FINAL_RECOMMENDATION"
    ERROR = "ERROR"


class ValidationStatus(str, Enum):
    VALIDATED = "validated"
    UNVALIDATED = "unvalidated"
    STALE = "stale"
    CONTRADICTORY = "contradictory"


class Evidence(BaseModel):
    source: str = Field(..., min_length=1, description="Fuente del dato (API, endpoint, archivo)")
    captured_at: datetime = Field(..., description="Timestamp del dato, NO del mensaje")
    timeframe: str = Field(..., min_length=1, description="Temporalidad del dato (ej: 1h, 4h, 1d)")
    validation_status: ValidationStatus = Field(..., description="Estado de validación del dato")
    data_id: str = Field(..., min_length=1, description="Identificador único del dato en memoria")

    @field_validator("captured_at", mode="before")
    @classmethod
    def parse_captured_at(cls, v):
        if isinstance(v, str):
            return datetime.fromisoformat(v.replace("Z", "+00:00"))
        return v

    model_config = ConfigDict(frozen=True)


class Abstention(BaseModel):
    is_abstaining: bool = Field(default=False)
    reason: Optional[str] = Field(default=None, description="Razón si se abstiene")
    pre_validation_exemption: bool = Field(default=False, description="Exención de validación previa para confidence=1.0")

    model_config = ConfigDict(frozen=True)


class Origin(BaseModel):
    agent_id: AgentID
    model_version: Optional[str] = Field(default=None, description="Identificación del modelo/versión usado")

    model_config = ConfigDict(frozen=True)


class Destination(BaseModel):
    agent_id: AgentID

    model_config = ConfigDict(frozen=True)


class Trace(BaseModel):
    parent_message_id: Optional[str] = Field(default=None, description="ID del mensaje que originó este")
    workflow_id: str = Field(..., min_length=1, description="ID del ciclo de decisión completo")

    model_config = ConfigDict(frozen=True)


class Message(BaseModel):
    message_id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    schema_version: Literal["1.0"] = "1.0"
    origin: Origin
    destination: Destination
    message_type: MessageType
    content: dict = Field(..., description="Payload específico del tipo de mensaje")
    evidence: List[Evidence] = Field(default_factory=list)
    confidence: float = Field(..., ge=0.0, le=1.0)
    abstention: Abstention = Field(default_factory=Abstention)
    trace: Trace

    @field_validator("timestamp", mode="before")
    @classmethod
    def parse_timestamp(cls, v):
        if isinstance(v, str):
            return datetime.fromisoformat(v.replace("Z", "+00:00"))
        return v

    @model_validator(mode="after")
    def validate_protocol_rules(self) -> "Message":
        """Validación básica - no lanzar errores, solo advertencias."""
        # Las validaciones estrictas se hacen en ProtocolValidator.validate()
        return self

    model_config = ConfigDict(frozen=True)


# Import timezone for default factory
from datetime import timezone

# Helper para crear mensajes de prueba
def create_hypothesis_message(
    agent: AgentID,
    hypothesis: str,
    evidence_list: List[Evidence],
    confidence: float,
    workflow_id: str,
    parent_id: Optional[str] = None
) -> Message:
    """Factory para mensajes HYPOTHESIS válidos."""
    # Construir el mensaje sin validación estricta en el constructor
    msg = Message(
        origin=Origin(agent_id=agent),
        destination=Destination(agent_id=AgentID.JEV),
        message_type=MessageType.HYPOTHESIS,
        content={"hypothesis": hypothesis, "details": {}},
        evidence=evidence_list,
        confidence=confidence,
        trace=Trace(parent_message_id=parent_id, workflow_id=workflow_id)
    )
    return msg


def create_evaluation_message(
    agent: AgentID,
    evaluation: str,
    evidence_list: List[Evidence],
    confidence: float,
    workflow_id: str,
    parent_id: Optional[str] = None
) -> Message:
    """Factory para mensajes EVALUATION válidos."""
    msg = Message(
        origin=Origin(agent_id=agent),
        destination=Destination(agent_id=AgentID.AUDITOR),
        message_type=MessageType.EVALUATION,
        content={"evaluation": evaluation, "details": {}},
        evidence=evidence_list,
        confidence=confidence,
        trace=Trace(parent_message_id=parent_id, workflow_id=workflow_id)
    )
    return msg


def create_risk_verdict_message(
    verdict: str,
    evidence_list: List[Evidence],
    confidence: float,
    workflow_id: str,
    parent_id: Optional[str] = None
) -> Message:
    """Factory para mensajes RISK_VERDICT válidos (solo RISK_ENGINE)."""
    msg = Message(
        origin=Origin(agent_id=AgentID.RISK_ENGINE),
        destination=Destination(agent_id=AgentID.COORDINATOR),
        message_type=MessageType.RISK_VERDICT,
        content={"verdict": verdict, "details": {}},
        evidence=evidence_list,
        confidence=confidence,
        trace=Trace(parent_message_id=parent_id, workflow_id=workflow_id)
    )
    return msg