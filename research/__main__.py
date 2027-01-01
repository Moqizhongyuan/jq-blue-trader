import argparse
from pathlib import Path

from .catalog import load_candidates


def main():
    parser = argparse.ArgumentParser(description="检索本地候选策略")
    parser.add_argument("path", type=Path, help="候选策略 JSON 文件")
    parser.add_argument("keyword", nargs="?", default="", help="关键词，留空列出全部")
    args = parser.parse_args()
    try:
        candidates = load_candidates(args.path)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    matches = [item for item in candidates if item.matches(args.keyword)]
    if not matches:
        print("没有匹配的候选策略")
    for item in matches:
        print(f"{item.name} ({item.id} v{item.version})")
        print(f"来源  {item.source}")
        print(f"假设  {item.hypothesis or '待分析'}")
        print(f"风险  {item.risks or '待分析'}")


if __name__ == "__main__":
    main()
