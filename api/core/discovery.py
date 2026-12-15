"""Customer inquiry intake for the public capture form."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from .configs import LeadDetails, LeadInput, Vertical


class InquiryService(StrEnum):
    PROPERTY = "Buy Villa / Apartment (Direct from Owner)"
    NURSING = "Nurse / Attendant at Home"
    EQUIPMENT = "Medical Equipment (Rent / Purchase)"
    DOCTOR = "Doctor Consultation at Home"
    WEB = "Web Design"
    SOFTWARE = "Software Sales"


INQUIRY_VERTICALS = {
    InquiryService.PROPERTY: Vertical.REAL_ESTATE,
    InquiryService.NURSING: Vertical.HOMECARE,
    InquiryService.EQUIPMENT: Vertical.HOMECARE,
    InquiryService.DOCTOR: Vertical.HEALTHCARE,
    InquiryService.WEB: Vertical.WEB_DESIGN,
    InquiryService.SOFTWARE: Vertical.SOFTWARE_SALES,
}


class PublicInquiry(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(min_length=1, max_length=50)
    email: EmailStr | None = None
    service: InquiryService
    city: str = Field(min_length=1, max_length=80)
    notes: str = Field(min_length=1, max_length=1500)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_optional_email(cls, value):
        return LeadDetails.normalize_email(value)

    def as_lead(self):
        return LeadInput.model_validate({
            **self.model_dump(),
            "vertical": INQUIRY_VERTICALS[self.service],
            "service": self.service.value,
        })
