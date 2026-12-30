import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_terms.py"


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
        if line.startswith("#") or "--count" in args:
            continue
        head, _, _ = line.partition(" | ")
        path, ln, rest = head.split(":", 2)
        sev, cid, msg = rest.strip().split(" ", 2)
        found.append((path, int(ln), sev.strip("[]"), cid.rstrip(":"), msg))
    return r, found


def doc(body, pre=""):
    return pre + "\\begin{document}\n" + body + "\n\\end{document}\n"


def of(found, cid):
    return [f for f in found if f[3] == cid]


def one(tmp_path, body, cid, pre="", extra=None, args=()):
    files = {"main.tex": doc(body, pre)}
    files.update(extra or {})
    r, found = run(tmp_path, files, args)
    assert r.returncode == 0, r.stderr
    return of(found, cid)


def defs(tmp_path, body, **kw):
    """[(行, 重大度, 語, 以後の使用回数)]"""
    out = []
    for f in one(tmp_path, body, "term-def", **kw):
        term = f[4].split("「", 1)[1].split("」（以後", 1)[0]
        n = int(f[4].split("以後の使用 ", 1)[1].split(" 回", 1)[0])
        out.append((f[1], f[2], term, n))
    return out


# ---- term-def ----

def test_def_ika_wo_yobu(tmp_path):
    d = defs(tmp_path, "以下，この量を追従余裕と呼ぶ．")
    assert [x[2] for x in d] == ["追従余裕"]


def test_def_ika_other_verbs_and_igo(tmp_path):
    body = "以下，基準経路と表記する．\n以後、基準速度と記す．\n以降 目標点とする．"
    assert [x[2] for x in defs(tmp_path, body)] == ["基準経路", "基準速度", "目標点"]


def test_def_without_ika(tmp_path):
    d = defs(tmp_path, "この差を追従余裕と呼ぶ．")
    assert [x[2] for x in d] == ["追従余裕"]


def test_def_paren(tmp_path):
    body = ("経路のフレームごとのばらつき（以下，経路のばらつき）を調べる．\n"
            "Model Predictive Control(以下, MPC)を使う．")
    assert [x[2] for x in defs(tmp_path, body)] == ["経路のばらつき", "MPC"]


def test_def_quoted_and_decorated(tmp_path):
    body = ("この差を「追従余裕」と呼ぶ．\n"
            "これを『速い，遅い』と呼ぶ．\n"
            "この比を\\textbf{余裕率}と呼ぶ．\n"
            "この和を \\emph{総余裕} と呼ぶ．")
    assert [x[2] for x in defs(tmp_path, body)] == ["追従余裕", "速い，遅い", "余裕率", "総余裕"]


def test_def_usage_count_excludes_self_and_earlier(tmp_path):
    body = ("追従余裕は重要である．\n"
            "この差を追従余裕と呼ぶ．追従余裕は正である．\n"
            "$追従余裕$ \\label{追従余裕} % 追従余裕\n"
            "追従余裕を示す．")
    assert defs(tmp_path, body) == [(3, "WARN", "追従余裕", 2)]


def test_def_severity_by_usage(tmp_path):
    body = "この差を追従余裕と呼ぶ．\n追従余裕，追従余裕，追従余裕．"
    f = one(tmp_path, body, "term-def")
    assert f[0][2] == "INFO" and f[0][4] == "呼び名の定義「追従余裕」（以後の使用 3 回）"
    f = one(tmp_path, "この差を追従余裕と呼ぶ．\n追従余裕．", "term-def")
    assert f[0][2] == "WARN"
    assert f[0][4] == "呼び名の定義「追従余裕」（以後の使用 1 回）。定義せず文で述べられないか"


def test_def_not_double_counted(tmp_path):
    body = ("以下，この量を追従余裕と呼ぶ．\n"
            "差（以下，余裕差と呼ぶ）を示す．")
    assert [x[2] for x in defs(tmp_path, body)] == ["追従余裕", "余裕差"]


