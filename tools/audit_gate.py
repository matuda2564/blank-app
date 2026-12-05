"""配る前の点検の門(松田決裁 2026-12-05「アプリが出来たら Cloudflare で確認することを絶対とする」)。

security/監査記録.md の表に載っていないアプリがあれば、終了コード 1 で止める。
使い方:
  python tools/audit_gate.py            このリポジトリのアプリを全部調べる
  python tools/audit_gate.py mitsumori  そのアプリだけ調べる(配る工程で使う)

アプリとみなすもの:
  - 一番上のフォルダで、launcher.py か server.py があるもの(例: mitsumori, nyukin)
  - docs/ の下のフォルダで、index.html があるもの(例: docs/ita → ita)
"""
import os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = os.path.join(ROOT, "security", "監査記録.md")


def apps():
    found = []
    for d in sorted(os.listdir(ROOT)):
        p = os.path.join(ROOT, d)
        if d.startswith(".") or not os.path.isdir(p):
            continue
        if os.path.exists(os.path.join(p, "launcher.py")) or os.path.exists(os.path.join(p, "server.py")):
            found.append(d)
    docs = os.path.join(ROOT, "docs")
    if os.path.isdir(docs):
        for d in sorted(os.listdir(docs)):
            if os.path.exists(os.path.join(docs, d, "index.html")):
                found.append(d)
    return found


def audited():
    """表の2列目(アプリ)。日付の列が YYYY-MM-DD の行だけを数える"""
    names = set()
    if not os.path.exists(RECORD):
        return names
    for line in open(RECORD, encoding="utf-8"):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", cells[0]):
            names.add(cells[1])
    return names


def main(argv):
    want = argv or apps()
    done = audited()
    miss = [a for a in want if a not in done]
    for a in want:
        print(("OK  " if a in done else "NG  ") + a)
    if miss:
        print("\n点検の記録が無いアプリがあります: " + ", ".join(miss))
        print("CLAUDE.md の 1. の手順(.claude/skills/security-audit)で点検し、security/監査記録.md に1行足してから配ってください。")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
