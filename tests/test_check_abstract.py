import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_abstract.py"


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
        head, _, _ = line.partition(" | ")
        path, ln, rest = head.split(":", 2)
        sev, cid, msg = rest.strip().split(" ", 2)
        found.append((path, int(ln), sev.strip("[]"), cid.rstrip(":"), msg))
    return r, found


def doc(*parts):
    return "\\begin{document}\n" + "\n".join(parts) + "\n\\end{document}\n"


def of(found, cid):
    return [f for f in found if f[3] == cid]


def check(tmp_path, abstract, body, cid, args=()):
    """abstract は3行目から，body は「\\chapter{序論}」の次の行から始まる。"""
    text = doc("\\chapter*{概要}", abstract, "\\chapter{序論}", body)
    r, found = run(tmp_path, {"main.tex": text}, args)
    assert r.returncode == 0, r.stderr
    return of(found, cid)


def words(found):
    return [f[4].split("「", 1)[1].split("」", 1)[0] for f in found]


# ---- abstract-only ----

def test_word_only_in_abstract(tmp_path):
    f = check(tmp_path, "これは，\n走行実験をした．", "これは本文．", "abstract-only")
    assert f == [("main.tex", 4, "WARN", "abstract-only", "概要の語「走行実験」が本文に無い")]


def test_word_in_body_not_reported(tmp_path):
    assert check(tmp_path, "走行実験をした．", "走行実験を行う．", "abstract-only") == []


def test_word_substring_match(tmp_path):
    assert check(tmp_path, "走行実験をした．", "屋外走行実験場がある．", "abstract-only") == []


def test_word_reported_once(tmp_path):
    f = check(tmp_path, "走行実験をした．\n走行実験である．", "本文．", "abstract-only")
    assert [x[1] for x in f] == [3]


def test_short_words_and_digits_ignored(tmp_path):
    f = check(tmp_path, "照明の配置を見る．AB と x と 12345 と 2.5 を使う．", "本文．", "abstract-only")
    assert f == []


def test_word_splitting(tmp_path):
    abstract = "自己位置推定とパーティクルフィルタ，GPS・LiDARの\\textbf{点群地図}を使う．"
    f = check(tmp_path, abstract, "本文．", "abstract-only")
    assert words(f) == ["自己位置推定", "パーティクルフィルタ", "GPS", "LiDAR", "点群地図"]


def test_math_and_args_ignored(tmp_path):
    abstract = "$速度計画$を\\label{sec:abstract}\\cite{yamada2020}した．"
    assert check(tmp_path, abstract, "本文．", "abstract-only") == []


def test_body_math_args_comment_do_not_count(tmp_path):
    body = "$走行実験$ \\label{走行実験} % 走行実験"
    f = check(tmp_path, "走行実験をした．", body, "abstract-only")
    assert words(f) == ["走行実験"]


def test_number_and_unit_are_not_part_of_word(tmp_path):
    abstract = "誤差0.12，0.2\\,m以下，35\\,mm程度で3次元点群を使う．"
    f = check(tmp_path, abstract, "0.12と0.2と35．", "abstract-only")
    assert words(f) == ["3次元点群"]


# ---- 概要の検出 ----

def test_section_star_youshi(tmp_path):
    text = doc("\\section*{要旨}", "走行実験をした．", "\\section{序論}", "本文．")
    _, found = run(tmp_path, {"main.tex": text})
    assert [(f[1], f[3]) for f in found] == [(3, "abstract-only")]


def test_section_abstract_ends_at_next_section(tmp_path):
    text = doc("\\section*{あらまし}", "本文．", "\\section{序論}", "走行実験をした．")
    r, found = run(tmp_path, {"main.tex": text})
    assert found == [] and "概要" not in r.stderr


def test_abstract_environment(tmp_path):
    text = doc("\\begin{abstract}", "走行実験をした．", "\\end{abstract}", "\\section{序論}", "本文．")
    _, found = run(tmp_path, {"main.tex": text})
    assert [(f[1], words([f])[0]) for f in found] == [(3, "走行実験")]


def test_heading_word_not_extracted(tmp_path):
    text = doc("\\chapter*{論文要旨}", "本文．", "\\chapter{序論}", "本文．")
    _, found = run(tmp_path, {"main.tex": text})
    assert found == []


def test_abstract_option(tmp_path):
    files = {
        "main.tex": doc("\\input{front/summary}", "\\chapter{序論}", "本文．"),
        "front/summary.tex": "走行実験をした．\n",
    }
    r, found = run(tmp_path, files, ["--abstract", "summary.tex"])
    assert r.returncode == 0
    assert [(f[0], f[1], f[3]) for f in found] == [("front/summary.tex", 1, "abstract-only")]


