import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
SCRIPT = SCRIPTS / "check_figtext.py"
sys.path.insert(0, str(SCRIPTS))

needs_pdftotext = pytest.mark.skipif(shutil.which("pdftotext") is None,
                                     reason="pdftotext が無い")

ZERO = "# summary: ERROR 0, WARN 0, INFO 0"


def make_pdf(path, items):
    """items [(x, y, "ASCII text")] を置いた1ページの最小 PDF を書く。"""
    def esc(s):
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    stream = "".join("BT /F1 12 Tf %d %d Td (%s) Tj ET\n" % (x, y, esc(s))
                     for x, y, s in items).encode("ascii")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 400] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objs) + 1, xref)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(out))


def figure(path, *labels):
    """labels を縦に離して並べた図を作る。"""
    make_pdf(path, [(50, 350 - 40 * i, s) for i, s in enumerate(labels)])


def doc(body):
    return "\\begin{document}\n" + body + "\n\\end{document}\n"


def inc(name):
    return "\\includegraphics[width=\\linewidth]{%s}" % name


def run(tmp_path, files, args=(), env=None):
    for name, text in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(tmp_path / "main.tex"), *args],
        capture_output=True, text=True, env=env,
    )


def check(tmp_path, body, args=(), extra=None):
    """[(パス, 行, 重大度, ID, メッセージ)] と summary 行を返す。"""
    files = {"main.tex": doc(body)}
    files.update(extra or {})
    r = run(tmp_path, files, args)
    assert r.returncode == 0, r.stderr
    found = []
    lines = r.stdout.splitlines()
    for line in lines[:-1]:
        head, sep, _ = line.partition(" | ")
        assert sep, line
        path, ln, rest = head.split(":", 2)
        sev, cid, msg = rest.strip().split(" ", 2)
        found.append((path, int(ln), sev.strip("[]"), cid.rstrip(":"), msg))
    return found, lines[-1]


def listing(tmp_path, body, extra=None):
    files = {"main.tex": doc(body)}
    files.update(extra or {})
    r = run(tmp_path, files, ["--list"])
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


# ---- ラベルの分割と正規化（pdftotext 不要）----

def test_split_on_two_or_more_spaces():
    import check_figtext as cf
    text = "  Start point      Goal point  \n\n   Speed [m/s]\fLap time\n"
    assert cf.split_labels(text) == ["Start point", "Goal point", "Speed [m/s]", "Lap time"]


def test_split_drops_ticks_and_single_chars():
    import check_figtext as cf
    text = "0    −2    1.5    200    -0.5    +3    1 000\nx    A    速\nvr [m/s2]    ab"
    assert cf.split_labels(text) == ["vr [m/s2]", "ab"]


def test_normalize_spaces_and_case():
    import check_figtext as cf
    assert cf.normalize("Start (s = 0)") == cf.normalize("Start(s=0)")
    assert cf.normalize("Lap Time") == cf.normalize("lap time")


def test_normalize_fullwidth_and_minus():
    import check_figtext as cf
    assert cf.normalize("Ｌａｐ　１（ｓ＝−２）") == "lap1(s=-2)"


# ---- figtext-variant ----

@needs_pdftotext
def test_make_pdf_text_is_extractable(tmp_path):
    make_pdf(tmp_path / "a.pdf", [(50, 300, "Start (s = 0)"), (300, 300, "Goal")])
    r = subprocess.run(["pdftotext", "-layout", str(tmp_path / "a.pdf"), "-"],
                       capture_output=True, text=True)
    assert r.returncode == 0 and r.stderr == ""
    assert "Start (s = 0)" in r.stdout and "Goal" in r.stdout


@needs_pdftotext
def test_variant_minority(tmp_path):
    figure(tmp_path / "a.pdf", "Start (s = 0)")
    figure(tmp_path / "b.pdf", "Start(s=0)")
    figure(tmp_path / "c.pdf", "Start (s = 0)")
    found, summary = check(tmp_path, "\n".join([inc("a.pdf"), inc("b.pdf"), inc("c.pdf")]))
    assert found == [("main.tex", 3, "WARN", "figtext-variant",
                      "図の中の表記が混在: 「Start(s=0)」（1 図）と「Start (s = 0)」（2 図）")]
    assert summary == "# summary: ERROR 0, WARN 1, INFO 0"


@needs_pdftotext
def test_case_only_difference_is_info(tmp_path):
    figure(tmp_path / "a.pdf", "Target path")
    figure(tmp_path / "b.pdf", "target path")
    figure(tmp_path / "c.pdf", "Target path")
    found, summary = check(tmp_path, "\n".join([inc("a.pdf"), inc("b.pdf"), inc("c.pdf")]))
    assert found == [("main.tex", 3, "INFO", "figtext-case",
                      "図の中で大文字と小文字が混在: 「target path」（1 図）と「Target path」（2 図）")]
    assert summary == "# summary: ERROR 0, WARN 0, INFO 1"


@needs_pdftotext
def test_variant_none_when_same(tmp_path):
    figure(tmp_path / "a.pdf", "Lap time", "Speed")
    figure(tmp_path / "b.pdf", "Lap time")
    assert check(tmp_path, inc("a.pdf") + "\n" + inc("b.pdf")) == ([], ZERO)


