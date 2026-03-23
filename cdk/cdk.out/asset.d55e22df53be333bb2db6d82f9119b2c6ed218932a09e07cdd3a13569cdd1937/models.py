from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class Decision(str, Enum):
    PASS = "PASS"
    WARNING = "WARNING"
    VIOLATION = "VIOLATION"


class Severity(str, Enum):
    NONE = "NONE"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class Evidence(BaseModel):
    timestamp: str = ""
    description: str = ""
    modality: str = ""


class SafetyViolation(BaseModel):
    category: str
    severity: Severity = Severity.NONE
    evidence: list[Evidence] = []


class OperationalCompliance(BaseModel):
    score: int = Field(default=0, ge=0, le=100)
    label: str = "COMPLIANT"
    reasoning: str = ""


class SafetyResult(BaseModel):
    request_id: str
    s3_uri: str = ""
    scene_description: str = ""
    operational_compliance: Optional[OperationalCompliance] = None
    safety_violations: list[SafetyViolation] = []
    decision: Decision = Decision.WARNING
    explanation: str = ""
    status: str = "processing"
