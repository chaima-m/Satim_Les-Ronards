from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from app.models.entities import Role


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    full_name: str = Field(min_length=1, max_length=160)
    role: Role = Role.BANK_USER
    bank_id: int | None = None


class UserUpdate(BaseModel):
    email: EmailStr | None = None
    full_name: str | None = Field(default=None, min_length=1, max_length=160)
    role: Role | None = None
    bank_id: int | None = None
    active: bool | None = None


class PasswordReset(BaseModel):
    password: str = Field(min_length=12, max_length=128)


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=12, max_length=128)


class BankCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    code: str = Field(min_length=1, max_length=32)
    details: dict = Field(default_factory=dict)


class EventCategoryInput(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    label: str = Field(min_length=1, max_length=120)
    active: bool = True

    @field_validator("name", "label")
    @classmethod
    def strip_category_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Category name and label cannot be empty.")
        return value


class SystemSettingInput(BaseModel):
    value: dict


class AlertRuleInput(BaseModel):
    bank_id: int | None = None
    name: str = Field(default="Expected volume peak", max_length=120)
    threshold_pct: float = Field(default=25, ge=0, le=1000)
    absolute_volume_threshold: int | None = Field(default=None, ge=0)
    horizon_hours: int = Field(default=24, ge=1, le=720)
    severity: str = Field(default="medium", pattern="^(low|medium|high|critical)$")
    active: bool = True


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    full_name: str
    role: Role
    bank_id: int | None
    active: bool


class Login(BaseModel):
    email: EmailStr
    password: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class EventCreate(BaseModel):
    bank_id: int | None = None
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    category: str = "other"
    starts_at: datetime
    ends_at: datetime
    expected_uplift_pct: float = Field(default=0, ge=-100, le=1000)
    visibility: str = Field(default="submitted", pattern="^(published|submitted|organization_only)$")
    scope: str = "bank"
    channels: list[str] = Field(default_factory=list)
    impact_level: str = "unknown"
    confidence: float | None = Field(default=None, ge=0, le=1)
    source_reference: str | None = Field(default=None, max_length=200)

    @field_validator("starts_at", "ends_at")
    @classmethod
    def normalize_event_time(cls, value: datetime) -> datetime:
        # datetime-local values without an offset are Algiers wall time.
        algiers = ZoneInfo("Africa/Algiers")
        if value.tzinfo is None:
            return value.replace(tzinfo=algiers)
        return value.astimezone(algiers)


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    bank_id: int | None
    title: str
    description: str
    category: str
    starts_at: datetime
    ends_at: datetime
    expected_uplift_pct: float
    status: str
    visibility: str = "published"
    scope: str = "bank"
    channels: list[str] = Field(default_factory=list)
    impact_level: str = "unknown"
    validation_status: str = "proposed"
    source: str = "declared"
    source_reference: str | None = None
    created_by: int | None = None
    validated_by: str | None = None
    validated_by_user_id: int | None = None
    validation_comment: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    validated_at: datetime | None = None
    creator_name: str | None = None
    validator_name: str | None = None
    bank_name: str | None = None


class EventDecision(BaseModel):
    comment: str | None = Field(default=None, max_length=2000)


class AIEventSuggestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    bank_id: int | None
    suggested_title: str
    category: str
    suggested_description: str
    starts_at: datetime
    ends_at: datetime
    channels: list[str]
    estimated_impact: str
    expected_uplift_pct: float
    confidence: float
    explanation: str
    evidence_source: str
    status: str
    generated_at: datetime
    reviewed_by: int | None
    related_event_id: int | None
    rule_based: bool = True


class ScenarioInput(BaseModel):
    bank_id: int | None = None
    name: str = "What-if scenario"
    starts_at: datetime
    ends_at: datetime
    uplift_pct: float = Field(ge=-100, le=1000)
    horizon_hours: int = Field(default=24, ge=1, le=720)


class AssistantContext(BaseModel):
    page: str | None = Field(default=None, max_length=100)
    selected_bank_id: int | None = Field(default=None, ge=1)
    selected_period: str | None = Field(default=None, max_length=100)
    selected_channel: str | None = Field(default=None, max_length=60)
    chart_title: str | None = Field(default=None, max_length=160)
    metric: str | None = Field(default=None, max_length=100)


class AssistantChatInput(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = Field(default=None, min_length=1, max_length=36)
    source: Literal["web", "mobile"] = "web"
    context: AssistantContext = Field(default_factory=AssistantContext)

