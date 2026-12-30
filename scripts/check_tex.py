#!/usr/bin/env python3
"""日本語LaTeX論文の機械的体裁チェック。
使い方: check_tex.py ROOT.tex [--rules FILE.tsv ...] [--only ID[,ID...]] [--files PATH ...]
"""
import argparse
import bisect
import fnmatch
import os
import re
import sys

SEV_ORDER = ["ERROR", "WARN", "INFO"]
REF_CMDS = ("ref|eqref|figref|tabref|eqnref|eqnrefen|chapref|secref|pageref|"
            "autoref|cref|Cref|subref")
REF_RE = re.compile(r"\\(?:%s)\*?\{([^}]*)\}" % REF_CMDS)
LABEL_RE = re.compile(r"\\label\{([^}]*)\}")
JA_RE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
VERBATIM = ("verbatim", "lstlisting", "minted", "Verbatim")
MATH_ENVS = "equation|align|gather|multline|eqnarray|displaymath|math|flalign|alignat"
FLOATS = ("figure", "figure*", "table", "table*")
SUBFLOATS = ("subfigure", "subtable")
TABULARS = ("tabular", "tabular*", "tabularx", "tabulary", "longtable")
DATE_RE = re.compile(
    r"\d{1,2}月\d{1,2}日|20\d\d年\d{1,2}月|20\d\d[-/]\d{1,2}[-/]\d{1,2}"
    r"|(?<![A-Za-z0-9/])\d{1,2}/\d{1,2}(?![A-Za-z0-9/]|-[A-Za-z]|倍|分)")


def strip_comment(line):
    i = 0
    while i < len(line):
        if line[i] == "\\":
            i += 2
            continue
        if line[i] == "%":
            return line[:i]
        i += 1
    return line


def resolve(base, name):
    for cand in (name, name + ".tex"):
        p = os.path.normpath(os.path.join(base, cand))
        if os.path.isfile(p):
            return p
    return None


def load(root):
    """include/input を文書順に展開した行列 [(相対パス, 行番号, 本文)] を返す。"""
    base = os.path.dirname(os.path.abspath(root))
    out = []

    def walk(path, stack):
        rel = os.path.relpath(path, base)
        in_verb = None
        with open(path, encoding="utf-8", errors="replace") as f:
            raw = f.read().split("\n")
        for n, line in enumerate(raw, 1):
            text = strip_comment(line)
            if in_verb:
                if re.search(r"\\end\{%s\*?\}" % in_verb, text):
                    in_verb = None
                out.append((rel, n, ""))
                continue
            m = re.search(r"\\begin\{(%s)\*?\}" % "|".join(VERBATIM), text)
            if m:
                in_verb = m.group(1)
                out.append((rel, n, ""))
                continue
            out.append((rel, n, text))
            for im in re.finditer(r"\\(?:include|input)\{([^}#]*)\}", text):
                p = resolve(base, im.group(1).strip())
                if p is None:
                    print("warning: %s:%d: file not found: %s" % (rel, n, im.group(1)),
                          file=sys.stderr)
                elif p not in stack:
                    walk(p, stack + [p])

    walk(os.path.abspath(root), [os.path.abspath(root)])
    return out


def blank(s):
    return re.sub(r"[^\n]", " ", s)


def mask(text, pattern, flags=re.S, group=0):
    def sub(m):
        a, b = m.span(group)
        return m.group(0)[:a - m.start()] + blank(m.group(0)[a - m.start():b - m.start()]) + m.group(0)[b - m.start():]
    return re.sub(pattern, sub, text, flags=flags)


def math_masked(t):
    for pat in (r"\\begin\{(%s)\*?\}.*?\\end\{\1\*?\}" % MATH_ENVS,
                r"\$\$.*?\$\$", r"\\\[.*?\\\]", r"\\\(.*?\\\)",
                r"(?<!\\)\$[^$]*?(?<!\\)\$"):
        t = mask(t, pat)
    return t


def arg_masked(t):
    return mask(t, r"\\(?:label|%s|cite[a-z]*|includegraphics|input|include)\*?"
                   r"(?:\[[^\]]*\])*\{([^}]*)\}" % REF_CMDS, group=1)


def match_brace(t, i):
    """t[i]=='{' の対応する '}' の位置。無ければ -1。"""
    depth = 0
    while i < len(t):
        c = t[i]
        if c == "\\":
            i += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def envs(t):
    """[(name, start, end)] begin/end の対応から環境区間を作る。"""
    out, stack = [], []
    for m in re.finditer(r"\\(begin|end)\{([^}]*)\}", t):
        if m.group(1) == "begin":
            stack.append((m.group(2), m.start()))
        else:
            for k in range(len(stack) - 1, -1, -1):
                if stack[k][0] == m.group(2):
                    name, s = stack[k]
                    del stack[k:]
                    out.append((name, s, m.end()))
                    break
    return out


