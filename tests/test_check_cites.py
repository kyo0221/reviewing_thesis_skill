import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_cites.py"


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
    if "--list" not in args:
        for line in r.stdout.splitlines():
            if line.startswith("#"):
                continue
            head = line.split(" | ")[0]
            path, ln, rest = head.split(":", 2)
            sev, cid, msg = rest.strip().split(" ", 2)
            found.append((path, int(ln), sev.strip("[]"), cid.rstrip(":"), msg))
    return r, found


def doc(body, pre=""):
    return pre + "\\begin{document}\n" + body + "\n\\end{document}\n"


def of(found, cid):
    return [f for f in found if f[3] == cid]


def entry(key, type_="article", **over):
    """必要な項目がそろった架空のエントリ。値が None の項目は出さない。"""
    fields = {"author": "A. Writer", "title": "Study of %s objects in general" % key,
              "journal": "Journal of Examples", "volume": "1", "pages": "1--2",
              "year": "2020"}
    fields.update(over)
    body = "".join(",\n  %s = {%s}" % (k, v) for k, v in fields.items() if v is not None)
    return "@%s{%s%s\n}\n" % (type_, key, body)


def with_bib(body, bib):
    return {"main.tex": doc(body + "\n\\bibliography{refs}"), "refs.bib": bib}


def bibrun(tmp_path, bib, body="\\nocite{*}", args=()):
    return run(tmp_path, with_bib(body, bib), args)


# ---- BibTeX の読み込み ----

def test_parse_nested_braces(tmp_path):
    bib = "@book{a, author={X}, title = {A {B}ook {of {deep}} things}, year={2020}, publisher={P}}\n"
    r, found = bibrun(tmp_path, bib)
    assert found == []
    r, _ = bibrun(tmp_path, bib, "\\cite{a}", ["--list"])
    assert "[a] @book 2020 A {B}ook {of {deep}} things" in r.stdout


def test_parse_quoted_and_numeric_values(tmp_path):
    bib = ('@article{a, author = "X, Y", title = "Quoted {"}title{"} here",\n'
           ' journal = "J", volume = 3, pages = "1--2", year = 2020}\n')
    r, found = bibrun(tmp_path, bib)
    assert found == []
    r, _ = bibrun(tmp_path, bib, "\\cite{a}", ["--list"])
    assert "[a] @article 2020 Quoted" in r.stdout


def test_parse_trailing_comma_and_case(tmp_path):
    bib = ("@ARTICLE{a,\n  Author = {X}, TITLE = {T one}, Journal={J}, VOLUME=1, Pages={1}, Year=2020,\n}\n"
           "@Article{b,\n  author={Y}, title={T two}, journal={J}, volume=1, pages={1}, year=2021}\n")
    r, found = bibrun(tmp_path, bib)
    assert found == []
    r, _ = bibrun(tmp_path, bib, "\\cite{a,b}", ["--list"])
    assert "[a] @article 2020 T one" in r.stdout
    assert "[b] @article 2021 T two" in r.stdout


def test_parse_skips_comment_string_preamble_and_percent(tmp_path):
    bib = ("@comment{ @article{ghost1, title={x}} }\n"
           "@string{jx = \"Journal\"}\n"
           "@preamble{ \"\\newcommand{\\x}{y}\" }\n"
           "% @article{ghost2, title={x}}\n"
           + entry("real"))
    r, found = bibrun(tmp_path, bib, "", [])
    assert [(f[3], f[4].split(": ")[-1]) for f in found] == [("bib-unused", "real")]


def test_parse_multiple_entries_and_start_line(tmp_path):
    bib = "% head\n\n" + entry("a") + "\n\n" + entry("b")
    r, found = bibrun(tmp_path, bib, "")
    lines = bib.split("\n")
    want = [i + 1 for i, l in enumerate(lines) if l.startswith("@")]
    assert [(f[0], f[1]) for f in found] == [("refs.bib", n) for n in want]


# ---- cite-undefined ----

def test_undefined_key_is_error(tmp_path):
    r, found = bibrun(tmp_path, entry("a"), "\\cite{a}\n\\cite{nothing}")
    u = of(found, "cite-undefined")
    assert u == [("main.tex", 3, "ERROR", "cite-undefined", "文献リストに無いキーを引用: nothing")]
    assert r.returncode == 1


