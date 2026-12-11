"""Trusted, installation-scoped routing and evidence configuration."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.core.errors import ConfigurationError
from app.core.models import EvidenceType

NonEmpty = Annotated[str, Field(min_length=1, max_length=2000)]


def _validate_patterns(patterns: tuple[str, ...], *, numeric: bool = False) -> tuple[str, ...]:
    for pattern in patterns:
        try:
            compiled = re.compile(pattern, re.IGNORECASE)
        except re.error as exc:
            raise ValueError('Invalid regular expression') from exc
        if numeric and compiled.groups != 1:
            raise ValueError('Numeric patterns must capture one number')
    return patterns


def find_number(text: str, patterns: tuple[str, ...]) -> Decimal | None:
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match is not None and (number := match.group(1)):
            try:
                value = Decimal(number.replace(',', ''))
            except InvalidOperation:
                continue
            if value.is_finite():
                return value
    return None


class ProfileModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, frozen=True, hide_input_in_errors=True)


class KeywordRule(ProfileModel):
    any_keywords: tuple[NonEmpty, ...] = Field(min_length=1)
    requires_any: tuple[NonEmpty, ...] = ()
    exclude_keywords: tuple[NonEmpty, ...] = ()

    def matches(self, text: str) -> bool:
        def contains(words: tuple[str, ...]) -> bool:
            return any(word.casefold() in text for word in words)
        return (
            contains(self.any_keywords)
            and (not self.requires_any or contains(self.requires_any))
            and not contains(self.exclude_keywords)
        )


class EvidenceDefinition(ProfileModel):
    id: EvidenceType
    description: NonEmpty
    query_hint: str = Field(default='', max_length=800)
    keywords: tuple[NonEmpty, ...] = ()
    conditional_rules: tuple[KeywordRule, ...] = ()

    def matches(self, text: str) -> bool:
        return any(word.casefold() in text for word in self.keywords) or any(
            rule.matches(text) for rule in self.conditional_rules
        )


class ClarificationRule(KeywordRule):
    question: NonEmpty
    reason: str = Field(min_length=1, max_length=500)


class ThresholdRule(ProfileModel):
    evidence_type: EvidenceType
    keywords: tuple[NonEmpty, ...] = Field(min_length=1)
    patterns: tuple[NonEmpty, ...] = Field(min_length=1)
    above: NonEmpty
    at_or_below: NonEmpty

    @field_validator('patterns')
    @classmethod
    def check_patterns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_patterns(value, numeric=True)


class DomainProfile(ProfileModel):
    name: EvidenceType
    default_evidence_type: EvidenceType
    evidence_types: tuple[EvidenceDefinition, ...] = Field(min_length=1, max_length=64)
    direct_patterns: tuple[NonEmpty, ...] = ()
    clarification_rules: tuple[ClarificationRule, ...] = ()
    threshold_rule: ThresholdRule | None = None
    amount_patterns: tuple[NonEmpty, ...] = ()
    query_framing_patterns: tuple[NonEmpty, ...] = ()

    @field_validator('direct_patterns', 'query_framing_patterns')
    @classmethod
    def check_patterns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_patterns(value)

    @field_validator('amount_patterns')
    @classmethod
    def check_amount_patterns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_patterns(value, numeric=True)

    @model_validator(mode='after')
    def check_taxonomy(self) -> DomainProfile:
        ids = self.allowed_evidence_types
        if len(ids) != len(self.evidence_types):
            raise ValueError('Evidence type IDs must be unique')
        if self.default_evidence_type not in ids:
            raise ValueError('Default evidence type must be declared')
        if self.threshold_rule and self.threshold_rule.evidence_type not in ids:
            raise ValueError('Threshold rule must reference a declared evidence type')
        if (self.clarification_rules or self.threshold_rule) and not self.amount_patterns:
            raise ValueError('Amount rules require at least one amount pattern')
        return self

    @property
    def allowed_evidence_types(self) -> frozenset[str]:
        return frozenset(item.id for item in self.evidence_types)

    def query_hint(self, evidence_type: str) -> str:
        return next(item.query_hint for item in self.evidence_types if item.id == evidence_type)


DEFAULT_DOMAIN_PROFILE = DomainProfile(
    name='general',
    default_evidence_type='general',
    evidence_types=(EvidenceDefinition(id='general', description='General knowledge supported by current sources'),),
    direct_patterns=(r'^(?:rewrite|rephrase|hello|hi|thanks)\b',),
    query_framing_patterns=(r'^(?:please\s+)?(?:tell me\s+|what (?:is|are)\s+|how (?:does|do)\s+)',),
)


def load_domain_profile(path: Path | None, root: Path) -> DomainProfile:
    if path is None:
        return DEFAULT_DOMAIN_PROFILE
    try:
        return DomainProfile.model_validate_json((root / path).read_bytes())
    except (OSError, ValidationError) as exc:
        raise ConfigurationError('RAGOPS_DOMAIN_PROFILE could not be loaded or is invalid') from exc
