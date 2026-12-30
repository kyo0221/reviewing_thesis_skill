import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_tex.py"


def run(tmp_path, files, args=(), root="main.tex"):
    for name, text in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    r = subprocess.run(
        [sys.executable, str(SCRIPT), str(tmp_path / root), *args],
        capture_output=True, text=True,
    )
    found = []
    for line in r.stdout.splitlines():
        if line.startswith("#"):
            continue
        head = line.split(" | ")[0]
        path, ln, rest = head.split(":", 2)
        sev, cid = rest.strip().split(" ")[:2]
        found.append((path, int(ln), sev.strip("[]"), cid.rstrip(":")))
    return r, found


def doc(body, pre=""):
    return pre + "\\begin{document}\n" + body + "\n\\end{document}\n"


def of(found, cid):
    return [f for f in found if f[3] == cid]


def one(tmp_path, body, cid, pre="", extra=None, args=()):
    files = {"main.tex": doc(body, pre)}
    files.update(extra or {})
    r, found = run(tmp_path, files, args)
    return of(found, cid)


def scoped(tmp_path, rules_text, files):
    """追加規則 (ERROR のみ) の出た位置 [(path, line)] と実行結果を返す。"""
    rules = tmp_path / "extra.tsv"
    rules.write_text(rules_text, encoding="utf-8")
    r, found = run(tmp_path, files, ["--rules", str(rules)])
    return r, [(f[0], f[1]) for f in found if f[2] == "ERROR" and f[3] == "word"]


def hits(tmp_path, scope, body, pre=""):
    r, found = scoped(tmp_path, "ERROR\tfoobar\tx\t%s\n" % scope,
                      {"main.tex": doc(body, pre)})
    return [ln for _, ln in found]


# ---- chapter: ----

def test_chapter_scope_only_in_matching_chapter(tmp_path):
    body = (
        "foobar\n"                      # 2: 最初の章より前
        "\\chapter{序論}\n"             # 3
        "foobar\n"                      # 4
        "\\chapter{手法}\n"             # 5
        "foobar\n"                      # 6
    )
    assert hits(tmp_path, "chapter:序論", body) == [4]


def test_chapter_heading_line_belongs_to_new_chapter(tmp_path):
    body = "\\chapter{序論} foobar\n\\chapter{手法} foobar"
    assert hits(tmp_path, "chapter:序論", body) == [2]


def test_chapter_star_switches(tmp_path):
    body = "\\chapter*{概要}\nfoobar\n\\chapter{序論}\nfoobar"
    assert hits(tmp_path, "chapter:概要", body) == [3]


def test_chapter_optional_arg_matches_long_title(tmp_path):
    body = "\\chapter[短い題]{長い題}\nfoobar"
    assert hits(tmp_path, "chapter:長い", body) == [3]
    assert hits(tmp_path, "chapter:短い", body) == []


def test_chapter_title_with_command_and_regex(tmp_path):
    body = "\\chapter{\\textbf{関連}研究}\nfoobar"
    assert hits(tmp_path, "chapter:関連.*研究", body) == [3]


def test_section_ignored_as_chapter_when_chapter_exists(tmp_path):
    body = "\\section{序論}\nfoobar\n\\chapter{手法}\n\\section{序論}\nfoobar"
    assert hits(tmp_path, "chapter:序論", body) == []


def test_section_used_when_no_chapter(tmp_path):
    body = "foobar\n\\section{序論}\nfoobar\n\\subsection{手法}\nfoobar\n\\section*{手法}\nfoobar"
    assert hits(tmp_path, "chapter:序論", body) == [4, 6]
    assert hits(tmp_path, "chapter:手法", body) == [8]


def test_chapter_in_preamble_definition_ignored(tmp_path):
    pre = "\\newcommand{\\mychapter}[1]{\\chapter{#1}}\n"
    body = "\\section{序論}\nfoobar"
    assert hits(tmp_path, "chapter:序論", body, pre=pre) == [4]


def test_chapter_carries_into_included_files(tmp_path):
    files = {
        "main.tex": doc("\\chapter{序論}\n\\input{a}\n\\include{b}\nfoobar"),
        "a.tex": "foobar\n",
        "b.tex": "foobar\n\\chapter{手法}\nfoobar\n",
    }
    r, found = scoped(tmp_path, "ERROR\tfoobar\tx\tchapter:序論\n", files)
    assert found == [("a.tex", 1), ("b.tex", 1)]
    r, found = scoped(tmp_path, "ERROR\tfoobar\tx\tchapter:手法\n", files)
    assert found == [("b.tex", 3), ("main.tex", 5)]


# ---- file: ----

def test_file_scope(tmp_path):
    files = {
        "main.tex": doc("\\input{ch/ch1_intro}\n\\input{ch/ch2_method}\nfoobar"),
        "ch/ch1_intro.tex": "foobar\n",
        "ch/ch2_method.tex": "foobar\n",
    }
    for pat in ("*intro*", "ch/ch1_*.tex"):
        r, found = scoped(tmp_path, "ERROR\tfoobar\tx\tfile:%s\n" % pat, files)
        assert found == [("ch/ch1_intro.tex", 1)]


# ---- 4列目の省略・不正 ----

def test_no_scope_or_empty_scope_applies_everywhere(tmp_path):
    body = "foobar\n\\chapter{序論}\nfoobar"
    for rule in ("ERROR\tfoobar\tx\n", "ERROR\tfoobar\tx\t\n"):
        r, found = scoped(tmp_path, rule, {"main.tex": doc(body)})
        assert [ln for _, ln in found] == [2, 4]
        assert "warning" not in r.stderr


def test_bad_scope_warns_and_ignored(tmp_path):
    for bad in ("foo:bar", "chapter:(", "chapter:", "file:"):
        text = "ERROR\tfoobar\tx\t%s\nERROR\tbazqux\ty\n" % bad
        r, found = scoped(tmp_path, text, {"main.tex": doc("foobar\nbazqux")})
        assert [ln for _, ln in found] == [3]
        assert "extra.tsv:1: bad scope" in r.stderr
        assert "Traceback" not in r.stderr


# ---- 既定の規則 ----

def test_default_first_person(tmp_path):
    w = one(tmp_path, "我々は\n筆者は\n筆者の所属\n筆者らの所属", "word")
    assert [(f[1], f[2]) for f in w] == [(2, "WARN"), (3, "WARN")]


def test_default_itemize_only_in_introduction(tmp_path):
    env = "\\begin{%s}\n\\item a\n\\end{%s}"
    body = "\n".join(["\\chapter{序論}", env % ("itemize", "itemize"),
                      env % ("enumerate", "enumerate"),
                      "\\chapter{手法}", env % ("itemize", "itemize")])
    w = one(tmp_path, body, "word")
    assert [(f[1], f[2]) for f in w] == [(3, "INFO"), (6, "INFO")]


def test_default_numbers_only_in_abstract(tmp_path):
    values = "誤差は 0.12\\,m\n割合は 35\\,\\%"
    body = "\\chapter*{概要}\n" + values + "\n\\chapter{手法}\n" + values
    w = one(tmp_path, body, "word")
    assert [(f[1], f[2]) for f in w] == [(3, "INFO"), (4, "INFO")]


def test_default_global_rule_unchanged(tmp_path):
    body = "センサー\n\\chapter{序論}\nセンサー"
    w = one(tmp_path, body, "word")
    assert [(f[1], f[2]) for f in w] == [(2, "WARN"), (4, "WARN")]
