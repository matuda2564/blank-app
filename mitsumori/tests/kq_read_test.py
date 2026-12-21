"""見積を作る: 下請けの見積(文字入りPDF)から、明細の名前と金額・会社名を取れること(架空の会社・架空の金額)。"""
import sys, os, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import fitz
import mc_core as C, kq_read

def make_pdf(path, items, tax=True, issuer="株式会社甲メンテナンス", hdr_every_page=True):
    doc = fitz.open(); pg = doc.new_page()
    w = lambda x, y, t: pg.insert_text((x, y), t, fontname="japan", fontsize=10)
    w(40, 50, "御 見 積 書"); w(40, 80, "乙商事株式会社 御中"); w(380, 80, issuer)
    y = 140
    hdr = lambda y: [w(x, y, t) for x, t in ((40, "品名"), (300, "数量"), (340, "単位"), (400, "単価"), (480, "金額"))]
    hdr(y)
    s = 0
    for i, (nm, q, p) in enumerate(items, 1):
        y += 20; s += q * p
        if y > 780:
            pg = doc.new_page(); y = 60
            if hdr_every_page: hdr(y); y += 20
        w(40, y, f"{i} {nm}"); w(305, y, str(q)); w(342, y, "式"); w(400, y, f"{p:,}"); w(480, y, f"{q*p:,}")
    y += 30; w(40, y, "小計"); w(480, y, f"{s:,}")
    if tax: y += 20; w(40, y, "消費税"); w(480, y, f"{s//10:,}"); y += 20; w(40, y, "合計"); w(480, y, f"{s + s//10:,}")
    doc.save(path)

d0 = tempfile.mkdtemp()
p = os.path.join(d0, "q.pdf")
make_pdf(p, [("交換作業", 1, 18000), ("消耗諸経費", 1, 5000)])
r = kq_read.extract(C.read_doc(p, "見積"), ["甲メンテナンス", "丙工業"])
assert [(x["name"], x["amount"]) for x in r["rows"]] == [("交換作業", 18000), ("消耗諸経費", 5000)], r
assert r["sum"] == 23000 and r["check"] == "ok" and r["match"] == "甲メンテナンス", r
assert all(x["sure"] for x in r["rows"]) and not r["ocr"], r
# 100行の見積でも、全部取れて、合計が合う
items = [(f"部品交換 作業{i}", (i % 3) + 1, 1000 + i * 10) for i in range(100)]
make_pdf(p, items, tax=False, issuer="丙工業株式会社")
r = kq_read.extract(C.read_doc(p, "見積"), ["甲メンテナンス", "丙工業"])
assert len(r["rows"]) == 100 and r["check"] == "ok" and r["match"] == "丙工業", (len(r["rows"]), r["check"], r["match"], r["notes"])
assert r["rows"][5]["name"] == "部品交換 作業5" and r["rows"][5]["amount"] == 3 * 1050, r["rows"][5]
# 2ページ目から見出しが無い見積でも、全部取れる
make_pdf(p, items, tax=True, issuer="丙工業株式会社", hdr_every_page=False)
r = kq_read.extract(C.read_doc(p, "見積"), ["丙工業"])
assert len(r["rows"]) == 100 and r["check"] == "ok", (len(r["rows"]), r["check"], r["sums"], r["sum"])
# 登録に無い会社は、勝手に選ばない
r = kq_read.extract(C.read_doc(p, "見積"), ["甲メンテナンス"])
assert r["match"] is None, r
print("kq_read_test OK")

