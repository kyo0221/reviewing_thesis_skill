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


# ---- include / comment / CLI ----

def test_include_recursion_and_order(tmp_path):
    files = {
        "main.tex": doc("\\include{ch/a}\n\\input{b.tex}"),
        "ch/a.tex": "センサー\n\\input{ch/c}\n",
        "ch/c.tex": "モーター\n",
        "b.tex": "サーバー\n",
    }
    r, found = run(tmp_path, files)
    w = of(found, "word")
    assert [(f[0], f[1]) for f in w] == [("ch/a.tex", 1), ("ch/c.tex", 1), ("b.tex", 1)]


def test_missing_include_warns_and_continues(tmp_path):
    r, found = run(tmp_path, {"main.tex": doc("\\input{nothing}\nセンサー")})
    assert "nothing" in r.stderr
    assert len(of(found, "word")) == 1


def test_comment_excluded_but_escaped_percent_kept(tmp_path):
    w = one(tmp_path, "% センサー\n50\\% センサー % モーター", "word")
    assert [f[1] for f in w] == [3]
    assert len(w) == 1


def test_exit_code_and_summary(tmp_path):
    r, _ = run(tmp_path, {"main.tex": doc("\\todo{x}")})
    assert r.returncode == 1
    assert "# summary: ERROR 1, WARN 0, INFO 0" in r.stdout
    r, _ = run(tmp_path, {"main.tex": doc("あいう")})
    assert r.returncode == 0
    assert r.stdout.strip().endswith("# summary: ERROR 0, WARN 0, INFO 0")


def test_only_filter(tmp_path):
    r, found = run(tmp_path, {"main.tex": doc("\\todo{x} センサー")}, ["--only", "todo"])
    assert {f[3] for f in found} == {"todo"}
    r, found = run(tmp_path, {"main.tex": doc("\\todo{x} センサー")}, ["--only", "word,todo"])
    assert {f[3] for f in found} == {"todo", "word"}


def test_files_filter_keeps_global_labels(tmp_path):
    files = {
        "main.tex": doc("\\include{a}\n\\include{b}"),
        "a.tex": "センサー \\label{sec:a}\n",
        "b.tex": "センサー \\ref{sec:a}\n",
    }
    r, found = run(tmp_path, files, ["--files", "b.tex"])
    assert {f[0] for f in found} == {"b.tex"}
    assert not of(found, "ref-undefined")
    r, found = run(tmp_path, files, ["--files", "a.tex"])
    assert not of(found, "label-unused")


def test_output_format(tmp_path):
    r, _ = run(tmp_path, {"main.tex": doc("あ" * 3 + "センサー")})
    line = r.stdout.splitlines()[0]
    assert line.startswith("main.tex:2: [WARN] word: ")
    assert " | " in line


def test_verbatim_skipped(tmp_path):
    body = "\\begin{verbatim}\nセンサー \\todo{x} 10/12\n\\end{verbatim}\n\\begin{lstlisting}\nセンサー\n\\end{lstlisting}"
    r, found = run(tmp_path, {"main.tex": doc(body)})
    assert found == []


# ---- word ----

def test_word_detected(tmp_path):
    assert len(one(tmp_path, "センサーとモーター", "word")) == 2


def test_word_not_in_args_or_math(tmp_path):
    body = "\\label{センサー} \\ref{センサー} \\cite{センサー} \\includegraphics{センサー.png} $センサー$ \\[ センサー \\]"
    assert one(tmp_path, body, "word") == []


def test_word_extra_rules_added_to_default(tmp_path):
    rules = tmp_path / "extra.tsv"
    rules.write_text("# c\n\nERROR\tfoobar\tダメ\n", encoding="utf-8")
    r, found = run(tmp_path, {"main.tex": doc("foobar センサー")}, ["--rules", str(rules)])
    w = of(found, "word")
    assert {f[2] for f in w} == {"ERROR", "WARN"}


def test_word_percent_and_adverb(tmp_path):
    assert len(one(tmp_path, "50％ とても良い", "word")) == 2
    assert one(tmp_path, "50\\% 良い", "word") == []


# ---- todo ----

def test_todo_detected(tmp_path):
    t = one(tmp_path, "a\\todo{x}\n\\figplaceholder{y}", "todo")
    assert [(f[1], f[2]) for f in t] == [(2, "ERROR"), (3, "ERROR")]


def test_todo_preamble_newcommand_ignored(tmp_path):
    pre = "\\newcommand{\\figplaceholder}[1]{\\todo{#1}}\n"
    assert one(tmp_path, "本文", "todo", pre=pre) == []


# ---- label-unused / ref-undefined ----

def test_label_unused_float_vs_other(tmp_path):
    body = (
        "\\begin{figure}\\caption{A}\\label{x:one}\\end{figure}\n"
        "\\begin{table}\\caption{A}\\label{foo}\\end{table}\n"
        "\\begin{equation}\\label{eq:a}\\end{equation}\n"
        "\\label{fig:outside}\n"
    )
    r = {(f[2]) for f in one(tmp_path, body, "label-unused")}
    assert r == {"WARN", "INFO"}
    l = one(tmp_path, body, "label-unused")
    sev = {f[1]: f[2] for f in l}
    assert sev[2] == "WARN" and sev[3] == "WARN" and sev[4] == "INFO" and sev[5] == "INFO"