def test_undefined_one_of_two(tmp_path):
    r, found = bibrun(tmp_path, entry("a"), "\\cite{a, zz}")
    u = of(found, "cite-undefined")
    assert [f[4] for f in u] == ["文献リストに無いキーを引用: zz"]
    assert not of(found, "bib-unused")


def test_optional_args_and_variants(tmp_path):
    body = "\\citep[p.~3]{a} \\citet[see][p.~3]{b} \\citeauthor*{c} \\citeyear{d,\n e}"
    bib = "".join(entry(k) for k in "abcde")
    r, found = bibrun(tmp_path, bib, body)
    assert not of(found, "cite-undefined") and not of(found, "bib-unused")
    r, found = bibrun(tmp_path, entry("x"), "\\citep[p.~3]{a}")
    assert [f[4] for f in of(found, "cite-undefined")] == ["文献リストに無いキーを引用: a"]


def test_bibitem_defines_keys(tmp_path):
    body = ("\\cite{a,b}\n\\begin{thebibliography}{9}\n\\bibitem{a} A.\n"
            "\\bibitem[B20]{b} B.\n\\end{thebibliography}")
    r, found = run(tmp_path, {"main.tex": doc(body)})
    assert found == []
    assert r.returncode == 0


def test_comment_and_verbatim_cites_ignored(tmp_path):
    body = "% \\cite{no1}\n\\begin{verbatim}\n\\cite{no2}\n\\end{verbatim}\n\\verb|\\cite{no3}|\n\\cite{a}"
    r, found = bibrun(tmp_path, entry("a"), body)
    assert found == []


def test_newcommand_parameter_and_citestyle_ignored(tmp_path):
    files = with_bib("\\citestyle{plain}\n\\cite{a}", entry("a"))
    files["main.tex"] = "\\newcommand{\\mycite}[1]{\\cite{#1}}\n" + files["main.tex"]
    r, found = run(tmp_path, files)
    assert found == []


def test_no_bibliography_at_all_warns(tmp_path):
    r, found = run(tmp_path, {"main.tex": doc("\\cite{a}")})
    assert found == []
    assert "warning" in r.stderr
    assert r.returncode == 0


def test_missing_bib_file_warns(tmp_path):
    r, found = run(tmp_path, {"main.tex": doc("\\cite{a}\n\\bibliography{gone}")})
    assert "gone.bib" in r.stderr
    assert not of(found, "cite-undefined")


# ---- bib-unused ----

def test_unused_entry_is_info(tmp_path):
    r, found = bibrun(tmp_path, entry("a") + entry("b"), "\\cite{a}")
    assert [(f[2], f[3], f[4]) for f in found] == [("INFO", "bib-unused", "本文で引用されていない文献: b")]
    assert r.returncode == 0


def test_unused_bibitem(tmp_path):
    body = "\\begin{thebibliography}{9}\n\\bibitem{a} A.\n\\end{thebibliography}"
    r, found = run(tmp_path, {"main.tex": doc(body)})
    assert [(f[0], f[1], f[3]) for f in found] == [("main.tex", 3, "bib-unused")]


def test_nocite_star(tmp_path):
    r, found = bibrun(tmp_path, entry("a") + entry("b"), "\\nocite{*}")
    assert found == []


def test_nocite_key(tmp_path):
    r, found = bibrun(tmp_path, entry("a") + entry("b"), "\\nocite{a}")
    assert [f[4] for f in of(found, "bib-unused")] == ["本文で引用されていない文献: b"]


# ---- bib-field ----

def fields_of(tmp_path, bib):
    r, found = bibrun(tmp_path, bib)
    return [f[4] for f in of(found, "bib-field")]


def test_field_article_missing_joined(tmp_path):
    msg = fields_of(tmp_path, entry("a", journal=None, volume=None, pages=None))
    assert msg == ["a（@article）に項目が無い: journal, volume, pages"]


def test_field_complete_and_journaltitle(tmp_path):
    assert fields_of(tmp_path, entry("a")) == []
    assert fields_of(tmp_path, entry("a", journal=None, journaltitle="J")) == []


