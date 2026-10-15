from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.consumption.schemas import ConsumptionRead


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    consumption_id: str = Field(min_length=1)
    version: int = Field(ge=1)
    state: Literal["project", "outside", "unclassified"]
    budget_id: str | None = None
    budget_version: int | None = Field(default=None, ge=1)
    item_id: str | None = None
    reason: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def validate_target(self):
        if self.state == "unclassified":
            if any(value is not None for value in (
                self.budget_id, self.budget_version, self.item_id,
            )):
                raise ValueError("清除归属时不能指定预算或项目")
        elif not self.budget_id or self.budget_version is None:
            raise ValueError("分发须指定已定档预算及其版本")
        if self.state == "project" and not self.item_id:
            raise ValueError("归入预算项目时须指定项目")
        if self.state == "outside" and self.item_id is not None:
            raise ValueError("预算外支出不能同时指定项目")
        return self


class AssignmentBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assignments: list[Assignment] = Field(min_length=1, max_length=200)


class DistributionRead(BaseModel):
    consumption: ConsumptionRead
    state: Literal["project", "outside", "unclassified"]
    budget_id: str | None = None
    item_id: str | None = None
    method: str | None = None
    reason: str = ""


class DistributionPage(BaseModel):
    items: list[DistributionRead]
    total: int