def test_abstract_in_input_file(tmp_path):
    files = {
        "main.tex": doc("\\input{front/abstract}", "\\chapter{序論}", "本文．"),
        "front/abstract.tex": "\\chapter*{概要}\n\n走行実験をした．\n",
    }
    _, found = run(tmp_path, files)
    assert [(f[0], f[1]) for f in found] == [("front/abstract.tex", 3)]


def test_english_abstract_not_checked_and_not_body(tmp_path):
    text = doc("\\chapter*{概要}", "走行実験をした．",
               "\\chapter*{Abstract}", "Localization 点群地図 走行実験 0.12",
               "\\chapter{序論}", "本文．")
    _, found = run(tmp_path, {"main.tex": text})
    assert words(of(found, "abstract-only")) == ["走行実験"]
    assert of(found, "abstract-number") == []


def test_english_abstract_environment_skipped(tmp_path):
    text = doc("\\begin{abstract}", "We study localization.", "\\end{abstract}",
               "\\section{序論}", "本文．")
    r, found = run(tmp_path, {"main.tex": text})
    assert found == []
    assert "warning" in r.stderr


# ---- abstract-number ----

def test_number_missing(tmp_path):
    f = check(tmp_path, "これは，\n誤差は0.12である．", "誤差は本文．", "abstract-number")
    assert f == [("main.tex", 4, "WARN", "abstract-number", "概要の数値「0.12」が本文に無い")]


def test_number_present(tmp_path):
    assert check(tmp_path, "0.12と35と132．", "0.12\\,m，35\\,\\%，132回．", "abstract-number") == []


def test_number_no_partial_match(tmp_path):
    f = check(tmp_path, "0.12である．", "0.125と10.12と0.12.5．", "abstract-number")
    assert words(f) == ["0.12"]


def test_number_before_sentence_period(tmp_path):
    assert check(tmp_path, "35である．", "The value is 35.", "abstract-number") == []


def test_single_digit_ignored(tmp_path):
    assert check(tmp_path, "3回と7個．", "本文．", "abstract-number") == []


def test_number_in_body_math(tmp_path):
    body = "$e = 0.12$\n\\begin{equation}\nv = 35\n\\end{equation}"
    assert check(tmp_path, "0.12と35．", body, "abstract-number") == []


def test_number_in_abstract_math_and_args_ignored(tmp_path):
    abstract = "$0.12$と\\ref{fig:35}と\\cite{a2020}と\\vspace{10mm}である．"
    assert check(tmp_path, abstract, "本文．", "abstract-number") == []


def test_number_in_body_args_not_counted(tmp_path):
    f = check(tmp_path, "35である．", "\\ref{fig:35} \\cite{a35}", "abstract-number")
    assert words(f) == ["35"]


def test_fullwidth_digits(tmp_path):
    assert check(tmp_path, "０．１２と３５．", "0.12と35．", "abstract-number") == []
    f = check(tmp_path, "３５である．", "本文．", "abstract-number")
    assert words(f) == ["35"]


# ---- abstract-number-count ----

def test_number_count_two(tmp_path):
    f = check(tmp_path, "これは，\n35と，\n0.12．", "35と0.12．", "abstract-number-count")
    assert f == [("main.tex", 4, "INFO", "abstract-number-count",
                  "概要に数値が 2 個ある（慣習は0〜1個）")]


def test_number_count_one(tmp_path):
    assert check(tmp_path, "35と3．", "35．", "abstract-number-count") == []


# ---- conclusion ----

def conclusion(tmp_path, *after, args=()):
    text = doc("\\chapter{序論}", "本文．値は20．",        # 2, 3
               "\\chapter{結論}",                          # 4
               "走行実験で0.12を得た．",                    # 5
               *after)
    r, found = run(tmp_path, {"main.tex": text}, args)
    assert r.returncode == 0, r.stderr
    return [f for f in found if f[3].startswith("conclusion")]


def test_conclusion_word_and_number(tmp_path):
    assert conclusion(tmp_path) == [
        ("main.tex", 5, "WARN", "conclusion-only", "結論の語「走行実験」が本文に無い"),
        ("main.tex", 5, "WARN", "conclusion-number", "結論の数値「0.12」が本文に無い"),
    ]


def test_conclusion_ends_before_appendix(tmp_path):
    f = conclusion(tmp_path, "\\appendix", "\\chapter{付録}", "点群地図は35．")
    assert words(f) == ["走行実験", "0.12"]


def test_conclusion_ends_before_bibliography(tmp_path):
    for bib in ("\\begin{thebibliography}{9}\n\\bibitem{a} 点群地図, 35．\n\\end{thebibliography}",
                "\\bibliographystyle{junsrt}\n\\bibliography{refs35}"):
        assert words(conclusion(tmp_path, bib)) == ["走行実験", "0.12"]


def test_conclusion_appendix_counts_as_body(tmp_path):
    assert conclusion(tmp_path, "\\appendix", "\\chapter{付録}", "走行実験の値は0.12．") == []


