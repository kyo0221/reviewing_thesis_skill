#!/usr/bin/env python3
"""日本語LaTeX論文の概要・結論にあって本文に無い語と数値を拾う。
使い方: check_abstract.py ROOT.tex [--abstract PATH ...] [--conclusion PATH ...]
指摘は判断の材料なので、指摘があっても終了コードは 0。
"""
import argparse
import bisect
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_tex  # noqa: E402

# 英数字どうしをつなぐハイフンは語の一部にする（AB-Formula のような名前）
WORD_RE = re.compile(r"[一-龠々ァ-ヴーA-Za-z0-9](?:[一-龠々ァ-ヴーA-Za-z0-9]|(?<=[A-Za-z0-9])-(?=[A-Za-z0-9])){2,}")
# キーワードの行は文ではないので、語の検査から除く
# 和文と英数字がつながった語を、文字の種類の境目で分ける
PART_RE = re.compile(r"[一-龠々ァ-ヴー]+|[A-Za-z0-9-]+")
KEYWORD_RE = re.compile(r"(?:キーワード|[Kk]ey\s?[Ww]ords?)\s*[:：][^\n]*")
NUMBER_RE = re.compile(r"(?<![0-9])[0-9]+(?:\.[0-9]+)?")
FULLWIDTH = {c: c - 0xFEE0 for r in ("０９", "ＡＺ", "ａｚ")
             for c in range(ord(r[0]), ord(r[1]) + 1)}
HEADING_RE = re.compile(r"\\(chapter|section)(\*?)\s*(?:\[[^\]]*\])?\s*\{")
# 区間を打ち切る見出し以外の区切り
STOP_RE = re.compile(r"\\appendix(?![A-Za-z])|\\begin\{thebibliography\}"
                     r"|\\bibliography(?![A-Za-z])|\\end\{document\}")