@needs_pdftotext
def test_variant_same_file_counted_once(tmp_path):
    figure(tmp_path / "a.pdf", "lap time")
    figure(tmp_path / "b.pdf", "Lap time")
    figure(tmp_path / "c.pdf", "Lap time")
    body = "\n".join([inc("a.pdf"), inc("./a"), inc("a.pdf"), inc("b.pdf"), inc("c.pdf")])
    found, _ = check(tmp_path, body)
    assert [(f[1], f[4]) for f in found] == [
        (2, "図の中で大文字と小文字が混在: 「lap time」（1 図）と「Lap time」（2 図）")]


@needs_pdftotext
def test_variant_tie_takes_later_in_order_as_minority(tmp_path):
    figure(tmp_path / "a.pdf", "Laptime")
    figure(tmp_path / "b.pdf", "Lap time")
    found, _ = check(tmp_path, inc("a.pdf") + "\n" + inc("b.pdf"))
    assert [(f[1], f[4]) for f in found] == [
        (2, "図の中の表記が混在: 「Laptime」（1 図）と「Lap time」（1 図）")]


@needs_pdftotext
def test_variant_three_forms_and_same_figure(tmp_path):
    figure(tmp_path / "a.pdf", "Lap time", "lap time")
    figure(tmp_path / "b.pdf", "Lap time")
    figure(tmp_path / "c.pdf", "Laptime")
    found, _ = check(tmp_path, "\n".join([inc("a.pdf"), inc("b.pdf"), inc("c.pdf")]))
    assert sorted((f[1], f[4]) for f in found) == [
        (2, "図の中で大文字と小文字が混在: 「lap time」（1 図）と「Lap time」（2 図）"),
        (4, "図の中の表記が混在: 「Laptime」（1 図）と「Lap time」（2 図）"),
    ]


# ---- 図の収集 ----

@needs_pdftotext
def test_input_file_and_extensionless(tmp_path):
    figure(tmp_path / "fig/a.pdf", "Start (s = 0)")
    figure(tmp_path / "fig/b.pdf", "Start(s=0)")
    figure(tmp_path / "fig/c.pdf", "Start (s = 0)")
    body = inc("fig/a") + "\n\\input{chapters/one}\n" + inc("fig/c")
    found, _ = check(tmp_path, body,
                     extra={"chapters/one.tex": "text\n\n" + inc("fig/b") + "\n"})
    assert [(f[0], f[1], f[3]) for f in found] == [("chapters/one.tex", 3, "figtext-variant")]


@needs_pdftotext
def test_ignores_non_pdf_missing_and_comments(tmp_path):
    figure(tmp_path / "a.pdf", "Lap time")
    figure(tmp_path / "old.pdf", "lap time")
    (tmp_path / "b.png").write_bytes(b"\x89PNG\r\n")
    (tmp_path / "c.jpg").write_bytes(b"\xff\xd8")
    body = "\n".join([inc("a"), inc("b.png"), inc("c.jpg"), inc("b"), inc("none.pdf"),
                      inc("none"), "% " + inc("old.pdf")])
    assert check(tmp_path, body) == ([], ZERO)
    assert listing(tmp_path, body) == ["main.tex:2: a.pdf", "  Lap time"]


# ---- figtext-banned ----

TERMS = """# メモ
## 用語
| 使う | 使わない | 備考 |
|---|---|---|
| センサー | センサ | |
| lap time | laptime | |
"""


@needs_pdftotext
def test_banned(tmp_path):
    figure(tmp_path / "a.pdf", "best laptime", "mean laptime")
    body = "text\n" + inc("a.pdf")
    found, summary = check(tmp_path, body, args=["--terms", str(tmp_path / "terms.md")],
                           extra={"terms.md": TERMS})
    assert found == [("main.tex", 3, "WARN", "figtext-banned",
                      "図の中の「laptime」は使わない（「lap time」を使う）")]
    assert summary == "# summary: ERROR 0, WARN 1, INFO 0"
    assert check(tmp_path, body) == ([], ZERO)


@needs_pdftotext
def test_banned_not_inside_preferred_word(tmp_path):
    figure(tmp_path / "a.pdf", "speed limit")
    terms = "## 用語\n| 使う | 使わない |\n|---|---|\n| speed limit | speed |\n"
    assert check(tmp_path, inc("a.pdf"), args=["--terms", str(tmp_path / "terms.md")],
                 extra={"terms.md": terms}) == ([], ZERO)


# ---- --list ----

@needs_pdftotext
def test_list(tmp_path):
    make_pdf(tmp_path / "a.pdf", [(50, 300, "Speed"), (400, 300, "Speed"),
                                  (50, 200, "Time [s]"), (50, 100, "100")])
    make_pdf(tmp_path / "empty.pdf", [])
    out = listing(tmp_path, "\n".join([inc("a"), inc("empty.pdf"), inc("a.pdf")]))
    assert out == ["main.tex:2: a.pdf", "  Speed", "  Time [s]",
                   "main.tex:3: empty.pdf", "  (文字なし)"]


# ---- 環境・空の文書 ----

@pytest.mark.parametrize("args", [[], ["--list"]])
def test_without_pdftotext(tmp_path, args):
    empty = tmp_path / "bin"
    empty.mkdir()
    make_pdf(tmp_path / "a.pdf", [(50, 300, "Speed")])
    r = run(tmp_path, {"main.tex": doc(inc("a.pdf"))}, args,
            env=dict(os.environ, PATH=str(empty)))
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == [ZERO]
    assert "warning: pdftotext が見つからない（poppler-utils を入れる）" in r.stderr


def test_no_figures(tmp_path):
    r = run(tmp_path, {"main.tex": doc("text")})
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == [ZERO]
