from enum import StrEnum
from typing import Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator
import phonenumbers


class Vertical(StrEnum):
    REAL_ESTATE = "real_estate"
    HEALTHCARE = "healthcare"
    HOMECARE = "homecare"
    WEB_DESIGN = "web_design"
    SOFTWARE_SALES = "software_sales"


OUTBOUND = {Vertical.WEB_DESIGN, Vertical.SOFTWARE_SALES}
PROTECTED = {Vertical.HEALTHCARE, Vertical.HOMECARE}
Status = Literal["new", "qualified", "contacted", "closed"]


class LeadDetails(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    vertical: Vertical
    name: str = Field(min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=50)
    email: EmailStr | None = None
    company: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=1500)
    website: str = Field(default="", max_length=300)
    city: str = Field(default="", max_length=80)
    locality: str = Field(default="", max_length=80)
    property_type: str = Field(default="", max_length=80)
    budget: str = Field(default="", max_length=80)
    timeline_days: int | None = Field(default=None, ge=0, le=3650)
    service: str = Field(default="", max_length=100)
    urgency: Literal["routine", "soon", "urgent"] = "routine"

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, value):
        if not value:
            return None
        try:
            number = phonenumbers.parse(value, "IN")
            if not phonenumbers.is_possible_number(number) or number.extension:
                raise ValueError("Enter a valid phone number with country code.")
            return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)
        except phonenumbers.NumberParseException as exc:
            raise ValueError("Enter a valid phone number with country code.") from exc

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value):
        return value.strip().lower() or None if isinstance(value, str) else value


class LeadInput(LeadDetails):
    @model_validator(mode="after")
    def require_contact(self):
        if not (self.phone or self.email):
            raise ValueError("A phone number or email address is required.")
        return self


class DiscoveredLead(LeadDetails):
    address: str = Field(default="", max_length=500)


class Draft(BaseModel):
    score: int = Field(ge=0, le=100)
    subject: str = Field(min_length=1, max_length=150, pattern=r"^[^\r\n]+$")
    message: str = Field(min_length=1, max_length=1800)
    pain_points: list[str] = Field(default_factory=list, max_length=6)


HEALTH_MESSAGE = (
    "Thanks for your appointment request. Our scheduling team has received it. "
    "Please reply with your preferred dates and times so we can confirm availability."
)
HOME_MESSAGE = (
    "Thanks for contacting our homecare team. Please share your preferred callback time "
    "so our scheduling coordinator can discuss availability and next steps."
)
URGENT_MESSAGE = (
    "Your homecare request has been flagged for priority follow-up. Please share a callback time. "
    "If you need immediate emergency assistance, contact your local emergency services."
)

