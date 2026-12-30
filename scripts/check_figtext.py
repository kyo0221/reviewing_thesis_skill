#!/usr/bin/env python3
"""読み込んでいる図（PDF）の中の文字を取り出し、図どうしの表記のゆらぎを拾う。
使い方: check_figtext.py ROOT.tex [--terms terms.md] [--list]
文字の取り出しには pdftotext（poppler-utils）を使う。
指摘は判断の材料なので、指摘があっても終了コードは 0。
"""
import argparse
import bisect
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_terms  # noqa: E402
import check_tex  # noqa: E402

GRAPHICS_RE = re.compile(r"\\includegraphics\*?\s*(?:\[[^\]]*\]\s*)*\{([^}]*)\}")
# 数字・符号・小数点・空白だけのもの（目盛り）
TICK_RE = re.compile(r"[\d\s.+\-−±]+")
# 全角英数字・全角記号を半角に、U+2212 を - に
HALFWIDTH = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}
HALFWIDTH[0x2212] = ord("-")


def split_labels(text):
    """pdftotext の出力をラベルに分ける（出現順、重複あり）。"""
    out = []
    for line in text.splitlines():
        for part in re.split(r"\s{2,}", line):
            part = part.strip()
            if len(part) > 1 and not TICK_RE.fullmatch(part):
                out.append(part)
    return out


def fold(label):
    """空白と全角・半角の違いを除いた形（大文字小文字は残す）。"""
    return re.sub(r"\s+", "", label.translate(HALFWIDTH))


def normalize(label):
    return fold(label).lower()


def figures(lines, base):
    """[(行番号の添字, 列, PDF の絶対パス)] を文書順に返す。同じファイルは最初の1回だけ。"""
    t = "\n".join(l[2] for l in lines)
    starts = [0]
    for l in lines[:-1]:
        starts.append(starts[-1] + len(l[2]) + 1)
    out, seen = [], set()
    for m in GRAPHICS_RE.finditer(t):
        name = m.group(1).strip()
        path = os.path.normpath(os.path.join(base, name))
        if not os.path.isfile(path) and not os.path.splitext(name)[1].lower() == ".pdf":
            path += ".pdf"
        if not path.lower().endswith(".pdf") or not os.path.isfile(path):
            continue
        real = os.path.realpath(path)
        if real in seen:
            continue
        seen.add(real)
        i = bisect.bisect_right(starts, m.start()) - 1
        out.append((i, m.start() - starts[i], path))
    return out


def extract(path):
    """PDF のラベルを返す。取り出しに失敗したら None。"""
    r = subprocess.run(["pdftotext", "-layout", path, "-"],
                       capture_output=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print("warning: %s: pdftotext が失敗した（終了コード %d）" % (path, r.returncode),
              file=sys.stderr)
        return None
    return split_labels(r.stdout)


def check_variant(figs, add):
    """figs: [(位置, ラベルの一覧)]"""
    groups = {}
    for pos, labels in figs:
        for label in set(labels):
            groups.setdefault(normalize(label), {}).setdefault(label, []).append(pos)
    for forms in groups.values():
        if len(forms) < 2:
            continue
        # 図の数が多い順、同数なら辞書順。先頭が多数派
        ranked = sorted(forms, key=lambda s: (-len(forms[s]), s))
        major = ranked[0]
        for minor in ranked[1:]:
            # 大文字小文字だけの違いは、文頭かどうかで変わることがあるので INFO にとどめる
            if fold(minor) != fold(major):
                sev, cid, head = "INFO", "figtext-case", "図の中で大文字と小文字が混在"
            else:
                sev, cid, head = "WARN", "figtext-variant", "図の中の表記が混在"
            msg = "%s: 「%s」（%d 図）と「%s」（%d 図）" % (
                head, minor, len(forms[minor]), major, len(forms[major]))
            for pos in forms[minor]:
                add(pos, sev, cid, msg)


def check_banned(figs, terms, add):
    for pos, labels in figs:
        msgs = {}  # 同じ図の同じ語は1回だけ出す
        for label in labels:
            check_terms.check_banned(label, terms,
                                     lambda _p, _sev, _cid, msg: msgs.setdefault(msg))
        for msg in msgs:
            add(pos, "WARN", "figtext-banned", "図の中の" + msg)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--terms")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    cnt = dict.fromkeys(check_tex.SEV_ORDER, 0)
    summary = "# summary: ERROR %(ERROR)d, WARN %(WARN)d, INFO %(INFO)d"
    if shutil.which("pdftotext") is None:
        print("warning: pdftotext が見つからない（poppler-utils を入れる）", file=sys.stderr)
        print(summary % cnt)
        return 0

    lines = check_tex.load(a.root)
    base = os.path.dirname(os.path.abspath(a.root))
    figs = []
    for i, col, path in figures(lines, base):
        labels = extract(path)
        if labels is None:
            continue
        if a.list:
            print("%s:%d: %s" % (lines[i][0], lines[i][1], os.path.relpath(path, base)))
            for label in dict.fromkeys(labels) or ["(文字なし)"]:
                print("  " + label)
        figs.append(((i, col), labels))
    if a.list:
        return 0

    findings = []

    def add(pos, sev, cid, msg):
        i, col = pos
        ex = lines[i][2][max(0, col - 20):].strip()[:60]
        findings.append((i, col, sev, cid, msg, ex))

    check_variant(figs, add)
    if a.terms:
        check_banned(figs, check_terms.load_terms(a.terms), add)

    findings.sort()
    for i, col, sev, cid, msg, ex in findings:
        cnt[sev] += 1
        print("%s:%d: [%s] %s: %s | %s" % (lines[i][0], lines[i][1], sev, cid, msg, ex))
    print(summary % cnt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
