import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git が無い")


def git(repo, *args):
    r = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
         "-c", "commit.gpgsign=false", *args],
        capture_output=True, text=True, check=True,
    )
    return r.stdout.strip()


def write(base, files):
    for name, text in files.items():
        p = base / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


def commit(repo, files):
    write(repo, files)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "c")
    return git(repo, "rev-parse", "HEAD")


def init(repo, files):
    repo.mkdir(parents=True, exist_ok=True)
    git(repo, "init", "-q")
    return commit(repo, files)


def changed(base, rev):
    from changed_lines import changed_lines
    return changed_lines(str(base), rev)


def nonrepo(tmp_path, monkeypatch):
    # 一時ディレクトリの親がリポジトリでも探索しないようにする
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    d = tmp_path / "plain"
    d.mkdir()
    return d


def run(script, root, args=()):
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / script), str(root), *args],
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


def doc(body):
    return "\\begin{document}\n" + body + "\n\\end{document}\n"


ABC = "a\nb\nc\n"


# ---- changed_lines ----

def test_rewritten_line(tmp_path):
    rev = init(tmp_path, {"a.tex": ABC})
    commit(tmp_path, {"a.tex": "a\nB\nc\n"})
    assert changed(tmp_path, rev) == {"a.tex": {2}}


def test_appended_lines(tmp_path):
    rev = init(tmp_path, {"a.tex": ABC})
    commit(tmp_path, {"a.tex": ABC + "d\ne\n"})
    assert changed(tmp_path, rev) == {"a.tex": {4, 5}}


def test_deletion_only_adds_no_line(tmp_path):
    rev = init(tmp_path, {"a.tex": ABC})
    commit(tmp_path, {"a.tex": "a\nc\n"})
    assert changed(tmp_path, rev).get("a.tex", set()) == set()


def test_inserted_line_excludes_shifted_lines(tmp_path):
    rev = init(tmp_path, {"a.tex": ABC})
    commit(tmp_path, {"a.tex": "a\nx\nb\nc\n"})
    assert changed(tmp_path, rev) == {"a.tex": {2}}


def test_two_files(tmp_path):
    rev = init(tmp_path, {"a.tex": ABC, "b.tex": ABC})
    commit(tmp_path, {"a.tex": "A\nb\nc\n", "b.tex": "a\nb\nC\n"})
    assert changed(tmp_path, rev) == {"a.tex": {1}, "b.tex": {3}}


def test_uncommitted_change(tmp_path):
    init(tmp_path, {"a.tex": ABC})
    write(tmp_path, {"a.tex": "a\nb\nC\n"})
    assert changed(tmp_path, "HEAD") == {"a.tex": {3}}


def test_untracked_file_all_lines(tmp_path):
    init(tmp_path, {"a.tex": ABC})
    write(tmp_path, {"new.tex": "x\ny\nz\n", "sub/noeol.tex": "x\ny"})
    assert changed(tmp_path, "HEAD") == {"new.tex": {1, 2, 3}, "sub/noeol.tex": {1, 2}}


def test_subdirectory_base_dir(tmp_path):
    init(tmp_path, {"paper/a.tex": ABC, "paper/ch/b.tex": ABC, "out.tex": ABC})
    write(tmp_path, {"paper/a.tex": "A\nb\nc\n", "paper/ch/b.tex": "a\nB\nc\n",
                     "out.tex": "A\nb\nc\n", "paper/n.tex": "x\n", "n2.tex": "x\n"})
    assert changed(tmp_path / "paper", "HEAD") == {
        "a.tex": {1}, "ch/b.tex": {2}, "n.tex": {1}}


def test_not_a_repository(tmp_path, monkeypatch):
    d = nonrepo(tmp_path, monkeypatch)
    with pytest.raises(ValueError) as e:
        changed(d, "HEAD")
    assert str(e.value) and "\n" not in str(e.value)


def test_unknown_rev(tmp_path):
    init(tmp_path, {"a.tex": ABC})
    with pytest.raises(ValueError) as e:
        changed(tmp_path, "no-such-rev")
    assert str(e.value) and "\n" not in str(e.value)


def test_option_like_rev_is_not_an_option(tmp_path):
    init(tmp_path, {"a.tex": ABC})
    with pytest.raises(ValueError):
        changed(tmp_path, "--output=leak.txt")
    assert not (tmp_path / "leak.txt").exists()


def test_japanese_and_spaced_file_names(tmp_path):
    rev = init(tmp_path, {"章/序 論.tex": ABC})
    commit(tmp_path, {"章/序 論.tex": "a\nB\nc\n"})
    write(tmp_path, {"新しい章.tex": "x\n"})
    assert changed(tmp_path, rev) == {"章/序 論.tex": {2}, "新しい章.tex": {1}}


def test_diff_config_does_not_change_result(tmp_path):
    rev = init(tmp_path, {"a.tex": "a\nb\nc\nd\ne\n"})
    git(tmp_path, "config", "diff.noprefix", "true")
    git(tmp_path, "config", "diff.interHunkContext", "5")
    write(tmp_path, {"a.tex": "A\nb\nc\nD\ne\n"})
    assert changed(tmp_path, rev) == {"a.tex": {1, 4}}


