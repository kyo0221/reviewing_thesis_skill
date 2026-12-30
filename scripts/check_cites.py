#!/usr/bin/env python3
"""日本語LaTeX論文の引用と文献リストの対応・書誌情報の欠落を調べる。
使い方: check_cites.py ROOT.tex [--bib FILE ...] [--list]
"""
import argparse
import bisect
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_tex  # noqa: E402

CITE_RE = re.compile(
    r"\\((?:no)?cite[a-zA-Z]*)\*?\s*(?:\[[^\]]*\]\s*){0,2}\{([^{}]*)\}")
NOT_CITE = {"citestyle", "citetext", "citereset", "citesetup"}
BIBITEM_RE = re.compile(r"\\bibitem\s*(?:\[(?:[^\[\]{}]|\{[^{}]*\})*\]\s*)?\{([^{}]*)\}")
BIBFILE_RE = re.compile(r"\\(bibliography|addbibresource)\s*(?:\[[^\]]*\]\s*)?\{([^{}#]*)\}")
# この行だけで段落が切れる（見出し・環境の開始と終了・ラベル）
MATH_NAMES = check_tex.MATH_ENVS
ALONE_RE = re.compile(
    r"\s*(?:\\(?:part|chapter|section|subsection|subsubsection|paragraph)\*?"
    r"(?:\[[^\]]*\])?\{.*\}(?:\s*\\label\{[^{}]*\})?"
    r"|\\(?:begin|end)\{(?!(?:%s)\*?\})[^{}]*\}(?:\[[^\]]*\]|\{[^{}]*\})*"
    r"|\\label\{[^{}]*\})\s*$" % MATH_NAMES)
ITEM_RE = re.compile(r"\s*\\(?:item|bibitem)(?![A-Za-z])")
SENT_END_RE = re.compile(r"[．。]|\.(?=\s|$)")
SENT_MAX = 120

COMMON = ["title", "author", "year"]
ALTERNATIVES = {"year": ["date"], "author": ["editor", "organization", "institution"],
                "journal": ["journaltitle"], "school": ["institution"]}
REQUIRED = {
    "article": ["journal", "volume", "pages"],
    "inproceedings": ["booktitle", "pages"],
    "conference": ["booktitle", "pages"],
    "book": ["publisher"],
    "phdthesis": ["school"],
    "mastersthesis": ["school"],
    "thesis": ["school"],
    "techreport": ["institution"],
}
WEB_TYPES = {"misc", "online", "electronic", "www"}
ACCESS_RE = re.compile(r"参照|閲覧|アクセス|accessed|visited|retrieved", re.I)


def warn(msg):
    print("warning: " + msg, file=sys.stderr)


# ---- BibTeX ----

def read_value(s, i):
    """s[i] から値を1つ読み (値, 次の位置) を返す。閉じていなければ ValueError。"""
    if s[i] == "{":
        e = check_tex.match_brace(s, i)
        if e < 0:
            raise ValueError("unbalanced brace")
        return s[i + 1:e], e + 1
    if s[i] == '"':
        depth, j = 0, i + 1
        while j < len(s):
            if s[j] == "\\":
                j += 2
                continue
            if s[j] == "{":
                depth += 1
            elif s[j] == "}":
                depth -= 1
            elif s[j] == '"' and depth == 0:
                return s[i + 1:j], j + 1
            j += 1
        raise ValueError("unbalanced quote")
    m = re.compile(r"[^,}#\s]*").match(s, i)
    return m.group(0), m.end()


def read_fields(body):
    """'key, name = value, ...' を (key, {name: value}) にする。"""
    key, _, rest = body.partition(",")
    fields = {}
    head = re.compile(r"[\s,]*([^\s=,{}\"]+)\s*=\s*")
    i = 0
    while True:
        m = head.match(rest, i)
        if not m:
            break
        i = m.end()
        parts = []
        while i < len(rest):
            v, i = read_value(rest, i)
            parts.append(v)
            j = re.compile(r"\s*#\s*").match(rest, i)
            if not j:
                break
            i = j.end()
        fields.setdefault(m.group(1).lower(), "".join(parts).strip())
    if rest[i:].strip(" \t\r\n,"):
        raise ValueError("unparsed text")
    return key.strip(), fields


def parse_bib(path, rel):
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        raw = f.read().split("\n")
    text = "\n".join("" if l.lstrip().startswith("%") else l for l in raw)
    out, pos = [], 0
    head = re.compile(r"@\s*([A-Za-z]+)\s*\{")
    while True:
        m = head.search(text, pos)
        if not m:
            return out
        type_ = m.group(1).lower()
        line = text.count("\n", 0, m.start()) + 1
        end = check_tex.match_brace(text, m.end() - 1)
        if end < 0:
            warn("%s:%d: 閉じ括弧が無いエントリを飛ばした" % (rel, line))
            pos = m.end()
            continue
        pos = end + 1
        if type_ in ("comment", "string", "preamble"):
            continue
        try:
            key, fields = read_fields(text[m.end():end])
        except (ValueError, IndexError):
            warn("%s:%d: 読めないエントリを飛ばした" % (rel, line))
            continue
        out.append({"key": key, "type": type_, "fields": fields, "file": rel,
                    "line": line, "excerpt": raw[line - 1].strip()[:60]})


