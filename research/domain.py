from dataclasses import dataclass


@dataclass(frozen=True)
class Candidate:
    id: str
    version: int
    name: str
    source: str
    hypothesis: str = ""
    risks: str = ""

    def __post_init__(self):
        for field in ("id", "name", "source", "hypothesis", "risks"):
            value = getattr(self, field)
            if not isinstance(value, str) or value.strip() != value:
                raise ValueError(f"{field} 必须是首尾无空白的文本")
        if not self.id or not self.name or not self.source:
            raise ValueError("策略编号、名称和来源不能为空")
        if type(self.version) is not int or self.version < 1:
            raise ValueError("version 必须是正整数")

    def matches(self, keyword: str) -> bool:
        return any(keyword.casefold() in text.casefold() for text in (
            self.id, self.name, self.source, self.hypothesis, self.risks
        ))
