from enum import StrEnum
import re
from typing import Literal
from unicodedata import normalize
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

COMPETITOR_TERMS = re.compile(
    r"\b(?:real estate|realtors?|brokers?|brokerages?|builders?|developers?|properties|"
    r"nursing homes?|hospitals?|clinics?|health care|healthcare|pharmac(?:y|ies)|agenc(?:y|ies)|"
    r"consultanc(?:y|ies))\b"
)


def competitor_details(name, notes):
    name = re.sub(r"[^\w]+|_", " ", normalize("NFKC", name).casefold())
    notes = re.sub(r"[^\w]+|_", " ", normalize("NFKC", notes).casefold())
    # These phrases describe requested products or purchase terms.
    notes = re.sub(r"\b(?:hospital beds?|zero brokerage|no brokerage)\b", "", notes)
    return bool(COMPETITOR_TERMS.search(name) or COMPETITOR_TERMS.search(notes))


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
            if not phonenumbers.is_valid_number(number) or number.extension:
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
    def validate_customer_inquiry(self):
        if not any(character.isalpha() for character in self.name):
            raise ValueError("Enter a name containing letters.")
        if not (self.phone or self.email):
            raise ValueError("A phone number or email address is required.")
        if competitor_details(self.name, self.notes):
            raise ValueError("This intake is for direct customer and buyer inquiries.")
        return self


class Draft(BaseModel):
    score: int = Field(ge=0, le=100)
    subject: str = Field(min_length=1, max_length=150, pattern=r"^[^\r\n]+$")
    message: str = Field(min_length=1, max_length=1800)
    pain_points: list[str] = Field(default_factory=list, max_length=6)