def test_conclusion_section_level(tmp_path):
    text = doc("\\section{序論}", "本文．", "\\section{おわりに}", "走行実験をした．",
               "\\section*{謝辞}", "点群地図に感謝する．")
    _, found = run(tmp_path, {"main.tex": text})
    assert words(of(found, "conclusion-only")) == ["走行実験"]


def test_conclusion_last_heading(tmp_path):
    text = doc("\\chapter{まとめ方}", "点群地図．", "\\chapter{結言}", "走行実験をした．")
    _, found = run(tmp_path, {"main.tex": text})
    assert words(of(found, "conclusion-only")) == ["走行実験"]


def test_conclusion_option(tmp_path):
    files = {
        "main.tex": doc("\\chapter{序論}", "本文．", "\\input{end}"),
        "end.tex": "\n走行実験をした．\n",
    }
    _, found = run(tmp_path, files, ["--conclusion", "end.tex"])
    assert [(f[0], f[1], f[3]) for f in found] == [("end.tex", 2, "conclusion-only")]


def test_abstract_body_includes_conclusion(tmp_path):
    text = doc("\\chapter*{概要}", "走行実験をした．", "\\chapter{結論}", "走行実験をした．")
    _, found = run(tmp_path, {"main.tex": text})
    assert of(found, "abstract-only") == []
    # 結論の語は概要にあっても本文には数えない
    assert words(of(found, "conclusion-only")) == ["走行実験"]


# ---- CLI ----

def test_no_abstract_warns_and_continues(tmp_path):
    text = doc("\\chapter{序論}", "本文．", "\\chapter{結論}", "走行実験をした．")
    r, found = run(tmp_path, {"main.tex": text})
    assert r.returncode == 0
    assert "warning" in r.stderr and "概要" in r.stderr
    assert [f[3] for f in found] == ["conclusion-only"]


def test_no_conclusion_warns(tmp_path):
    r, found = run(tmp_path, {"main.tex": doc("\\chapter*{概要}", "本文．", "\\chapter{序論}", "本文．")})
    assert r.returncode == 0
    assert "warning" in r.stderr and "結論" in r.stderr
    assert found == []


def test_clean_document(tmp_path):
    text = doc("\\chapter*{概要}", "走行実験で誤差0.12を得た．",
               "\\chapter{序論}", "走行実験で誤差は0.12であった．",
               "\\chapter{結論}", "走行実験をした．")
    r, found = run(tmp_path, {"main.tex": text})
    assert r.returncode == 0 and found == [] and r.stderr == ""
    assert r.stdout.strip() == "# summary: ERROR 0, WARN 0, INFO 0"


def test_output_format(tmp_path):
    text = doc("\\chapter*{概要}", "走行実験をした．", "\\chapter{結論}", "本文．")
    r, _ = run(tmp_path, {"main.tex": text})
    assert r.returncode == 0
    lines = r.stdout.splitlines()
    assert lines[0] == "main.tex:3: [WARN] abstract-only: 概要の語「走行実験」が本文に無い | 走行実験をした．"
    assert lines[-1] == "# summary: ERROR 0, WARN 1, INFO 0"


def test_unreadable_root_nonzero(tmp_path):
    r, _ = run(tmp_path, {}, root="none.tex")
    assert r.returncode != 0


def test_page_style_argument_is_not_a_word(tmp_path):
    assert check(tmp_path, "\\thispagestyle{empty}\n走行実験を行った．", "走行実験を行った．", "abstract-only") == []


def test_hyphenated_name_is_one_word(tmp_path):
    f = check(tmp_path, "競技会AB-Formulaで評価した．", "競技会AB-Formulaで評価した．", "abstract-only")
    assert f == []
    f = check(tmp_path, "AB-Formulaで評価した．", "ABの大会とFormulaの車両で評価した．", "abstract-only")
    assert [x[4] for x in f] == ["概要の語「AB-Formula」が本文に無い"]


def test_keyword_line_is_skipped(tmp_path):
    f = check(tmp_path, "走行実験を行った．\n\\noindent キーワード: 要因分析，経路追従", "走行実験を行った．", "abstract-only")
    assert f == []
    f = check(tmp_path, "走行実験を行った．\nKeywords: factor analysis", "走行実験を行った．", "abstract-only")
    assert f == []


def test_mixed_script_word_found_as_parts(tmp_path):
    # 和文と英数字がつながった語は、それぞれが本文にあれば本文にある語として扱う
    f = check(tmp_path, "競技会AB-Formulaで評価した．", "競技会を開いた．AB-Formulaで評価した．", "abstract-only")
    assert f == []
    f = check(tmp_path, "競技会AB-Formulaで評価した．", "AB-Formulaで評価した．", "abstract-only")
    assert [x[4] for x in f] == ["概要の語「競技会AB-Formula」が本文に無い"]
