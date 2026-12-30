import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_inventory.py"


def write(tmp_path, files):
    for name, text in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


def execute(tmp_path, args=(), root="main.tex"):
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(tmp_path / root), *args],
        capture_output=True, text=True,
    )


def parse(stdout):
    found = []
    for line in stdout.splitlines():
        if line.startswith("#"):
            continue
        head = line.split(" | ")[0]
        path, ln, rest = head.split(":", 2)
        sev, cid, msg = rest.strip().split(" ", 2)
        found.append((path, int(ln), sev.strip("[]"), cid.rstrip(":"), msg))
    return found


def run(tmp_path, files, args=()):
    write(tmp_path, files)
    r = execute(tmp_path, args)
    assert r.returncode == 0, r.stderr
    return r, parse(r.stdout)


def doc(body, pre=""):
    return pre + "\\begin{document}\n" + body + "\n\\end{document}\n"


def of(tmp_path, body, cid, args=()):
    _, found = run(tmp_path, {"main.tex": doc(body)}, args)
    return [f for f in found if f[3] == cid]


def fig(label="fig:x", inner="", env="figure"):
    lab = "\\label{%s}" % label if label else ""
    return "\\begin{%s}\n%s\\caption{Cap}%s\n\\end{%s}\n" % (env, inner, lab, env)


AU = "appendix-unreferenced"
ASU = "appendix-section-unreferenced"
SINGLE = "float-single-ref"
IMG = "image-unused"


# ---- appendix-unreferenced ----

def test_appendix_float_unreferenced(tmp_path):
    f = of(tmp_path, "本文\n\\appendix\n" + fig(), AU)
    assert f == [("main.tex", 4, "WARN", AU, "付録の figure（fig:x）は本文から参照されていない")]


def test_appendix_float_referenced_from_body(tmp_path):
    assert of(tmp_path, "\\figref{fig:x}\n\\appendix\n" + fig(), AU) == []


def test_appendix_float_referenced_only_from_appendix(tmp_path):
    body = "本文\n\\appendix\n\\ref{fig:x} \\ref{fig:x}\n" + fig()
    f = of(tmp_path, body, AU)
    assert [x[4] for x in f] == ["付録の figure（fig:x）は本文から参照されていない（付録内から 2 回）"]


def test_appendix_table_without_label(tmp_path):
    f = of(tmp_path, "本文\n\\appendix\n" + fig(None, env="table*"), AU)
    assert [x[4] for x in f] == ["付録の table（ラベルなし）は本文から参照されていない"]


# ---- appendix-section-unreferenced ----

SEC = "\\appendix\n\\section{補足の\\textbf{条件}}\\label{sec:a}\n説明\n" + fig()


def test_appendix_section_unreferenced(tmp_path):
    f = of(tmp_path, "本文\n" + SEC, ASU)
    assert f == [("main.tex", 4, "WARN", ASU,
                  "付録の節「補足の\\textbf{条件}」は，節も中の図表も本文から参照されていない")]


def test_appendix_section_label_referenced(tmp_path):
    assert of(tmp_path, "付録\\ref{sec:a}\n" + SEC, ASU) == []


def test_appendix_section_float_referenced(tmp_path):
    assert of(tmp_path, "\\ref{fig:x}\n" + SEC, ASU) == []


def test_appendix_section_without_label(tmp_path):
    assert len(of(tmp_path, "本文\n\\appendix\n\\section*{A}\n説明", ASU)) == 1
    assert of(tmp_path, "\\ref{fig:x}\n\\appendix\n\\section{A}\n" + fig(), ASU) == []


def test_label_inside_environment_is_not_heading_label(tmp_path):
    body = ("\\ref{eq:a}\n\\appendix\n\\section{A}\n"
            "\\begin{equation}\\label{eq:a}\\end{equation}")
    assert len(of(tmp_path, body, ASU)) == 1


def test_appendix_chapter(tmp_path):
    body = "\\appendix\n\\chapter{付録A}\\label{ch:a}\n\\section{節}\\label{sec:a}\n" + fig()
    assert len(of(tmp_path, "本文\n" + body, ASU)) == 2
    assert of(tmp_path, "\\ref{fig:x}\n" + body, ASU) == []
    f = of(tmp_path, "\\ref{ch:a}\n" + body, ASU)
    assert [x[4].split("」")[0] for x in f] == ["付録の節「節"]


# ---- appendix range ----

def test_no_appendix(tmp_path):
    body = "\\section{A}\n" + fig()
    assert of(tmp_path, body, AU) == []
    assert of(tmp_path, body, ASU) == []


def test_bibliography_is_not_appendix(tmp_path):
    body = "\\appendix\n\\begin{thebibliography}{9}\n\\section{B}\n" + fig() + "\\end{thebibliography}"
    assert of(tmp_path, body, AU) == []
    assert of(tmp_path, body, ASU) == []
    body = "\\appendix\n\\bibliography{refs}\n" + fig()
    assert of(tmp_path, body, AU) == []


# ---- float-single-ref ----

def test_float_single_ref(tmp_path):
    f = of(tmp_path, "\\ref{fig:x}\n" + fig(), SINGLE, args=["--all"])
    assert f == [("main.tex", 3, "INFO", SINGLE, "figure（fig:x）は 1 回しか参照されていない")]


def test_float_single_ref_hidden_by_default(tmp_path):
    assert of(tmp_path, "\\ref{fig:x}\n" + fig(), SINGLE) == []


