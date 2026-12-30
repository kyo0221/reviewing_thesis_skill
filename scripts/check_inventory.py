#!/usr/bin/env python3
"""付録・図表の参照元と、使われていない画像ファイルを一覧にする。
使い方: check_inventory.py ROOT.tex [--images DIR ...] [--list]
"""
import argparse
import bisect
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_tex  # noqa: E402

IMAGE_EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".eps")
# 数字が小さいほど上位。subsubsection 以下はラベル探索の区切りにだけ使う
LEVELS = {"part": 0, "chapter": 1, "section": 2, "subsection": 3,
          "subsubsection": 4, "paragraph": 5, "subparagraph": 6}
LISTED = ("chapter", "section", "subsection")
HEADING_RE = re.compile(r"\\(%s)(?![A-Za-z])\*?\s*(?:\[[^\]]*\]\s*)?\{" % "|".join(LEVELS))
APPENDIX_RE = re.compile(r"\\appendix(?![A-Za-z])")
BIB_RE = re.compile(r"\\begin\{thebibliography\}|\\bibliography\s*\{")
GRAPHICS_RE = re.compile(r"\\includegraphics\*?\s*(?:\[[^\]]*\]\s*)*\{([^}]*)\}")
HEADER = ("種別", "ラベル", "場所", "区分", "本文参照", "付録参照", "見出し・キャプション")


def one_line(s):
    return " ".join(check_tex.LABEL_RE.sub("", s).split())


class Document:
    def __init__(self, lines):
        self.lines = lines
        self.raw = "\n".join(l[2] for l in lines)
        self.starts = [0]
        for l in lines[:-1]:
            self.starts.append(self.starts[-1] + len(l[2]) + 1)
        m = re.search(r"\\begin\{document\}", self.raw)
        self.pre_end = m.start() if m else 0
        # プリアンブルのマクロ定義内の \ref や \appendix は数えない
        self.t = check_tex.preamble_newcommand_mask(self.raw, self.pre_end)
        end_doc = re.search(r"\\end\{document\}", self.t)
        self.doc_end = end_doc.start() if end_doc else len(self.t)

        m = APPENDIX_RE.search(self.t, self.pre_end)
        self.app_start = m.start() if m else len(self.t)
        self.app_end = len(self.t)
        if m:
            bib = BIB_RE.search(self.t, m.end())
            if bib:
                self.app_end = bib.start()

        self.envs = check_tex.envs(self.t)
        self.labels = [(r.start(), r.group(1)) for r in check_tex.LABEL_RE.finditer(self.t)
                       if "#" not in r.group(1)]
        self.refs = []
        for r in check_tex.REF_RE.finditer(self.t):
            names = {n.strip() for n in r.group(1).split(",")}
            self.refs.append((r.start(), {n for n in names if n and "#" not in n}))

    def in_appendix(self, pos):
        return self.app_start <= pos < self.app_end

    def place(self, pos):
        i = bisect.bisect_right(self.starts, pos) - 1
        return i, pos - self.starts[i]

    def count_refs(self, names, start, end):
        """[start, end) の外から names を参照する回数を (本文, 付録) で返す。"""
        body = app = 0
        for pos, targets in self.refs:
            if start <= pos < end or not targets & names:
                continue
            if pos < self.app_start:
                body += 1
            elif self.in_appendix(pos):
                app += 1
        return body, app

    def item(self, kind, label, names, start, end, title):
        body, app = self.count_refs(names, start, end)
        return {"kind": kind, "label": label, "names": names, "start": start, "end": end,
                "title": title, "body": body, "app": app}

    def floats(self):
        captions = check_tex.captions(self.t)
        subs = [e for e in self.envs if e[0] in check_tex.SUBFLOATS]
        in_sub = lambda p: any(s < p < e for _, s, e in subs)
        out = []
        for name, s, e in self.envs:
            if name not in check_tex.FLOATS or s < self.pre_end:
                continue
            inner = [(p, n) for p, n in self.labels if s < p < e]
            # 代表ラベルと代表キャプションは subfigure の外のものを優先する
            own = sorted(inner, key=lambda x: (in_sub(x[0]), x[0]))
            caps = sorted((c for c in captions if s < c[0] < e),
                          key=lambda c: (c[1] != "caption" or in_sub(c[0]), c[0]))
            out.append(self.item(name.rstrip("*"), own[0][1] if own else None,
                                 {n for _, n in inner}, s, e,
                                 one_line(caps[0][3]) if caps else ""))
        return out

    def headings(self):
        found = []
        for m in HEADING_RE.finditer(self.t, self.pre_end):
            close = check_tex.match_brace(self.t, m.end() - 1)
            if close >= 0:
                found.append((m.start(), m.end(), close, m.group(1)))
        # 見出しの節をまたがせない位置
        walls = [p for p in (self.app_start, self.app_end, self.doc_end) if p < len(self.t)]
        enclosing = lambda p: {(n, s) for n, s, e in self.envs if s < p < e}
        out = []
        for i, (start, arg, close, kind) in enumerate(found):
            if kind not in LISTED:
                continue
            limit = min([p for p in walls if p > start] + [len(self.t)])
            next_any = min([h[0] for h in found[i + 1:i + 2]] + [limit])
            end = min([h[0] for h in found[i + 1:] if LEVELS[h[3]] <= LEVELS[kind]] + [limit])
            outer = enclosing(start)
            label = next((n for p, n in self.labels
                          if start < p < next_any and enclosing(p) == outer), None)
            out.append(self.item(kind, label, {label} if label else set(), start, end,
                                 one_line(self.t[arg:close])))
        return out


