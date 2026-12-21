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