def test_label_used_not_reported(tmp_path):
    body = "\\label{a}\\label{b}\\label{c}\n\\eqref{a} \\figref{b} \\cref{c,a}"
    assert one(tmp_path, body, "label-unused") == []


def test_ref_undefined(tmp_path):
    body = "\\label{a}\n\\cref{a,b}\\ref{c}"
    u = one(tmp_path, body, "ref-undefined")
    assert len(u) == 2 and all(f[2] == "ERROR" for f in u)
    assert one(tmp_path, "\\label{a}\\secref{a}", "ref-undefined") == []


# ---- float-before-ref ----

def test_float_before_ref_detected(tmp_path):
    body = "\\begin{figure}\n\\label{fig:a}\n\\end{figure}\n本文 \\figref{fig:a}"
    f = one(tmp_path, body, "float-before-ref")
    assert [(x[1], x[2]) for x in f] == [(2, "WARN")]


def test_float_after_ref_ok(tmp_path):
    body = "本文 \\figref{fig:a}\n\\begin{figure*}\n\\label{fig:a}\n\\end{figure*}"
    assert one(tmp_path, body, "float-before-ref") == []


def test_float_never_referenced_not_reported(tmp_path):
    body = "\\begin{table}\n\\label{tab:a}\n\\end{table}"
    assert one(tmp_path, body, "float-before-ref") == []


def test_float_subfigure_ref_counts(tmp_path):
    body = (
        "\\begin{figure}\n\\begin{subfigure}\\label{fig:sub}\\end{subfigure}\n\\end{figure}\n"
        "\\ref{fig:sub}"
    )
    assert len(one(tmp_path, body, "float-before-ref")) == 1
    body2 = "\\ref{fig:sub}\n" + body.rsplit("\\ref", 1)[0]
    assert one(tmp_path, body2, "float-before-ref") == []


# ---- caption ----

def test_caption_ja_detected(tmp_path):
    body = "\\caption{日本語}\n\\subcaption{カタカナ}\n\\caption{ok {nested} text}"
    c = one(tmp_path, body, "caption-ja")
    assert [f[1] for f in c] == [2, 3] and all(f[2] == "WARN" for f in c)


def test_caption_ja_multiline_nested_and_short(tmp_path):
    body = "\\caption{English {\\bf bold}\n  more 漢字\n}\n\\caption[短題]{English}\n\\caption[Short]{English}"
    c = one(tmp_path, body, "caption-ja")
    assert [f[1] for f in c] == [2, 5]


def test_caption_ja_english_ok(tmp_path):
    assert one(tmp_path, "\\caption{Lap time $T$ [s]}", "caption-ja") == []


def test_caption_cite(tmp_path):
    body = "\\caption{Result \\cite{a}}\n\\caption[Short]{Result \\cite{a}}\n\\caption[Short \\cite{a}]{x}\n\\caption{Plain}"
    c = one(tmp_path, body, "caption-cite")
    assert [f[1] for f in c] == [2]


# ---- date ----

def test_date_detected(tmp_path):
    body = "10月27日\n2026年10月\n2026-10-27\n2026/10/27\n10/27 に実施"
    d = one(tmp_path, body, "date")
    assert [f[1] for f in d] == [2, 3, 4, 5, 6]
    assert all(f[2] == "WARN" for f in d)


def test_date_not_detected(tmp_path):
    body = "速度 5 m/s と 3m/s と km/h\n$10/27$\n\\[ 1/2 \\]\n\\label{fig:a_10/27}"
    assert one(tmp_path, body, "date") == []


def test_date_preamble_and_date_cmd(tmp_path):
    pre = "\\date{2026年10月27日}\n\\newcommand{\\d}{2026-10-27}\n"
    assert one(tmp_path, "本文\n\\date{2026年12月16日}", "date", pre=pre) == []


# ---- hline / eq-ref-style ----

def test_hline(tmp_path):
    body = "\\begin{tabular}{cc}\n\\hline\na&b\\\\\n\\end{tabular}\n\\hline\n"
    h = one(tmp_path, body, "hline", args=("--only", "hline"))
    assert [(f[1], f[2]) for f in h] == [(3, "INFO")]
    assert one(tmp_path, body, "hline") == []


def test_eq_ref_style(tmp_path):
    body = "式\\ref{eq:a}\n式(\\ref{eq:a})\n式（\\ref{eq:a}）\n\\eqnref{eq:a}\n\\label{eq:a}"
    e = one(tmp_path, body, "eq-ref-style")
    assert [f[1] for f in e] == [2, 3, 4] and all(f[2] == "INFO" for f in e)


def test_date_fraction_scale_not_detected(tmp_path):
    body = "1/5-scale vehicle と 1/10倍 と 1/2分"
    assert one(tmp_path, body, "date") == []
