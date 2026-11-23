from pydantic import BaseModel, ConfigDict


class ApiModel(BaseModel):
    """Base for response models: only the fields an adapter reads are declared, the rest is ignored."""

    model_config = ConfigDict(extra="ignore")