ABSTRACT_ENV_RE = re.compile(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", re.S)
ABSTRACT_TITLES = ("概要", "要旨", "あらまし")
CONCLUSION_TITLES = ("結論", "おわりに", "結言", "まとめ")
# 小数と，数値に細い空白で続く単位は語の一部にしない
VALUE_RE = re.compile(r"[0-9０-９]+[.．][0-9０-９]+|(?<=[0-9０-９])(?:\\[,;:]|~)[ \t]*[A-Za-z]+")
JA_RE = re.compile(r"[ぁ-んァ-ヴ一-龠々]")
TABULAR_ENVS = "|".join(re.escape(e) for e in check_tex.TABULARS)
# 引数が地の文でないコマンド。1番目のグループまでをまとめて空白化する
NON_TEXT_RE = re.compile(
    r"(\\begin\{(?:%s)\}(?:\[[^\]]*\])?(?:\{(?:[^{}]|\{[^{}]*\})*\})+"
    r"|\\(?:begin|end)\{[^}]*\}(?:\[[^\]]*\])?"
    r"|\\(?:url|href|bibliography|bibliographystyle|bibitem|vspace|hspace|documentclass|usepackage|thispagestyle|pagestyle|pagenumbering)"
    r"\*?(?:\[[^\]]*\])?\{[^}]*\}"
    r"|\\(?:setlength|addtolength)\{[^}]*\}\{[^}]*\}"
    r"|\\[A-Za-z@]+\*?)" % TABULAR_ENVS)


def headings(t):
    """[(開始, 見出しの終わり, 階層, 星, 題)] を文書順に返す。"""
    out = []
    for m in HEADING_RE.finditer(t):
        end = check_tex.match_brace(t, m.end() - 1)
        if end < 0:
            continue
        title = re.sub(r"\\[A-Za-z]+\*?|\\.|[\s　~{}]", "", t[m.end():end])
        out.append((m.start(), end + 1, m.group(1), m.group(2), title))
    return out


def section_end(t, hs, start, level):
    """start 以降で、level の見出しの区間が終わる位置。"""
    same = ("chapter",) if level == "chapter" else ("chapter", "section")
    ends = [h[0] for h in hs if h[0] >= start and h[2] in same]
    m = STOP_RE.search(t, start)
    if m:
        ends.append(m.start())
    return min(ends, default=len(t))


def abstracts(t, hs):
    """(和文概要, 英文概要) を [(区間の開始, 中身の開始, 終了)] で返す。"""
    japanese, english = [], []
    for start, body, level, star, title in hs:
        if not star:
            continue
        span = (start, body, section_end(t, hs, body, level))
        if any(w in title for w in ABSTRACT_TITLES):
            japanese.append(span)
        elif "abstract" in title.lower():
            english.append(span)
    for m in ABSTRACT_ENV_RE.finditer(t):
        span = (m.start(), m.start(1), m.end())
        if any(a <= m.start() < b for a, _, b in english) or not JA_RE.search(m.group(1)):
            english.append(span)
        else:
            japanese.append(span)
    return japanese, english


def conclusions(t, hs):
    level = "chapter" if any(h[2] == "chapter" and not h[3] for h in hs) else "section"
    found = [h for h in hs if h[2] == level and not h[3]
             and any(w in h[4] for w in CONCLUSION_TITLES)]
    if not found:
        return []
    start, body = found[-1][:2]
    return [(start, body, section_end(t, hs, body, level))]


def file_spans(lines, starts, paths):
    """相対パスの末尾が paths に一致するファイルの行を区間にする。"""
    pats = [os.path.normpath(p) for p in paths]
    out = []
    for (rel, _, text), s in zip(lines, starts):
        if any(rel == p or rel.endswith(os.sep + p) for p in pats):
            out.append((s, s, s + len(text) + 1))
    return out


def keep(t, spans):
    """spans の外を空白化する（位置は変えない）。"""
    out = list(check_tex.blank(t))
    for a, b in spans:
        out[a:b] = t[a:b]
    return "".join(out)


def drop(t, spans):
    out = list(t)
    for a, _, b in spans:
        out[a:b] = check_tex.blank(t[a:b])
    return "".join(out)


def text_only(t):
    """地の文以外のコマンドと引数を空白化し、全角英数字を半角にそろえる。"""
    t = check_tex.mask(t, NON_TEXT_RE.pattern, flags=0, group=1)
    t = check_tex.mask(t, KEYWORD_RE.pattern, flags=0)
    t = re.sub(r"(?<=[０-９])．(?=[０-９])", ".", t)
    return t.translate(FULLWIDTH)


def check(name, cid, region, word_region, body, body_math, add):
    """region の語と数値のうち body に無いものを報告し、数値の出現位置を返す。"""
    seen = set()
    for m in WORD_RE.finditer(word_region):
        word = m.group(0)
        if word.isdigit() or (len(word) < 3) or word in seen:
            continue
        seen.add(word)
        if word not in body and not all(part in body for part in PART_RE.findall(word)):
            add(m.start(), "WARN", cid + "-only", "%sの語「%s」が本文に無い" % (name, word))
    numbers = [m for m in NUMBER_RE.finditer(region) if len(m.group(0)) >= 2]
    for m in numbers:
        num = m.group(0)
        if num in seen:
            continue
        seen.add(num)
        rx = r"(?<![0-9])(?<![0-9]\.)%s(?!\.?[0-9])" % re.escape(num)
        if not re.search(rx, body) and not re.search(rx, body_math):
            add(m.start(), "WARN", cid + "-number", "%sの数値「%s」が本文に無い" % (name, num))
    return [m.start() for m in numbers]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--abstract", nargs="+", action="extend")
    ap.add_argument("--conclusion", nargs="+", action="extend")
    a = ap.parse_args(argv)
    lines = check_tex.load(a.root)
    t = "\n".join(l[2] for l in lines)
    starts = [0]
    for l in lines[:-1]:
        starts.append(starts[-1] + len(l[2]) + 1)

    hs = headings(t)
    ja, en = abstracts(t, hs)
    if a.abstract:
        ja = file_spans(lines, starts, a.abstract)
    con = file_spans(lines, starts, a.conclusion) if a.conclusion else conclusions(t, hs)

    with_math = check_tex.arg_masked(t)
    no_math = check_tex.arg_masked(check_tex.math_masked(t))
    plain, plain_math = text_only(no_math), text_only(with_math)

    # 単位の前の \, が消える前に取り除く
    words_only = text_only(check_tex.mask(no_math, VALUE_RE.pattern, flags=0))
    findings = []

    def add(pos, sev, cid, msg):
        i = bisect.bisect_right(starts, pos) - 1
        col = pos - starts[i]
        ex = lines[i][2][max(0, col - 20):].strip()[:60]
        findings.append((i, col, sev, cid, msg, ex))

    for name, cid, spans, excluded in (("概要", "abstract", ja, ja + en),
                                       ("結論", "conclusion", con, ja + en + con)):
        if not spans:
            print("warning: %sが見つからないので%sの検査を飛ばす" % (name, name), file=sys.stderr)
            continue
        inner = [(b, c) for _, b, c in spans]
        numbers = check(name, cid, keep(plain, inner), keep(words_only, inner),
                        drop(plain, excluded), drop(plain_math, excluded), add)
        if cid == "abstract" and len(numbers) >= 2:
            add(numbers[0], "INFO", "abstract-number-count",
                "概要に数値が %d 個ある（慣習は0〜1個）" % len(numbers))

    findings.sort(key=lambda f: (f[0], f[1]))
    cnt = dict.fromkeys(check_tex.SEV_ORDER, 0)
    for i, col, sev, cid, msg, ex in findings:
        cnt[sev] += 1
        print("%s:%d: [%s] %s: %s | %s" % (lines[i][0], lines[i][1], sev, cid, msg, ex))
    print("# summary: ERROR %d, WARN %d, INFO %d" % (cnt["ERROR"], cnt["WARN"], cnt["INFO"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
