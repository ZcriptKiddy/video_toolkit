from pydantic import BaseModel, Field


class PixelRegion(BaseModel):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class PixelDetectionRequest(BaseModel):
    analysis_id: str = Field(min_length=1)
    reference_frame: str = Field(default="start", pattern="^(start|middle|end)$")
    region: PixelRegion
    search_percent: int = Field(default=100, ge=1, le=100)