def captions(t):
    """[(pos, cmd, short, body)]"""
    out = []
    for m in re.finditer(r"\\(caption|subcaption)(?![A-Za-z])\*?\s*(\[([^\]]*)\])?\s*\{", t):
        s = m.end() - 1
        e = match_brace(t, s)
        if e < 0:
            continue
        out.append((m.start(), m.group(1), m.group(3), t[s + 1:e]))
    return out


def preamble_newcommand_mask(t, pre_end):
    """プリアンブルの \\newcommand 等の定義全体を空白化する。"""
    pre = t[:pre_end]
    for m in re.finditer(r"\\(?:re|provide)?newcommand\*?|\\def(?![A-Za-z])", pre):
        i = pre.find("{", m.end())
        end = match_brace(pre, i) if i >= 0 else -1
        if end < 0:
            continue
        k = re.compile(r"\s*(\[[^\]]*\])*\s*").match(pre, end + 1).end()
        if k < len(pre) and pre[k] == "{" and match_brace(pre, k) > 0:
            end = match_brace(pre, k)
        pre = pre[:m.start()] + blank(pre[m.start():end + 1]) + pre[end + 1:]
    return pre + t[pre_end:]


def parse_scope(spec):
    """規則の4列目を (種類, 値) にする。指定なしは None、不正なら ValueError。"""
    spec = spec.strip()
    if not spec:
        return None
    kind, _, value = spec.partition(":")
    if value and kind == "file":
        return kind, value
    if value and kind == "chapter":
        try:
            return kind, re.compile(value)
        except re.error:
            pass
    raise ValueError(spec)


def chapter_titles(t):
    """行ごとの「現在の章」の見出し (最初の見出しより前は None)。
    \\chapter が1つも無い文書では \\section を章とみなす。"""
    titles = [None] * (t.count("\n") + 1)
    for cmd in ("chapter", "section"):
        heads = []
        for m in re.finditer(r"\\%s\*?\s*(?:\[[^\]]*\]\s*)?\{" % cmd, t):
            end = match_brace(t, m.end() - 1)
            if end >= 0:
                heads.append((t.count("\n", 0, m.start()), t[m.end():end]))
        if heads:
            for row, title in heads:
                titles[row:] = [title] * (len(titles) - row)
            break
    return titles


def in_scope(scope, title, rel):
    if scope is None:
        return True
    kind, value = scope
    if kind == "file":
        return fnmatch.fnmatch(rel.replace(os.sep, "/"), value)
    return title is not None and value.search(title) is not None


