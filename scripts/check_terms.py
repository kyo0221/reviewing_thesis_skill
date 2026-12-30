#!/usr/bin/env python3
"""日本語LaTeX論文の呼び名の定義と用語・表記のゆらぎを拾う。
使い方: check_terms.py ROOT.tex [--terms terms.md] [--max-defs N] [--count 語 [語 ...]]
指摘は判断の材料なので、指摘があっても終了コードは 0。
"""
import argparse
import bisect
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_tex  # noqa: E402

DECO_RE = re.compile(r"\\(?:textbf|textit|textgt|textmc|textsf|texttt|textrm|emph|underline)\*?\s*(\{)")
# この動詞は「以下」が無くても定義とみなす
NAMING = "呼ぶ|よぶ|称する|名付ける|名づける"
# この動詞は「以下」「以後」「以降」があるときだけ定義とみなす
NOTATION = "表記する|記す|書く|略す|略記する|する"
DEF_RE = re.compile(r"と(?:(%s)|(%s))" % (NAMING, NOTATION))
PAREN_RE = re.compile(r"[（(]\s*以下[、，,]?\s*([^（）()\n]+?)\s*[）)]")
# 数値や記号の直後の「以下」は大小関係なので除く
IKA_RE = re.compile(r"(?<![0-9０-９A-Za-z%％$\]}])(?:以下|以後|以降)")
QUOTES = {"」": "「", "』": "『"}
# 呼び名の前に付く導入の語（「本論文では」「以下では」「この値は」）は呼び名に含めない
LEAD_IN_RE = re.compile(
    r"\s*(?:(?:本論文|本研究|本稿|ここ|以下|以後|以降|これ|それ|(?:この|その)[^はをでに、，]{1,8})"
    r"(?:では|で|は)|では)[、，,]?\s*")
KATAKANA_RE = re.compile(r"[ァ-ヴー]{3,}")
KANJI = r"[一-龠々]"


def alone(word):
    """前後が漢字でない（熟語の一部でない）word。"""
    return "(?<!%s)%s(?!%s)" % (KANJI, word, KANJI)


# (A, Aの正規表現, B, Bの正規表現)。同数なら B の側に出す。
KANA_PAIRS = [
    ("および", "および", "及び", "及び"),
    ("または", "または", "又は", "又は"),
    ("すべて", "すべて", "全て", "(?<!%s)全て" % KANJI),
    ("さらに", "さらに", "更に", "(?<!%s)更に" % KANJI),
    ("さまざま", "さまざま", "様々", "様々"),
    ("ただし", "ただし(?![いくさ])", "但し", "但し"),
    ("できる", "できる", "出来る", "出来る"),
    ("ため", "ため", "為", alone("為")),
    ("こと", "こと(?!な)", "事", "(?<!%s)事(?=[ぁ-ん])" % KANJI),
    ("とき", "(?<!とき)とき(?!どき)", "時", "(?<=[ぁ-ん])時(?=[，、にはの])"),
    ("行う", "行う", "行なう", "行なう"),
    ("1つ", "(?<![0-9０-９])1つ", "一つ", "(?<!%s)一つ(?!つ)" % KANJI),
    ("2つ", "(?<![0-9０-９])2つ", "二つ", "(?<!%s)二つ" % KANJI),
]


def masked(t):
    """数式・参照類の引数・定義コマンド・装飾コマンドを空白化する（位置は変えない）。"""
    m = re.search(r"\\begin\{document\}", t)
    t = check_tex.preamble_newcommand_mask(t, m.start() if m else 0)
    t = check_tex.arg_masked(check_tex.math_masked(t))
    chars = list(t)
    for d in DECO_RE.finditer(t):
        end = check_tex.match_brace(t, d.start(1))
        if end >= 0:
            chars[d.start():d.end()] = " " * (d.end() - d.start())
            chars[end] = " "
    return "".join(chars)


def segment_start(t, end):
    """t[:end] を後ろへたどり、句読点・行頭・閉じていない開き括弧の直後を返す。"""
    depth = 0
    i = end
    while i > 0:
        c = t[i - 1]
        if c == "\n":
            break
        if c in "）)":
            depth += 1
        elif c in "（(":
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and c in "。．、，,":
            break
        i -= 1
    return i