def test_added_line_looking_like_header(tmp_path):
    rev = init(tmp_path, {"a.tex": ABC})
    write(tmp_path, {"a.tex": "a\n++ b/other.tex\nc\nd\n"})
    assert changed(tmp_path, rev) == {"a.tex": {2, 4}}


# ---- check_tex.py --since ----

def test_check_tex_since(tmp_path):
    first = init(tmp_path, {"main.tex": doc("センサー\nあ")})
    commit(tmp_path, {"main.tex": doc("センサー\nあ\nセンサー")})
    root = tmp_path / "main.tex"
    r, found = run("check_tex.py", root)
    assert [f[1] for f in found] == [2, 4]
    for rev in ("HEAD~1", first):
        r, found = run("check_tex.py", root, ["--since", rev])
        assert found == [("main.tex", 4, "WARN", "word")], r.stderr
        assert r.stdout.strip().endswith("# summary: ERROR 0, WARN 1, INFO 0")


def test_check_tex_since_input_file(tmp_path):
    rev = init(tmp_path, {"paper/main.tex": doc("センサー\n\\input{ch/a}"),
                          "paper/ch/a.tex": "センサー\nあ\n"})
    write(tmp_path, {"paper/ch/a.tex": "センサー\nセンサー\n"})
    r, found = run("check_tex.py", tmp_path / "paper" / "main.tex", ["--since", rev])
    assert [(f[0], f[1]) for f in found] == [("ch/a.tex", 2)], r.stderr


def test_check_tex_since_checks_whole_text(tmp_path):
    rev = init(tmp_path, {"main.tex": doc("\\label{sec:a}\nあ")})
    write(tmp_path, {"main.tex": doc("\\label{sec:a}\n\\ref{sec:a} \\label{sec:b}")})
    r, found = run("check_tex.py", tmp_path / "main.tex", ["--since", rev])
    assert found == [("main.tex", 3, "INFO", "label-unused")], r.stderr


def test_check_tex_since_exit_code_follows_filtered(tmp_path):
    rev = init(tmp_path, {"main.tex": doc("\\todo{x}")})
    r, found = run("check_tex.py", tmp_path / "main.tex", ["--since", rev])
    assert found == [] and r.returncode == 0, r.stderr
    assert r.stdout.strip() == "# summary: ERROR 0, WARN 0, INFO 0"


# ---- check_terms.py --since ----

def test_check_terms_since(tmp_path):
    rev = init(tmp_path, {"main.tex": doc("コンピュータと及び\nコンピューター\nあ")})
    write(tmp_path, {"main.tex": doc("コンピュータと及び\nコンピューター\nコンピュータ\nコンピューター")})
    root = tmp_path / "main.tex"
    r, found = run("check_terms.py", root)
    assert [f[1] for f in found] == [3, 5]
    r, found = run("check_terms.py", root, ["--since", rev])
    assert found == [("main.tex", 5, "WARN", "variant-long")], r.stderr
    assert r.returncode == 0
    assert r.stdout.strip().endswith("# summary: ERROR 0, WARN 1, INFO 0")


def test_check_terms_since_filters_def_count(tmp_path):
    rev = init(tmp_path, {"main.tex": doc("この量を追従余裕と呼ぶ．\nあ")})
    write(tmp_path, {"main.tex": doc("この量を追従余裕と呼ぶ．\nい")})
    root = tmp_path / "main.tex"
    r, found = run("check_terms.py", root, ["--max-defs", "0"])
    assert "term-def-count" in [f[3] for f in found]
    r, found = run("check_terms.py", root, ["--max-defs", "0", "--since", rev])
    assert r.returncode == 0, r.stderr
    assert found == []


def test_check_terms_count_ignores_since(tmp_path):
    init(tmp_path, {"main.tex": doc("あい")})
    r, _ = run_count(tmp_path / "main.tex", ["--count", "あい", "--since", "no-such-rev"])
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("あい: 1")


def run_count(root, args):
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / "check_terms.py"), str(root), *args],
        capture_output=True, text=True,
    )
    return r, []


# ---- errors ----

@pytest.mark.parametrize("script", ["check_tex.py", "check_terms.py"])
def test_since_unknown_rev(tmp_path, script):
    init(tmp_path, {"main.tex": doc("あ")})
    r, _ = run(script, tmp_path / "main.tex", ["--since", "no-such-rev"])
    assert r.returncode == 2
    assert "error: --since:" in r.stderr
    assert r.stdout == ""


@pytest.mark.parametrize("script", ["check_tex.py", "check_terms.py"])
def test_since_outside_repository(tmp_path, monkeypatch, script):
    d = nonrepo(tmp_path, monkeypatch)
    write(d, {"main.tex": doc("あ")})
    r, _ = run(script, d / "main.tex", ["--since", "HEAD"])
    assert r.returncode == 2
    assert "error: --since:" in r.stderr
