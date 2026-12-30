"""指定したリビジョンから作業ツリーまでに変更・追加された行を調べる。"""
import os
import re
import subprocess

HUNK_RE = re.compile(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@")


def _git(base_dir, *args):
    cmd = ["git", "-C", base_dir, "-c", "core.quotepath=false"] + list(args)
    try:
        r = subprocess.run(cmd, capture_output=True)
    except OSError as e:
        raise ValueError("git を実行できない: %s" % e.strerror)
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace").strip().split("\n")[0]
        raise ValueError(err or "git が終了コード %d で失敗した" % r.returncode)
    return r.stdout.decode("utf-8", "surrogateescape")


def _count_lines(path):
    with open(path, "rb") as f:
        data = f.read()
    return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)


def changed_lines(base_dir, rev):
    """base_dir を含む git リポジトリで、rev から作業ツリーまでに変更・追加された行を返す。
    戻り値: {base_dir からの相対パス(posix): set(行番号)}。行番号は現在のファイルでの番号。
    """
    base_dir = os.fspath(base_dir)
    # リポジトリ外の git diff は --no-index 扱いになるので先に確かめる
    _git(base_dir, "rev-parse", "--git-dir")
    # 利用者の diff 設定で出力の形が変わらないように固定する
    diff = _git(base_dir, "diff", "-U0", "--inter-hunk-context=0", "--no-color",
                "--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/",
                "--relative", "--end-of-options", rev, "--", ".")
    out = {}
    path, in_header = None, False
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            path, in_header = None, True
        elif in_header and line.startswith("+++ "):
            # 空白を含むパスの後ろには git がタブを付ける
            name = line[4:].rstrip("\t")
            path = name[2:] if name.startswith("b/") else None
        elif line.startswith("@@ "):
            in_header = False
            m = HUNK_RE.match(line)
            if path is None or not m:
                continue
            start = int(m.group(1))
            count = 1 if m.group(2) is None else int(m.group(2))
            if count:
                out.setdefault(path, set()).update(range(start, start + count))

    untracked = _git(base_dir, "ls-files", "-z", "--others", "--exclude-standard", "--", ".")
    for name in untracked.split("\0"):
        full = os.path.join(base_dir, name)
        if name and os.path.isfile(full):
            n = _count_lines(full)
            if n:
                out[name] = set(range(1, n + 1))
    return out