def check(doc, floats, headings):
    found = []

    def add(pos, sev, cid, msg):
        i, col = doc.place(pos)
        ex = doc.lines[i][2][max(0, col - 20):].strip()[:60]
        found.append((i, col, sev, cid, msg, ex))

    for f in floats:
        name = "%s（%s）" % (f["kind"], f["label"] or "ラベルなし")
        if doc.in_appendix(f["start"]):
            if not f["body"]:
                msg = "付録の %sは本文から参照されていない" % name
                if f["app"]:
                    msg += "（付録内から %d 回）" % f["app"]
                add(f["start"], "WARN", "appendix-unreferenced", msg)
        elif f["start"] < doc.app_start and f["label"] and f["body"] + f["app"] == 1:
            add(f["start"], "INFO", "float-single-ref", "%sは 1 回しか参照されていない" % name)

    for h in headings:
        if h["kind"] == "subsection" or not doc.in_appendix(h["start"]) or h["body"]:
            continue
        if not any(f["body"] for f in floats if h["start"] < f["start"] < h["end"]):
            add(h["start"], "WARN", "appendix-section-unreferenced",
                "付録の節「%s」は，節も中の図表も本文から参照されていない" % h["title"])
    return sorted(found, key=lambda f: (f[0], f[1]))


def unused_images(doc, base, dirs):
    used = set()
    used_dirs = set()
    # マクロ定義内の固定パスも読み込みに数えるので、マスク前の本文を使う
    for m in GRAPHICS_RE.finditer(doc.raw):
        path = m.group(1).strip().strip('"')
        if not path or "#" in path or "\\" in path:
            continue
        full = os.path.normpath(os.path.join(base, path))
        cands = [full] if full.lower().endswith(IMAGE_EXTS) else []
        cands += [full + ext for ext in IMAGE_EXTS]
        hit = next((c for c in cands if os.path.isfile(c)), None)
        if hit:
            used.add(os.path.realpath(hit))
            used_dirs.add(os.path.dirname(hit))
    unused = {}
    for d in (dirs or used_dirs):
        for name in os.listdir(d):
            p = os.path.abspath(os.path.join(d, name))
            if (name.lower().endswith(IMAGE_EXTS) and os.path.isfile(p)
                    and os.path.realpath(p) not in used):
                unused[os.path.realpath(p)] = os.path.relpath(p, base)
    return sorted(unused.values())


def print_list(doc, items):
    print("\t".join(HEADER))
    for it in sorted(items, key=lambda x: x["start"]):
        i = doc.place(it["start"])[0]
        print("\t".join((
            it["kind"], it["label"] or "-", "%s:%d" % doc.lines[i][:2],
            "appendix" if doc.in_appendix(it["start"]) else "body",
            str(it["body"]), str(it["app"]), it["title"][:40])))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--images", nargs="+", action="extend", default=[], metavar="DIR")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--all", action="store_true",
                    help="1回しか参照されていない図表（float-single-ref）も出す")
    a = ap.parse_args(argv)
    base = os.path.dirname(os.path.abspath(a.root))
    try:
        doc = Document(check_tex.load(a.root))
        floats, headings = doc.floats(), doc.headings()
        if a.list:
            print_list(doc, floats + headings)
            return 0
        found = check(doc, floats, headings)
        if not a.all:  # 参照が1回の図表は普通にあるので、求められたときだけ出す
            found = [f for f in found if f[3] != "float-single-ref"]
        images = unused_images(doc, base, a.images)
    except OSError as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    cnt = dict.fromkeys(check_tex.SEV_ORDER, 0)
    for i, _, sev, cid, msg, ex in found:
        cnt[sev] += 1
        print("%s:%d: [%s] %s: %s | %s" % (doc.lines[i][0], doc.lines[i][1], sev, cid, msg, ex))
    for path in images:
        cnt["INFO"] += 1
        print("%s:0: [INFO] image-unused: どこからも読み込まれていない | " % path)
    print("# summary: ERROR %d, WARN %d, INFO %d" % (cnt["ERROR"], cnt["WARN"], cnt["INFO"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