def test_def_ignores_non_definitions(tmp_path):
    body = "以下の条件を満たすとする．\n速度は3以下とする．\n値を0とする．"
    assert defs(tmp_path, body) == []


def test_def_in_input_file(tmp_path):
    d = one(tmp_path, "\\input{ch/a}", "term-def",
            extra={"ch/a.tex": "本文\n\nこの差を追従余裕と呼ぶ．\n"})
    assert [(f[0], f[1]) for f in d] == [("ch/a.tex", 3)]


def test_def_in_comment_ignored(tmp_path):
    assert defs(tmp_path, "% この差を追従余裕と呼ぶ．") == []


def _many(n):
    return "\n".join("この量を呼び名%sと呼ぶ．" % c for c in "甲乙丙丁戊己庚"[:n])


def test_def_count_over_default(tmp_path):
    c = one(tmp_path, _many(6), "term-def-count")
    assert len(c) == 1 and c[0][1] == 2 and c[0][2] == "WARN"
    assert c[0][4] == "呼び名の定義が 6 個ある（目安は 5 個まで）。減らせないか"
    assert one(tmp_path, _many(5), "term-def-count") == []


def test_def_count_max_defs(tmp_path):
    assert len(one(tmp_path, _many(3), "term-def-count", args=("--max-defs", "2"))) == 1
    assert one(tmp_path, _many(2), "term-def-count", args=("--max-defs", "2")) == []


# ---- variant-long ----

def test_long_minority_reported(tmp_path):
    body = "センサ，センサ，センサ\nセンサー"
    v = one(tmp_path, body, "variant-long")
    assert [(f[1], f[2]) for f in v] == [(3, "WARN")]
    assert v[0][4] == "「センサー」と「センサ」が混在（センサー 1 回，センサ 3 回）"


def test_long_short_form_minority(tmp_path):
    v = one(tmp_path, "モーターとモーター\nモータ", "variant-long")
    assert [f[1] for f in v] == [3]


def test_long_single_form_ok(tmp_path):
    assert one(tmp_path, "センサーとセンサー", "variant-long") == []
    assert one(tmp_path, "センサとセンサ", "variant-long") == []


def test_long_tie_reports_long_form(tmp_path):
    v = one(tmp_path, "センサ\nセンサー", "variant-long")
    assert [f[1] for f in v] == [3]


def test_long_not_in_math_or_args(tmp_path):
    body = "センサー $センサ$ \\label{センサ} \\ref{センサ} % センサ"
    assert one(tmp_path, body, "variant-long") == []


# ---- variant-kana ----

def test_kana_minority(tmp_path):
    v = one(tmp_path, "AおよびB，CおよびD\nE及びF", "variant-kana")
    assert [(f[1], f[2]) for f in v] == [(3, "INFO")]
    assert v[0][4] == "「および」と「及び」が混在（および 2 回，及び 1 回）"
    v = one(tmp_path, "A及びB，C及びD\nEおよびF", "variant-kana")
    assert [f[1] for f in v] == [3]


def test_kana_tie_reports_kanji(tmp_path):
    v = one(tmp_path, "全て\nすべて", "variant-kana")
    assert [f[1] for f in v] == [2]


def test_kana_single_form_ok(tmp_path):
    assert one(tmp_path, "および，または，すべて，こと", "variant-kana") == []


def test_kana_koto_compounds_ignored(tmp_path):
    body = "することがある．事前に事例を示す．仕事を行う．"
    assert one(tmp_path, body, "variant-kana") == []


def test_kana_koto_counted(tmp_path):
    v = one(tmp_path, "することがある．\nする事が多い．", "variant-kana")
    assert [f[1] for f in v] == [3]


def test_kana_toki(tmp_path):
    v = one(tmp_path, "走るときは，\n止まる時に，", "variant-kana")
    assert [f[1] for f in v] == [3]
    assert one(tmp_path, "走るときは，同時に時間を測る．", "variant-kana") == []


