"""入金確認ツール: CSVの読み取りの試験(作り物のデータだけを使う)。使い方: python tests/csv_test.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import nk_core as nk
try: sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception: pass

ok = True


def check(label, cond):
    global ok
    print(("OK  " if cond else "NG  ") + label); ok = ok and cond


def write(text, enc):
    fd, p = tempfile.mkstemp(suffix=".csv"); os.close(fd)
    open(p, "wb").write(text.encode(enc)); return p


# 1) 1列目が銀行名・「入金日」「入金額」「ユーザー」の形(入金だけの一覧。金額が空の行もある)
SAMPLE = "\r\n".join([
    "テスト銀行,入金日,入金額,ユーザー",
    "2026120100001,2026/12/01,304866,ｱｻﾋｶｾｲ",
    "2026120100002,2026/12/01,,Dｺｸﾌﾞﾃｽﾄ",
    "2026120200003,2026/12/02,75020,ﾊﾁﾖｳﾃｽﾄｺｳｷﾞﾖｳ(ｶ",
    "2026120300004,2026/12/03,\"1,082,928\",ﾕ)ｲｽﾞﾐﾃｽﾄ",
])
for enc in ("cp932", "utf-8-sig"):
    p = write(SAMPLE, enc)
    d = nk.read_csv(p, name="999999202612171300.csv")
    os.remove(p)
    c = d.get("csv", {}).get("cols", {})
    check(f"[{enc}] 見出しを見つける(入金日=日付・入金額=入金・ユーザー=名義)", c.get("date") == 1 and c.get("in") == 2 and c.get("desc") == 3)
    check(f"[{enc}] 4行を読む", len(d["rows"]) == 4)
    check(f"[{enc}] 入金の合計", sum(r["in"] or 0 for r in d["rows"]) == 304866 + 75020 + 1082928)
    hits = nk.search([d], "アサヒカセイ")
    check(f"[{enc}] 名前で探せる", bool(hits) and "ｱｻﾋ" in str(hits))

# 2) 従来の形(日付・摘要・お支払金額・お預り金額・残高)が変わらず読める
p = write("日付,摘要,お支払金額,お預り金額,残高\n2026/11/01,ﾌﾘｺﾐ ｶ)ﾃｽﾄ,,1000,11000\n2026/11/02,ｼﾊﾗｲ ﾃｽﾄ,500,,10500\n", "cp932")
d = nk.read_csv(p); os.remove(p)
c = d["csv"]["cols"]
check("従来の形: 列", c.get("date") == 0 and c.get("desc") == 1 and c.get("out") == 2 and c.get("in") == 3 and c.get("bal") == 4)
check("従来の形: 2行", len(d["rows"]) == 2)

# 3) 見出しが無いとき、最初の行を画面に出す
p = write("1,ABC,999\n2,DEF,888\n", "utf-8")
d = nk.read_csv(p); os.remove(p)
check("見出しが無い: 最初の行を知らせる", any("最初の行" in n for n in d["notes"]))

# 4) 名前でない列(番号・口座)を、名義と取り違えない
for head, row, want in (("取引日,お客様番号,振込人名,入金額,残高", "2026/12/01,1001,ｶ)ﾃｽﾄ,1000,5000", 2),
                        ("日付,相手先口座,名義,入金額,出金額", "2026/12/01,1234567,甲商事,1000,", 2),
                        ("日付,お名前コード,お名前,入金額", "2026/12/01,77,ﾃｽﾄ,1000", 2)):
    p = write(head + "\n" + row + "\n", "utf-8"); d = nk.read_csv(p); os.remove(p)
    check(f"名義の列を取り違えない: {head}", d["csv"]["cols"].get("desc") == want)

print("CSV TEST OK" if ok else "CSV TEST NG"); sys.exit(0 if ok else 1)