def test_field_common(tmp_path):
    msg = fields_of(tmp_path, entry("a", "misc", title=None, author=None, year=None))
    assert msg == ["a（@misc）に項目が無い: title, author, year"]


def test_field_alternatives(tmp_path):
    assert fields_of(tmp_path, entry("a", year=None, date="2020-01-01")) == []
    for alt in ("editor", "organization", "institution"):
        assert fields_of(tmp_path, entry("a", author=None, **{alt: "Org"})) == []


def test_field_empty_value_is_missing(tmp_path):
    assert fields_of(tmp_path, entry("a", year="")) == ["a（@article）に項目が無い: year"]


def test_field_inproceedings(tmp_path):
    for t in ("inproceedings", "conference"):
        assert fields_of(tmp_path, entry("a", t, pages=None)) == [
            "a（@%s）に項目が無い: booktitle, pages" % t]


def test_field_book(tmp_path):
    assert fields_of(tmp_path, entry("a", "book")) == ["a（@book）に項目が無い: publisher"]


def test_field_thesis(tmp_path):
    assert fields_of(tmp_path, entry("a", "mastersthesis")) == ["a（@mastersthesis）に項目が無い: school"]
    assert fields_of(tmp_path, entry("a", "phdthesis", institution="U")) == []


def test_field_techreport(tmp_path):
    assert fields_of(tmp_path, entry("a", "techreport")) == ["a（@techreport）に項目が無い: institution"]


def test_field_output_format(tmp_path):
    r, _ = bibrun(tmp_path, entry("a", pages=None))
    line = r.stdout.splitlines()[0]
    assert line == "refs.bib:1: [WARN] bib-field: a（@article）に項目が無い: pages | @article{a,"
    assert r.stdout.splitlines()[-1] == "# summary: ERROR 0, WARN 1, INFO 0"


# ---- bib-urldate ----

def urls(tmp_path, type_="misc", **over):
    over.setdefault("url", "https://example.com/x")
    r, found = bibrun(tmp_path, entry("w", type_, **over))
    return [f[4] for f in of(found, "bib-urldate")]


def test_urldate_missing(tmp_path):
    for t in ("misc", "online", "electronic", "www"):
        assert urls(tmp_path, t) == ["w: Web 資料に参照日が無い"]


def test_urldate_howpublished(tmp_path):
    assert urls(tmp_path, url=None, howpublished="\\url{http://example.com}") != []
    assert urls(tmp_path, url=None, howpublished="leaflet") == []


def test_urldate_present(tmp_path):
    assert urls(tmp_path, urldate="2025-01-10") == []
    assert urls(tmp_path, note="参照 2025-01-10") == []
    assert urls(tmp_path, note="Accessed: 2025-01-10") == []


def test_urldate_not_for_article(tmp_path):
    assert urls(tmp_path, "article") == []


# ---- bib-duplicate ----

def dups(tmp_path, a, b):
    r, found = bibrun(tmp_path, a + b)
    return [(f[1], f[4]) for f in of(found, "bib-duplicate")]


def test_duplicate_doi(tmp_path):
    a = entry("a", doi="10.1000/ABC")
    b = entry("b", doi=" https://doi.org/10.1000/abc ")
    assert dups(tmp_path, a, b) == [(a.count("\n") + 1, "b は a と同じ文献（doi が一致）")]


def test_duplicate_title(tmp_path):
    a = entry("a", title="A Survey of Imaginary Things")
    b = entry("b", title="a {S}urvey of {IMAGINARY} things.")
    assert [d[1] for d in dups(tmp_path, a, b)] == ["b は a と同じ文献（題目が一致）"]


def test_duplicate_short_title_ignored(tmp_path):
    assert dups(tmp_path, entry("a", title="Preface"), entry("b", title="Preface")) == []


# ---- 文献リストの指定 ----

def test_bibliography_and_addbibresource(tmp_path):
    for cmd in ("\\bibliography{lib/refs}", "\\addbibresource{lib/refs.bib}"):
        files = {"main.tex": doc("\\cite{a} \\cite{zz}\n" + cmd), "lib/refs.bib": entry("a", pages=None)}
        r, found = run(tmp_path, files)
        assert [f[4] for f in of(found, "cite-undefined")] == ["文献リストに無いキーを引用: zz"]
        assert of(found, "bib-field")[0][0] == "lib/refs.bib"