def test_float_two_or_zero_refs(tmp_path):
    assert of(tmp_path, "\\ref{fig:x} \\ref{fig:x}\n" + fig(), SINGLE, args=["--all"]) == []
    assert of(tmp_path, fig(), SINGLE, args=["--all"]) == []


def test_ref_inside_own_env_not_counted(tmp_path):
    inner = "\\ref{fig:x}\n"
    assert of(tmp_path, fig(inner=inner), SINGLE, args=["--all"]) == []
    assert len(of(tmp_path, "\\ref{fig:x}\n" + fig(inner=inner), SINGLE, args=["--all"])) == 1


def test_subfigure_label_counts_for_parent(tmp_path):
    inner = "\\begin{subfigure}{1cm}\\label{fig:sub}\\end{subfigure}\n"
    f = of(tmp_path, "\\subref{fig:sub}\n" + fig(inner=inner), SINGLE, args=["--all"])
    assert [x[4] for x in f] == ["figure（fig:x）は 1 回しか参照されていない"]
    body = "\\ref{fig:sub}\n\\appendix\n" + fig(inner=inner)
    assert of(tmp_path, body, AU) == []


# ---- image-unused ----

def images(*names):
    return {n: "x" for n in names}


def img_run(tmp_path, body, files, args=()):
    all_files = {"main.tex": doc(body)}
    all_files.update(files)
    _, found = run(tmp_path, all_files, args)
    return [f[0] for f in found if f[3] == IMG]


def test_image_unused(tmp_path):
    files = images("images/a.pdf", "images/b.png", "images/c.jpg")
    body = "\\includegraphics{images/a.pdf}\n\\includegraphics[width=\\linewidth]{images/b.png}"
    write(tmp_path, dict(files, **{"main.tex": doc(body)}))
    r = execute(tmp_path)
    assert r.stdout.splitlines() == [
        "images/c.jpg:0: [INFO] image-unused: どこからも読み込まれていない | ",
        "# summary: ERROR 0, WARN 0, INFO 1",
    ]


def test_image_without_extension(tmp_path):
    files = images("images/a.pdf", "images/b.eps")
    assert img_run(tmp_path, "\\includegraphics{images/a}", files) == ["images/b.eps"]


def test_images_option(tmp_path):
    files = images("images/a.pdf", "other/o.png", "other/deep/d.png")
    body = "\\includegraphics{images/a}"
    assert img_run(tmp_path, body, files) == []
    assert img_run(tmp_path, body, files, ("--images", str(tmp_path / "other"))) == ["other/o.png"]


def test_commented_include_and_other_extensions(tmp_path):
    files = images("images/a.pdf", "images/b.pdf", "images/n.tex", "images/n.txt")
    body = "\\includegraphics{images/a}\n% \\includegraphics{images/b}"
    assert img_run(tmp_path, body, files) == ["images/b.pdf"]


def test_include_in_input_file(tmp_path):
    files = images("images/a.pdf", "images/b.pdf")
    files["ch/c.tex"] = "\\includegraphics{images/b}\n"
    body = "\\includegraphics{images/a}\n\\input{ch/c}"
    assert img_run(tmp_path, body, files) == []


# ---- list / CLI ----

def test_list(tmp_path):
    body = (
        "\\chapter{序}\n"
        "\\section{方法}\\label{sec:m}\n"
        "\\ref{tab:a} \\ref{sec:m}\n"
        "\\begin{figure}\n\\caption{" + "a" * 50 + "}\n\\end{figure}\n"
        "\\appendix\n"
        "\\subsection{補足}\n"
        "\\ref{tab:a}\n"
        "\\begin{table}\n\\caption[s]{Table A}\\label{tab:a}\n\\end{table}\n"
    )
    write(tmp_path, {"main.tex": doc(body)})
    r = execute(tmp_path, ("--list",))
    assert r.returncode == 0, r.stderr
    rows = [line.split("\t") for line in r.stdout.splitlines()]
    assert rows[0] == ["種別", "ラベル", "場所", "区分", "本文参照", "付録参照", "見出し・キャプション"]
    assert rows[1:] == [
        ["chapter", "-", "main.tex:2", "body", "0", "0", "序"],
        ["section", "sec:m", "main.tex:3", "body", "0", "0", "方法"],
        ["figure", "-", "main.tex:5", "body", "0", "0", "a" * 40],
        ["subsection", "-", "main.tex:9", "appendix", "0", "0", "補足"],
        ["table", "tab:a", "main.tex:11", "appendix", "1", "1", "Table A"],
    ]


def test_clean_document(tmp_path):
    body = "\\section{A}\\label{sec:a}\n\\ref{fig:x} \\ref{fig:x}\n" + fig()
    r, found = run(tmp_path, {"main.tex": doc(body)})
    assert found == []
    assert r.stdout.strip() == "# summary: ERROR 0, WARN 0, INFO 0"


def test_output_format_in_input(tmp_path):
    r, found = run(tmp_path, {"main.tex": doc("\\appendix\n\\input{ap}"), "ap.tex": fig()})
    assert r.stdout.splitlines()[0] == (
        "ap.tex:1: [WARN] appendix-unreferenced: "
        "付録の figure（fig:x）は本文から参照されていない | \\begin{figure}")


def test_unreadable_root(tmp_path):
    assert execute(tmp_path, root="none.tex").returncode != 0