def trim(t, a, b):
    """t[a:b] から前後の空白と先頭のコマンドを落とした区間を返す。"""
    lead = re.compile(r"(?:\s|~|\\[A-Za-z]+\*?(?:\[[^\]]*\])?(?:\{\s*\})?|\\\\|&)*")
    a = lead.match(t, a, b).end()
    while b > a and (t[b - 1].isspace() or t[b - 1] == "~"):
        b -= 1
    return a, b


def term_before(t, pos, naming, plain):
    """pos の「と」の直前にある呼び名の区間 (開始, 終了)。定義でなければ None。"""
    end = pos
    while end > 0 and t[end - 1].isspace():
        end -= 1
    quoted = end > 0 and t[end - 1] in QUOTES
    if quoted:
        opening = t.rfind(QUOTES[t[end - 1]], 0, end - 1)
        if opening < 0:
            return None
        span = (opening + 1, end - 1)
        head_end = opening
    else:
        head_end = end
    start = segment_start(t, head_end)
    ikas = list(IKA_RE.finditer(t, start, head_end))
    if ikas:
        after = ikas[-1].end()
        introduced = True
    else:
        after = start
        before = t[:start].rstrip(" \t\n、，,")
        introduced = any(before.endswith(w) and IKA_RE.match(before, len(before) - len(w))
                         for w in ("以下", "以後", "以降"))
    if not (naming or introduced):
        return None
    if ikas and not quoted:
        # 「以下の条件を満たすとする」などは定義ではない
        if t.startswith("の", after) or (plain and t.startswith(("に", "で", "は"), after)):
            return None
    if quoted:
        return span
    wo = t.rfind("を", after, end)
    begin = wo + 1 if wo >= 0 else after
    lead = LEAD_IN_RE.match(t, begin, end)
    if lead and lead.end() < end:
        begin = lead.end()
    return begin, end


def definitions(t):
    """[(呼び名の位置, 呼び名, 定義の終わり)] を文書順に返す。"""
    found = {}

    def add(a, b, end):
        a, b = trim(t, a, b)
        if b - a >= 2 and t[a] in "「『" and QUOTES.get(t[b - 1]) == t[a]:
            a, b = trim(t, a + 1, b - 1)
        term = t[a:b]
        if not re.search(r"\w", term) or term.startswith("の") or term in ("同様", "同じ", "同"):
            return
        found[a] = (term, max(end, found.get(a, ("", 0))[1]))

    for m in DEF_RE.finditer(t):
        span = term_before(t, m.start(), bool(m.group(1)), m.group(2) == "する")
        if span:
            add(span[0], span[1], m.end())
    for m in PAREN_RE.finditer(t):
        inner = re.sub(r"\s*と(?:%s|%s)$" % (NAMING, NOTATION), "", m.group(1))
        add(m.start(1), m.start(1) + len(inner), m.end())
    return [(a, term, end) for a, (term, end) in sorted(found.items())]


def check_defs(t, max_defs, add):
    defs = definitions(t)
    for pos, term, end in defs:
        n = t.count(term, end)
        msg = "呼び名の定義「%s」（以後の使用 %d 回）" % (term, n)
        if n <= 2:
            add(pos, "WARN", "term-def", msg + "。定義せず文で述べられないか")
        else:
            add(pos, "INFO", "term-def", msg)
    if len(defs) > max_defs:
        add(defs[0][0], "WARN", "term-def-count",
            "呼び名の定義が %d 個ある（目安は %d 個まで）。減らせないか" % (len(defs), max_defs))


def check_long(t, add):
    words = {}
    for m in KATAKANA_RE.finditer(t):
        words.setdefault(m.group(0), []).append(m.start())
    for short, short_pos in words.items():
        long = short + "ー"
        if long not in words:
            continue
        long_pos = words[long]
        msg = "「%s」と「%s」が混在（%s %d 回，%s %d 回）" % (
            long, short, long, len(long_pos), short, len(short_pos))
        for p in long_pos if len(long_pos) <= len(short_pos) else short_pos:
            add(p, "WARN", "variant-long", msg)