def load_rules(paths):
    rules = []
    for p in paths:
        with open(p, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                line = line.rstrip("\n")
                if not line.strip() or line.startswith("#"):
                    continue
                cols = line.split("\t")
                if len(cols) < 3 or cols[0] not in SEV_ORDER:
                    print("warning: %s:%d: bad rule line" % (p, n), file=sys.stderr)
                    continue
                try:
                    scope = parse_scope(cols[3] if len(cols) > 3 else "")
                except ValueError:
                    print("warning: %s:%d: bad scope" % (p, n), file=sys.stderr)
                    continue
                rules.append((cols[0], re.compile(cols[1]), cols[2], scope))
    return rules


def check(lines, rules):
    t = "\n".join(l[2] for l in lines)
    starts = [0]
    for l in lines[:-1]:
        starts.append(starts[-1] + len(l[2]) + 1)
    findings = []

    def add(pos, sev, cid, msg):
        i = bisect.bisect_right(starts, pos) - 1
        line = lines[i][2]
        col = pos - starts[i]
        ex = line[max(0, col - 20):].strip()[:60]
        findings.append((i, col, sev, cid, msg, ex))

    m = re.search(r"\\begin\{document\}", t)
    pre_end = m.start() if m else 0

    # word / date
    mm = arg_masked(math_masked(t))
    off = 0
    titles = chapter_titles(preamble_newcommand_mask(t, pre_end))
    for i, row in enumerate(mm.split("\n")):
        for sev, rx, msg, scope in rules:
            if not in_scope(scope, titles[i], lines[i][0]):
                continue
            for r in rx.finditer(row):
                add(off + r.start(), sev, "word", msg)
        off += len(row) + 1
    dm = mask(mm, r"\\date\*?\{([^}]*)\}", group=1)
    dm = blank(dm[:pre_end]) + dm[pre_end:]
    for r in DATE_RE.finditer(dm):
        add(r.start(), "WARN", "date", "日付表記。日付を排除するか「ある日」等に")

    # todo
    tm = preamble_newcommand_mask(t, pre_end)
    for r in re.finditer(r"\\(?:todo|figplaceholder)\{", tm):
        add(r.start(), "ERROR", "todo", "未解決の %s" % r.group(0)[:-1])

    # labels / refs
    es = envs(t)
    floats = [e for e in es if e[0] in FLOATS]
    inside_float = lambda p: any(e[0] in FLOATS + SUBFLOATS and e[1] < p < e[2] for e in es)
    labels = {}
    for r in LABEL_RE.finditer(t):
        if "#" not in r.group(1):
            labels.setdefault(r.group(1), []).append(r.start())
    refs = []
    for r in REF_RE.finditer(t):
        for name in r.group(1).split(","):
            name = name.strip()
            if name and "#" not in name:
                refs.append((r.start(), name))
    ref_names = {n for _, n in refs}
    for name, poss in labels.items():
        if name not in ref_names:
            for p in poss:
                fl = inside_float(p)
                add(p, "WARN" if fl else "INFO", "label-unused",
                    "どこからも参照されていないラベル: %s" % name)
    for p, name in refs:
        if name not in labels:
            add(p, "ERROR", "ref-undefined", "未定義のラベルを参照: %s" % name)
    for name, s, e in floats:
        names = {n for n, ps in labels.items() if any(s < p < e for p in ps)}
        first = min((p for p, n in refs if n in names and not s < p < e), default=None)
        if first is not None and s < first:
            add(s, "WARN", "float-before-ref", "本文で参照される前に %s が出ている" % name)

    # captions
    for pos, cmd, short, body in captions(t):
        if JA_RE.search(body) or (short and JA_RE.search(short)):
            add(pos, "WARN", "caption-ja", "キャプションは英語で書く規約")
        if cmd == "caption" and short is None and r"\cite" in body:
            add(pos, "WARN", "caption-cite", "キャプション内の \\cite は図目次に入る。[短題] を付ける")

    # hline
    for name, s, e in es:
        if name in TABULARS:
            for r in re.finditer(r"\\hline", t[s:e]):
                add(s + r.start(), "INFO", "hline", "booktabs の \\toprule/\\midrule/\\bottomrule を使う")

    # eq-ref-style
    for r in re.finditer(r"式\s*[(（]?\s*\\ref\{", math_masked(t)):
        add(r.start(), "INFO", "eq-ref-style", "式参照は \\eqnref を使う")

    return findings


OPT_IN = {"hline"}  # 表の書式は論文ごとの流儀なので --only で明示したときだけ出す


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--rules", action="append", default=[])
    ap.add_argument("--only")
    ap.add_argument("--files", nargs="+")
    ap.add_argument("--since", metavar="REV")
    a = ap.parse_args(argv)
    default = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rules_ja.tsv")
    rules = load_rules([default] + a.rules)
    lines = load(a.root)
    found = check(lines, rules)
    if a.only:
        ids = set(a.only.split(","))
        found = [f for f in found if f[3] in ids]
    else:
        found = [f for f in found if f[3] not in OPT_IN]
    base = os.path.dirname(os.path.abspath(a.root))
    if a.files:
        pats = [os.path.normpath(p) for p in a.files]
        def ok(rel):
            ab = os.path.join(base, rel)
            return any(rel.endswith(p) or ab.endswith(p) for p in pats)
        found = [f for f in found if ok(lines[f[0]][0])]
    if a.since is not None:
        import changed_lines
        try:
            changed = changed_lines.changed_lines(base, a.since)
        except ValueError as e:
            print("error: --since: %s" % e, file=sys.stderr)
            return 2
        found = [f for f in found
                 if lines[f[0]][1] in changed.get(lines[f[0]][0].replace(os.sep, "/"), ())]
    found.sort(key=lambda f: (f[0], f[1]))
    cnt = dict.fromkeys(SEV_ORDER, 0)
    for i, col, sev, cid, msg, ex in found:
        cnt[sev] += 1
        print("%s:%d: [%s] %s: %s | %s" % (lines[i][0], lines[i][1], sev, cid, msg, ex))
    print("# summary: ERROR %d, WARN %d, INFO %d" % (cnt["ERROR"], cnt["WARN"], cnt["INFO"]))
    return 1 if cnt["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main())