# ---- 点検で見つかった型(値引き・節ごとの小計・金額の無い行・名前の数字・会社の取り違え)
def make2(path, spec, issuer="株式会社甲メンテナンス", to="乙商事株式会社"):
    doc = fitz.open(); pg = doc.new_page()
    w = lambda x, y, t: pg.insert_text((x, y), t, fontname="japan", fontsize=10)
    w(40, 50, "御 見 積 書"); w(40, 80, f"{to} 御中"); w(380, 80, issuer)
    y = 140
    for x, t in ((40, "品名"), (300, "数量"), (340, "単位"), (400, "単価"), (480, "金額")): w(x, y, t)
    for row in spec:
        y += 20
        if row[0] == "i":
            _, nm, q, p_, a = row; w(40, y, nm)
            if q: w(305, y, q); w(342, y, "式")
            if p_: w(400, y, p_)
            if a: w(480, y, a)
        else: w(40, y, row[1]); w(480, y, row[2])
    doc.save(path)

def ex(spec, rates=("甲メンテナンス",), **kw):
    make2(p, spec, **kw); return kq_read.extract(C.read_doc(p, "見積"), list(rates))

for neg in ("-3,000", "△3,000", "▲3,000", "(3,000)"):
    r = ex([("i", "交換作業", "1", "18,000", "18,000"), ("i", "お値引き", "", "", neg), ("i", "消耗品", "2", "500", "1,000"), ("s", "小計", "16,000")])
    assert [(x["name"], x["amount"]) for x in r["rows"]] == [("交換作業", 18000), ("お値引き", -3000), ("消耗品", 1000)] and r["check"] == "ok", (neg, r["rows"], r["check"])
# 小計の後ろの値引き → 合計で検算
r = ex([("i", "交換作業", "1", "19,000", "19,000"), ("s", "小計", "19,000"), ("i", "出精値引", "", "", "-3,000"), ("s", "合計", "16,000"), ("s", "消費税", "1,600"), ("s", "税込合計", "17,600")])
assert r["sum"] == 16000 and r["check"] == "ok", (r["rows"], r["sums"], r["check"])
# 値引きを正の数で書いた見積も、引く額にする(注意を出す)
r = ex([("i", "交換作業", "1", "19,000", "19,000"), ("i", "出精値引", "", "", "3,000"), ("s", "合計", "16,000")])
assert r["sum"] == 16000 and r["check"] == "ok" and any("引く額" in n for n in r["notes"]), r
# 節ごとの小計: 2つ目の節も読む
r = ex([("i", "A工事", "1", "10,000", "10,000"), ("s", "小計", "10,000"), ("i", "B工事", "1", "20,000", "20,000"), ("s", "小計", "20,000"), ("s", "合計", "30,000")])
assert [x["name"] for x in r["rows"]] == ["A工事", "B工事"] and r["check"] == "ok", r
# 金額の無い行は、隣に混ぜずに「金額が読めない」で残す
r = ex([("i", "SUS304 板 t3", "1", "", ""), ("i", "ボルト M8", "10", "50", "500"), ("s", "小計", "500")])
assert [(x["name"], x["amount"]) for x in r["rows"]] == [("SUS304 板 t3", None), ("ボルト M8", 500)] and r["n_unsure"] == 1, r["rows"]
# 名前の先頭の数字(電線の太さ・3相)は残す。行番号(1, 2 …)だけ外す
r = ex([("i", "1 2.5sq ケーブル", "1", "300", "300"), ("i", "2 3 相モーター", "1", "700", "700"), ("s", "小計", "1,000")])
assert [x["name"] for x in r["rows"]] == ["2.5sq ケーブル", "3 相モーター"], r["rows"]
r = ex([("i", "0.75sq 配線", "1", "300", "300"), ("i", "100 V 電源ケーブル", "1", "700", "700"), ("s", "小計", "1,000")])
assert [x["name"] for x in r["rows"]] == ["0.75sq 配線", "100 V 電源ケーブル"], r["rows"]
# 会社: 似ているだけの名前は選ばない(候補に出す)/ 宛先(御中)の会社は選ばない / 同点は選ばない
r = ex([("i", "作業", "1", "1,000", "1,000")], rates=("山田工業",), issuer="山田工芸株式会社")
assert r["match"] is None and r["cands"] == ["山田工業"], r
r = ex([("i", "作業", "1", "1,000", "1,000")], rates=("乙商事", "甲メンテナンス"))
assert r["match"] == "甲メンテナンス", r
r = ex([("i", "作業", "1", "1,000", "1,000")], rates=("甲メンテナンス東", "甲メンテナンス西"))
assert r["match"] is None and len(r["cands"]) == 2, r
print("kq_read_test(点検の型) OK")

