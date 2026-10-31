from pydantic import BaseModel, ConfigDict


class SeekerProfileData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str = ""
    headline: str = ""
    skills: str = ""
    location: str = ""


class RecruiterProfileData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    company: str = ""
    contact: str = ""
    website: str = ""