#!/usr/bin/env python3
"""スキルのリポジトリを検査する。

使い方: check_skill.py [REPO_ROOT] [--repo OWNER/REPO]
"""
import argparse
import os
import re
import sys
from pathlib import Path

NAME_RE = re.compile(r"[a-z0-9-]+")
LINK_RE = re.compile(r"\[[^\]]*\]\(\s*([^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")
INLINE_CODE_RE = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)")
CLONE_RE = re.compile(r"git clone\s+https://github\.com/([\w.-]+/[\w.-]+)")
MAX_DESCRIPTION = 1024


def read_lines(path):
    return path.read_text(encoding="utf-8").splitlines()


def check_frontmatter(root):
    path = Path(root) / "SKILL.md"
    if not path.is_file():
        return ["SKILL.md:1: SKILL.md がない"]
    lines = read_lines(path)
    end = next((i for i in range(1, len(lines)) if lines[i].rstrip() == "---"), None)
    if not lines or lines[0].rstrip() != "---" or end is None:
        return ["SKILL.md:1: `---` で囲んだ frontmatter がない"]

    fields = {}
    for number, line in enumerate(lines[1:end], start=2):
        key, sep, value = line.partition(":")
        if sep and not key.startswith((" ", "\t")):
            fields[key.strip()] = (number, value.strip().strip("\"'"))

    problems = []
    for key in ("name", "description"):
        if not fields.get(key, (0, ""))[1]:
            number = fields.get(key, (1, ""))[0]
            problems.append(f"SKILL.md:{number}: frontmatter に {key} がない")

    number, name = fields.get("name", (0, ""))
    if name and not NAME_RE.fullmatch(name):
        problems.append(f"SKILL.md:{number}: name は英小文字・数字・ハイフンのみ: {name}")

    number, description = fields.get("description", (0, ""))
    if description and not description.startswith("Use when"):
        problems.append(f'SKILL.md:{number}: description は "Use when" で始める')
    if len(description) > MAX_DESCRIPTION:
        problems.append(
            f"SKILL.md:{number}: description が {MAX_DESCRIPTION} 文字を超えている"
            f"（{len(description)} 文字）"
        )
    return problems


def prose_lines(path):
    """コードブロックとインラインコードを除いた (行番号, 本文) を返す。"""
    in_block = False
    for number, line in enumerate(read_lines(path), start=1):
        if line.lstrip().startswith("```"):
            in_block = not in_block
        elif not in_block:
            yield number, INLINE_CODE_RE.sub(" ", line)


def check_links(root):
    root = Path(root)
    problems = []
    for path in sorted([*root.glob("*.md"), *root.glob("references/**/*.md"), *root.glob("templates/**/*.md")]):
        for number, line in prose_lines(path):
            for target in LINK_RE.findall(line):
                if target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                if not (path.parent / target.split("#", 1)[0]).exists():
                    rel = path.relative_to(root).as_posix()
                    problems.append(f"{rel}:{number}: リンク先がない: {target}")
    return problems


def check_clone_url(root, repo):
    path = Path(root) / "README.md"
    if not repo or not path.is_file():
        return []
    problems = []
    for number, line in enumerate(read_lines(path), start=1):
        for found in CLONE_RE.findall(line):
            if found.removesuffix(".git") != repo:
                problems.append(
                    f"README.md:{number}: clone URL のリポジトリが {found} で、"
                    f"{repo} と一致しない"
                )
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description="スキルのリポジトリを検査する")
    parser.add_argument("root", nargs="?", default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--repo", help="期待する OWNER/REPO（省略時は GITHUB_REPOSITORY）")
    args = parser.parse_args(argv)
    repo = args.repo or os.environ.get("GITHUB_REPOSITORY")

    problems = [
        *check_frontmatter(args.root),
        *check_links(args.root),
        *check_clone_url(args.root, repo),
    ]
    print("\n".join(problems) if problems else "OK")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