# ---- tex ----

class Doc:
    def __init__(self, root):
        self.base = os.path.dirname(os.path.abspath(root))
        self.lines = check_tex.load(root)
        self.text = "\n".join(l[2] for l in self.lines)
        self.starts = [0]
        for l in self.lines[:-1]:
            self.starts.append(self.starts[-1] + len(l[2]) + 1)
        m = re.search(r"\\begin\{document\}", self.text)
        t = check_tex.preamble_newcommand_mask(self.text, m.start() if m else 0)
        self.masked = check_tex.mask(t, r"\\verb\*?([^A-Za-z\s*]).*?\1", flags=0)
        self._paragraphs()

    def line_of(self, pos):
        return bisect.bisect_right(self.starts, pos) - 1

    def where(self, pos):
        i = self.line_of(pos)
        rel, n, line = self.lines[i]
        return rel, n, line[max(0, pos - self.starts[i] - 20):].strip()[:60]

    def _paragraphs(self):
        """各行に段落番号を振る。コメントだけの行は段落を切らない。"""
        cache = {}

        def is_comment(rel, n):
            if rel not in cache:
                with open(os.path.join(self.base, rel), encoding="utf-8", errors="replace") as f:
                    cache[rel] = f.read().split("\n")
            return cache[rel][n - 1].lstrip().startswith("%")

        self.para = []
        pid, prev, cut = 0, None, False
        for rel, n, line in self.lines:
            blank = not line.strip() and not is_comment(rel, n)
            alone = bool(ALONE_RE.match(line))
            if cut or blank or alone or rel != prev or ITEM_RE.match(line):
                pid += 1
            cut = blank or alone
            prev = rel
            self.para.append(pid)

    def sentence(self, start, end):
        """start..end の引用を含む1文を1行にして返す。"""
        first = last = self.line_of(start)
        tail = self.line_of(end - 1)
        while first > 0 and self.para[first - 1] == self.para[first]:
            first -= 1
        last = tail
        while last + 1 < len(self.lines) and self.para[last + 1] == self.para[tail]:
            last += 1
        a = self.starts[first]
        b = self.starts[last] + len(self.lines[last][2])
        para = self.text[a:b]
        s, e = start - a, end - a
        # 引用の省略可能引数などにある句点では区切らない
        probe = CITE_RE.sub(lambda m: "x" * len(m.group(0)), para)
        left, right = 0, len(para)
        for m in SENT_END_RE.finditer(probe):
            if m.end() <= s:
                left = m.end()
            elif m.start() >= e:
                right = m.end()
                break

        def squash(x):
            return re.sub(r"[ \t\r\n]+", " ", x)

        pre = squash(para[left:s]).lstrip()
        cite = squash(para[s:e])
        out = (pre + cite + squash(para[e:right])).rstrip()
        if len(out) > SENT_MAX:
            at = max(0, min(len(pre) + len(cite) // 2 - SENT_MAX // 2, len(out) - SENT_MAX))
            out = out[at:at + SENT_MAX]
        return out

    def cites(self):
        """([(key, start, end)], nocite されたキーの集合)"""
        found, nocite = [], set()
        for m in CITE_RE.finditer(self.masked):
            if m.group(1) in NOT_CITE:
                continue
            keys = [k.strip() for k in m.group(2).split(",")]
            keys = [k for k in keys if k and "#" not in k]
            if m.group(1) == "nocite":
                nocite.update(keys)
            else:
                found.extend((k, m.start(), m.end()) for k in keys)
        return found, nocite

    def bibitems(self):
        """{key: 位置} (thebibliography の中だけ)"""
        out = {}
        spans = [(s, e) for n, s, e in check_tex.envs(self.masked) if n == "thebibliography"]
        for s, e in sorted(spans):
            for m in BIBITEM_RE.finditer(self.masked, s, e):
                out.setdefault(m.group(1).strip(), m.start())
        return out, bool(spans)

    def bib_files(self):
        out = []
        for m in BIBFILE_RE.finditer(self.masked):
            names = m.group(2).split(",") if m.group(1) == "bibliography" else [m.group(2)]
            for name in names:
                name = name.strip()
                if not name:
                    continue
                if not name.endswith(".bib"):
                    name += ".bib"
                p = os.path.normpath(os.path.join(self.base, name))
                if p not in out:
                    out.append(p)
        return out


# ---- 検査 ----

def has(fields, name):
    return any(fields.get(n) for n in [name] + ALTERNATIVES.get(name, []))


def norm_doi(s):
    return re.sub(r"^https?://(?:dx\.)?doi\.org/", "", s.strip().lower())


def norm_title(s):
    return "".join(c for c in s.lower() if unicodedata.category(c)[0] not in "PSZC")


def check_entries(entries):
    """[(entry, sev, cid, msg)]"""
    out = []
    dois, titles = {}, {}
    for e in entries:
        key, f = e["key"], e["fields"]
        missing = [n for n in COMMON + REQUIRED.get(e["type"], []) if not has(f, n)]
        if missing:
            out.append((e, "WARN", "bib-field", "%s（@%s）に項目が無い: %s"
                        % (key, e["type"], ", ".join(missing))))
        web = f.get("url") or "http" in f.get("howpublished", "")
        if (web and e["type"] in WEB_TYPES and not f.get("urldate")
                and not ACCESS_RE.search(f.get("note", ""))):
            out.append((e, "WARN", "bib-urldate", "%s: Web 資料に参照日が無い" % key))
        doi = norm_doi(f.get("doi", ""))
        title = norm_title(f.get("title", ""))
        same = None
        if doi and doi in dois:
            same = (dois[doi], "doi")
        elif len(title) >= 10 and title in titles:
            same = (titles[title], "題目")
        if same and same[0] != key:
            gap = " " if same[1] == "doi" else ""
            out.append((e, "WARN", "bib-duplicate", "%s は %s と同じ文献（%s%sが一致）"
                        % (key, same[0], same[1], gap)))
        if doi:
            dois.setdefault(doi, key)
        if len(title) >= 10:
            titles.setdefault(title, key)
    return out


def print_list(doc, cites, entries, bibitems):
    known = dict.fromkeys(bibitems)
    for e in entries:
        if known.get(e["key"]) is None:
            known[e["key"]] = e
    places = {}
    for key, s, e in cites:
        if key in known:
            places.setdefault(key, []).append((s, e))
    order = list(places) + sorted(k for k in known if k not in places)
    for key in order:
        ent = known[key]
        if ent is None:
            print("[%s] bibitem" % key)
        else:
            f = ent["fields"]
            year = f.get("year") or f.get("date", "")[:4] or "-"
            title = " ".join(f.get("title", "").split())[:60]
            print(("[%s] @%s %s %s" % (key, ent["type"], year, title)).rstrip())
        rows = []
        for s, e in places.get(key, []):
            rel, n, _ = doc.where(s)
            row = "  %s:%d: %s" % (rel, n, doc.sentence(s, e))
            if row not in rows:
                rows.append(row)
        print("\n".join(rows) if rows else "  (引用なし)")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--bib", nargs="+", action="extend", default=[])
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    doc = Doc(a.root)

    entries, read_any = [], False
    paths = [os.path.abspath(p) for p in a.bib] if a.bib else doc.bib_files()
    for p in paths:
        rel = os.path.relpath(p, doc.base)
        if not os.path.isfile(p):
            warn("文献ファイルが見つからない: %s" % rel)
            continue
        entries.extend(parse_bib(p, rel))
        read_any = True
    bibitems, has_thebib = doc.bibitems()
    cites, nocite = doc.cites()

    if a.list:
        print_list(doc, cites, entries, bibitems)
        return 0

    found = []  # (並び順, ファイル, 行, 重大度, 検査ID, メッセージ, 抜粋)

    def add_tex(pos, sev, cid, msg):
        rel, n, ex = doc.where(pos)
        found.append(((0, pos), rel, n, sev, cid, msg, ex))

    def add_bib(i, e, sev, cid, msg):
        found.append(((1, i), e["file"], e["line"], sev, cid, msg, e["excerpt"]))

    defined = {e["key"] for e in entries} | set(bibitems)
    if read_any or has_thebib:
        for key, s, _ in cites:
            if key not in defined:
                add_tex(s, "ERROR", "cite-undefined", "文献リストに無いキーを引用: %s" % key)
    else:
        warn("文献リストが読めないので cite-undefined は調べない")

    index = {id(e): i for i, e in enumerate(entries)}
    used = {k for k, _, _ in cites} | nocite
    if "*" not in nocite:
        msg = "本文で引用されていない文献: %s"
        in_bib = set()
        for e in entries:
            in_bib.add(e["key"])
            if e["key"] not in used:
                add_bib(index[id(e)], e, "INFO", "bib-unused", msg % e["key"])
        for key, pos in bibitems.items():
            if key not in used and key not in in_bib:
                add_tex(pos, "INFO", "bib-unused", msg % key)
    for e, sev, cid, msg in check_entries(entries):
        add_bib(index[id(e)], e, sev, cid, msg)

    found.sort(key=lambda f: f[0])
    cnt = dict.fromkeys(check_tex.SEV_ORDER, 0)
    for _, rel, n, sev, cid, msg, ex in found:
        cnt[sev] += 1
        print("%s:%d: [%s] %s: %s | %s" % (rel, n, sev, cid, msg, ex))
    print("# summary: ERROR %d, WARN %d, INFO %d" % (cnt["ERROR"], cnt["WARN"], cnt["INFO"]))
    return 1 if cnt["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main())