def check_kana(t, add):
    for a, a_rx, b, b_rx in KANA_PAIRS:
        a_pos = [m.start() for m in re.finditer(a_rx, t)]
        b_pos = [m.start() for m in re.finditer(b_rx, t)]
        if not a_pos or not b_pos:
            continue
        msg = "「%s」と「%s」が混在（%s %d 回，%s %d 回）" % (a, b, a, len(a_pos), b, len(b_pos))
        for p in b_pos if len(b_pos) <= len(a_pos) else a_pos:
            add(p, "INFO", "variant-kana", msg)


def load_terms(path):
    """「## 用語」の表から [(使う, 使わない)] を返す。"""
    try:
        with open(path, encoding="utf-8") as f:
            rows = f.read().split("\n")
    except OSError as e:
        print("warning: %s: %s" % (path, e.strerror), file=sys.stderr)
        return []

    def words(cell):
        cell = re.sub(r"（[^（）]*）|\([^()]*\)", "", cell)
        parts = (w.strip(" 　`*「」") for w in re.split(r"[、，,／/]", cell))
        return [w for w in parts if w not in ("", "—", "-")]

    out, inside = [], False
    for row in rows:
        if row.startswith("## "):
            inside = row[3:].strip() == "用語"
            continue
        if not inside or not row.startswith("|"):
            continue
        cols = [c.strip() for c in row.strip().strip("|").split("|")]
        if len(cols) < 2 or cols[0] == "使う" or re.fullmatch(r"[-: ]+", cols[0] + cols[1]):
            continue
        use = words(cols[0])
        out.extend((use, banned) for banned in words(cols[1]) if use)
    return out


def check_banned(t, terms, add):
    for use, banned in terms:
        # 「使う」語の一部（センサー中のセンサ）は数えない
        allowed = [(m.start(), m.end()) for u in use if banned in u and u != banned
                   for m in re.finditer(re.escape(u), t)]
        msg = "「%s」は使わない（「%s」を使う）" % (banned, "」「".join(use))
        for m in re.finditer(re.escape(banned), t):
            if not any(a <= m.start() and m.end() <= b for a, b in allowed):
                add(m.start(), "WARN", "term-banned", msg)


def print_counts(lines, rows, words):
    for w in words:
        per = {}
        for (rel, _, _), row in zip(lines, rows):
            n = row.count(w)
            if n:
                per[rel] = per.get(rel, 0) + n
        detail = ", ".join("%s %d" % kv for kv in per.items())
        print("%s: %d%s" % (w, sum(per.values()), " (%s)" % detail if detail else ""))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--terms")
    ap.add_argument("--max-defs", type=int, default=5)
    ap.add_argument("--count", nargs="+")
    ap.add_argument("--since", metavar="REV")
    a = ap.parse_args(argv)
    lines = check_tex.load(a.root)
    t = masked("\n".join(l[2] for l in lines))
    if a.count:
        print_counts(lines, t.split("\n"), a.count)
        return 0

    starts = [0]
    for l in lines[:-1]:
        starts.append(starts[-1] + len(l[2]) + 1)
    findings = []

    def add(pos, sev, cid, msg):
        i = bisect.bisect_right(starts, pos) - 1
        col = pos - starts[i]
        ex = lines[i][2][max(0, col - 20):].strip()[:60]
        findings.append((i, col, sev, cid, msg, ex))

    check_defs(t, a.max_defs, add)
    check_long(t, add)
    check_kana(t, add)
    if a.terms:
        check_banned(t, load_terms(a.terms), add)

    if a.since is not None:
        import changed_lines
        try:
            changed = changed_lines.changed_lines(os.path.dirname(os.path.abspath(a.root)), a.since)
        except ValueError as e:
            print("error: --since: %s" % e, file=sys.stderr)
            return 2
        findings = [f for f in findings
                    if lines[f[0]][1] in changed.get(lines[f[0]][0].replace(os.sep, "/"), ())]
    findings.sort(key=lambda f: (f[0], f[1]))
    cnt = dict.fromkeys(check_tex.SEV_ORDER, 0)
    for i, col, sev, cid, msg, ex in findings:
        cnt[sev] += 1
        print("%s:%d: [%s] %s: %s | %s" % (lines[i][0], lines[i][1], sev, cid, msg, ex))
    print("# summary: ERROR %d, WARN %d, INFO %d" % (cnt["ERROR"], cnt["WARN"], cnt["INFO"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