def test_bibliography_multiple(tmp_path):
    files = {"main.tex": doc("\\cite{a,b}\n\\bibliographystyle{plain}\n\\bibliography{one, two}"),
             "one.bib": entry("a"), "two.bib": entry("b")}
    r, found = run(tmp_path, files)
    assert found == [] and r.stderr == ""


def test_bib_option(tmp_path):
    files = {"main.tex": doc("\\cite{a}\\bibliography{ignored}"), "other.bib": entry("a")}
    r, found = run(tmp_path, files, ["--bib", str(tmp_path / "other.bib")])
    assert found == [] and r.stderr == ""


def test_cite_in_input_file_location(tmp_path):
    files = with_bib("\\input{ch/a}", entry("a"))
    files["ch/a.tex"] = "一行目．\n\\cite{a}と\\cite{zz}．\n"
    r, found = run(tmp_path, files)
    assert [(f[0], f[1]) for f in of(found, "cite-undefined")] == [("ch/a.tex", 2)]


# ---- --list ----

def listing(tmp_path, body, bib):
    r, _ = bibrun(tmp_path, bib, body, ["--list"])
    assert r.returncode == 0
    return r.stdout.splitlines()


def test_list_order_and_unused(tmp_path):
    bib = "".join(entry(k) for k in ("a", "b", "d", "c"))
    out = listing(tmp_path, "後者\\cite{b}．\n前者\\cite{a}．\n再び\\cite{b}．", bib)
    heads = [l for l in out if l.startswith("[")]
    assert [h.split("]")[0] for h in heads] == ["[b", "[a", "[c", "[d"]
    assert heads[0] == "[b] @article 2020 Study of b objects in general"
    assert out[1:3] == ["  main.tex:2: 後者\\cite{b}．", "  main.tex:4: 再び\\cite{b}．"]
    assert out[out.index(heads[2]) + 1] == "  (引用なし)"
    assert not any(l.startswith("# summary") for l in out)


def test_list_title_truncated(tmp_path):
    out = listing(tmp_path, "\\cite{a}", entry("a", title="x" * 80))
    assert out[0] == "[a] @article 2020 " + "x" * 60


def test_list_sentence_split_and_joined(tmp_path):
    body = ("前の文．対象は\n  次の行に続き\\cite{a}，\nここで終わる。次の文．\n"
            "First one. Then v1.5 is used \\cite[p. 3]{b}. Last.")
    out = listing(tmp_path, body, entry("a") + entry("b"))
    assert "  main.tex:3: 対象は 次の行に続き\\cite{a}， ここで終わる。" in out
    assert "  main.tex:5: Then v1.5 is used \\cite[p. 3]{b}." in out


def test_list_paragraph_boundary(tmp_path):
    body = "\\section{見出し}\n前の段落\n\n本文\\cite{a}の途中\n% コメント\n続き\n\n次の段落"
    out = listing(tmp_path, body, entry("a"))
    assert "  main.tex:5: 本文\\cite{a}の途中 続き" in out


def test_list_long_sentence_truncated(tmp_path):
    body = "あ" * 200 + "\\cite{a}" + "い" * 200 + "．"
    out = listing(tmp_path, body, entry("a"))
    s = out[1].split(": ", 1)[1]
    assert len(s) == 120 and "\\cite{a}" in s
    assert s.startswith("あ" * 40) and s.endswith("い" * 40)


def test_list_bibitem(tmp_path):
    body = "文\\cite{a}．\n\n\\begin{thebibliography}{9}\n\\bibitem{a} A.\n\\bibitem{b} B.\n\\end{thebibliography}"
    r, _ = run(tmp_path, {"main.tex": doc(body)}, ["--list"])
    assert r.stdout.splitlines() == ["[a] bibitem", "  main.tex:2: 文\\cite{a}．",
                                     "[b] bibitem", "  (引用なし)"]


# ---- 全体 ----

def test_clean_document(tmp_path):
    r, found = bibrun(tmp_path, entry("a"), "本文\\cite{a}．")
    assert found == [] and r.stderr == ""
    assert r.stdout == "# summary: ERROR 0, WARN 0, INFO 0\n"
    assert r.returncode == 0
