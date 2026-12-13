from pydantic import BaseModel, ConfigDict


class StrictFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