def test_kana_other_compounds_ignored(tmp_path):
    body = "さらに変更に対し，ために行為を，正しい．ただしい値，但し"
    assert one(tmp_path, body, "variant-kana") == []


# ---- term-banned ----

TERMS = """# 用語

## 用語

| 使う | 使わない | 決めた日・理由 |
|---|---|---|
| 経路 | パス、軌道（planner の出力，/path） | 理由 |
| 速度 | 車速(speed)／スピード | |
| センサー | センサ | |
| なし | — | |
| 空 |  | |

## 記号

| 記号 | 意味 | 決めた日・理由 |
|---|---|---|
| v | 理由 | |
"""


def banned(tmp_path, body, terms=TERMS):
    (tmp_path / "terms.md").write_text(terms, encoding="utf-8")
    return one(tmp_path, body, "term-banned", args=("--terms", str(tmp_path / "terms.md")))


def test_banned_detected_with_preferred(tmp_path):
    b = banned(tmp_path, "パスを追う．")
    assert [(f[1], f[2]) for f in b] == [(2, "WARN")]
    assert b[0][4] == "「パス」は使わない（「経路」を使う）"


def test_banned_split_and_notes(tmp_path):
    b = banned(tmp_path, "軌道\n車速\nスピード\nplanner speed /path 理由 — -")
    assert [f[1] for f in b] == [2, 3, 4]


def test_banned_substring_of_preferred(tmp_path):
    b = banned(tmp_path, "センサー\nセンサ")
    assert [f[1] for f in b] == [3]


def test_banned_needs_terms_option(tmp_path):
    (tmp_path / "terms.md").write_text(TERMS, encoding="utf-8")
    assert one(tmp_path, "パス", "term-banned") == []


def test_banned_missing_file(tmp_path):
    r, found = run(tmp_path, {"main.tex": doc("パス")}, ["--terms", str(tmp_path / "no.md")])
    assert r.returncode == 0
    assert "warning" in r.stderr and "no.md" in r.stderr
    assert r.stdout.strip() == "# summary: ERROR 0, WARN 0, INFO 0"


# ---- count / CLI ----

def test_count(tmp_path):
    files = {
        "main.tex": doc("\\include{ch/a}\n\\include{ch/b}"),
        "ch/a.tex": "経路と経路\n% 経路\n経路 \\label{経路}\n",
        "ch/b.tex": "経路経路\n",
    }
    r, _ = run(tmp_path, files, ["--count", "経路", "軌道"])
    assert r.returncode == 0
    assert r.stdout.splitlines() == ["経路: 5 (ch/a.tex 3, ch/b.tex 2)", "軌道: 0"]


def test_clean_document(tmp_path):
    r, found = run(tmp_path, {"main.tex": doc("車両の速度を測る．")})
    assert r.returncode == 0
    assert found == []
    assert r.stdout.strip() == "# summary: ERROR 0, WARN 0, INFO 0"


def test_output_format(tmp_path):
    r, _ = run(tmp_path, {"main.tex": doc("この差を追従余裕と呼ぶ．")})
    line = r.stdout.splitlines()[0]
    assert line.startswith("main.tex:2: [WARN] term-def: ")
    assert line.endswith(" | この差を追従余裕と呼ぶ．")
    assert r.stdout.strip().endswith("# summary: ERROR 0, WARN 1, INFO 0")


def test_unreadable_root_nonzero(tmp_path):
    r, _ = run(tmp_path, {}, root="none.tex")
    assert r.returncode != 0


def test_def_strips_lead_in(tmp_path):
    body = ("照合した結果を，以下では照合スコアと称する．\n"
            "集中した状態を，本論文では収束状態と呼ぶ．\n"
            "この値は追従余裕と呼ぶ．\n"
            "照合スコアと収束状態と追従余裕を用いる．\n")
    assert [(x[2], x[3]) for x in defs(tmp_path, body)] == [
        ("照合スコア", 1), ("収束状態", 1), ("追従余裕", 1)]
