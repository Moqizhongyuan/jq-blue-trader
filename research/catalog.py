import json
from pathlib import Path
from typing import List

from .domain import Candidate


def load_candidates(path: Path) -> List[Candidate]:
    records = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError("候选策略文件应为 JSON 数组")
    candidates = []
    seen = set()
    for index, record in enumerate(records, 1):
        if not isinstance(record, dict):
            raise ValueError(f"第 {index} 条策略应为 JSON 对象")
        try:
            candidate = Candidate(**record)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"第 {index} 条策略无效，{exc}") from exc
        key = (candidate.id, candidate.version)
        if key in seen:
            raise ValueError(f"策略版本重复，{candidate.id} v{candidate.version}")
        seen.add(key)
        candidates.append(candidate)
    return candidates
