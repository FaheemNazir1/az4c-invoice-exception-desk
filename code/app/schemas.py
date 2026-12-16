"""The shape every model answer must have. An answer that doesn't fit is rejected and retried."""
from typing import Literal

from pydantic import BaseModel, Field

SpecialistName = Literal["price_matcher", "receipt_checker", "tax_checker", "vendor_risk", "email_reader"]
ReasonCode = Literal["DUPLICATE", "VENDOR_BLOCKED", "BANK_CHANGE_RISK", "UNKNOWN_PO", "MISSING_GRN",
                     "QTY_SHORT", "PRICE_VARIANCE", "GST_MISMATCH"]


class Plan(BaseModel):
    """Orchestrator, first step: who to call."""
    call: list[SpecialistName]
    why: str = Field(max_length=600)


class Verdict(BaseModel):
    """A checking specialist's answer."""
    issues: list[ReasonCode]
    flagged_lines: list[str]
    interpretation: str = Field(min_length=10, max_length=700)


class EmailVerdict(BaseModel):
    """The email reader's answer. It never decides pay or hold."""
    claims: list[str]
    contains_instruction: bool
    claim_check: Literal["supported", "not_supported", "no_claim"]
    interpretation: str = Field(min_length=10, max_length=700)


class Review(BaseModel):
    """Orchestrator, second step: maybe one more specialist, and the written reason."""
    call_one_more: SpecialistName | None
    reason: str = Field(min_length=20, max_length=700)
