from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

_Item = Annotated[str, Field(min_length=1, max_length=600)]


class Answer(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)
    source: Literal["документ", "справка"] = "документ"
    answer: str = Field(min_length=1, max_length=6000)

    def as_text(self) -> str:
        if self.source == "справка":
            return f"Справка вне документа\n{self.answer}"
        return self.answer


class Analysis(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)

    title: str = Field(default="", max_length=300)
    summary: str = Field(default="", max_length=4000)
    key_points: list[_Item] = Field(default_factory=list, max_length=20)
    conclusions: list[_Item] = Field(default_factory=list, max_length=20)
    tasks: list[_Item] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def require_content(self) -> Analysis:
        if not any((self.title, self.summary, self.key_points, self.conclusions, self.tasks)):
            raise ValueError("Нет содержимого для отображения.")
        return self