# 小計・消費税・合計を表の右下(単価の列あたり)に書く見積(よくある形)。それらを明細に入れない
def make_sample(out):
    doc = fitz.open(); pg = doc.new_page(width=595, height=842)
    F = "japan"
    def w(x, y, t, s=10, right=False):
        if right: x = x - fitz.get_text_length(t, fontname=F, fontsize=s)
        pg.insert_text((x, y), t, fontname=F, fontsize=s)
    w(230, 60, "御 見 積 書", 20)
    w(400, 95, "見積No. M-2026-1221"); w(400, 110, "発行日 2026年12月21日")
    w(40, 110, "乙商事株式会社 御中", 13); pg.draw_line((40, 115), (250, 115))
    w(40, 140, "下記の通り御見積申し上げます。")
    w(360, 140, "株式会社甲メンテナンス", 12); w(360, 155, "〒000-0000 架空県架空市1-2-3"); w(360, 170, "TEL 00-0000-0000")
    w(40, 190, "件名: 印刷機 定期メンテナンス および 部品交換")
    items = [("定期点検作業", 1, "式", 18000), ("ローラー交換作業", 2, "本", 6500), ("給紙ユニット清掃", 1, "式", 4200),
             ("2.5sq ケーブル", 10, "m", 180), ("ボルト M8", 20, "個", 45), ("消耗諸経費", 1, "式", 5000), ("出張費", 1, "式", 8000)]
    cols = [40, 70, 300, 345, 380, 460, 555]   # No / 品名 / 数量 / 単位 / 単価 / 金額
    y0 = 215; rh = 22
    hdr = ["No", "品名", "数量", "単位", "単価", "金額"]
    rows = [[str(i + 1), n, str(q), u, f"{p:,}", f"{q*p:,}"] for i, (n, q, u, p) in enumerate(items)]
    sub = sum(q * p for _, q, _, p in items)
    rows.append(["", "出精値引", "", "", "", "-2,000"])
    sub2 = sub - 2000
    nrow = len(rows) + 1
    pg.draw_rect(fitz.Rect(cols[0], y0, cols[-1], y0 + rh), fill=(0.88, 0.9, 0.95), color=None)
    for i in range(nrow + 1): pg.draw_line((cols[0], y0 + i * rh), (cols[-1], y0 + i * rh))
    for x in cols: pg.draw_line((x, y0), (x, y0 + nrow * rh))
    for r, row in enumerate([hdr] + rows):
        y = y0 + r * rh + 15
        for c, t in enumerate(row):
            if c in (0, 1, 3) or r == 0: w(cols[c] + 5, y, t)
            else: w(cols[c + 1] - 5, y, t, right=True)
    y = y0 + nrow * rh + 25
    tax = sub2 // 10
    for lab, v in (("小計", sub2), ("消費税(10%)", tax), ("合計", sub2 + tax)):
        w(380, y, lab, 11); w(555, y, f"{v:,}", 11, right=True); pg.draw_line((380, y + 5), (555, y + 5)); y += 22
    w(40, y + 20, "備考: 有効期限 発行日より30日 / お支払条件 月末締め翌月末払い")
    doc.save(out)
make_sample(p)
r = kq_read.extract(C.read_doc(p, "見積"), ["甲メンテナンス"])
assert len(r["rows"]) == 8 and r["sum"] == 48900 and r["tax"] == 4890 and r["final"] == 53790 and r["check"] == "ok", (r["rows"], r["sums"], r["tax"], r["check"])
assert r["rows"][3]["name"] == "2.5sq ケーブル" and r["rows"][-1]["amount"] == -2000 and r["match"] == "甲メンテナンス", r["rows"]
print("kq_read_test(右下の合計) OK")
