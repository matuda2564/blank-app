# -*- coding: utf-8 -*-
"""仕入リスト ⇔ 請求書(月次)の試験。作りものの仕入リストと、作りものの請求書(ファイル名だけが大事)で確かめる。
 1) 請求書が無い仕入先が、出る
 2) 金額が合う仕入先は一致(1円の差・請求書が複数枚・会社名の書き方の違い・打ち間違い を含む)
 3) 金額が違う仕入先は、理由の手がかりつきで出る(請求書がもう1枚・値引き・取消の入れすぎ)
 4) 仕入リストに無い会社の請求書・ファイル名から金額を読めない請求書も、黙って捨てない
 5) zip のまま入れても、同じ結果 / サーバーの結果の形(画面に渡す形)でも、同じ
使い方: python sh_match_test.py"""
import os, sys, tempfile, shutil, zipfile, json
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
tmp = tempfile.mkdtemp(); os.environ["MC_WORK"] = os.path.join(tmp, "w")
import openpyxl, fitz, sh_match as M

HEAD = ["仕入先", "支払先", "計上日", "型番", "品名", "仕入数", "仕入単価", "仕入金額", "消費税", "税込仕入金額", "納品書確認"]
def row(pay, net, d="2026-10-05", name="部品", chk="確認済"):
    tax = round(net * 0.1); return [pay, pay, d, "X-1", name, 1, net, net, tax, net + tax, chk]
ROWS = [row("(株)アルファ", 10000), row("(株)アルファ", 20000),          # 一致(税込 33,000)
        row("ベータ電機", 1000), row("ベータ電機", 2000),                 # 請求書2枚に分かれている(1,100 + 2,200)
        row("ＧＡＭＭＡ", 5000),                                       # ファイル名は GAMNA(打ち間違い)
        row("デルタ・ササキ", 3333),                                    # ファイル名は (株)デルタ・1円の差
        row("イプシロン", 40000), row("イプシロン", 60000, "2026-10-26", "作業費", "未確認"),   # 請求書は 44,000 だけ = 66,000 の分が無い
        row("ゼータ", 100000),                                         # 請求書は 3% 引き
        row("イータ", 50000), row("イータ", -8000, "2026-10-31", "取消"), row("イータ", -8000, "2026-10-31", "取消"),   # 取消を1回 入れすぎ
        row("シータ商会", 7000), row("通販サイト", 900)]                    # 請求書なし
FILES = ["20261031(株)アルファ￥33,000.pdf", "20261031ベータ電機￥1,100.pdf", "20261031ベータ電機￥2,200(2).pdf", "20261031(株)GAMNA￥5,500.pdf",
         "20261031(株)デルタ￥3,667.pdf", "20261031イプシロン￥44,000.pdf", "20261031ゼータ￥106,700.pdf", "20261031イータ￥46,200.pdf",
         "20261031オメガ工業￥9,999.pdf", "スキャン0001.pdf"]

def build(root, as_zip=False):
    ld, idr = os.path.join(root, "仕入リスト"), os.path.join(root, "請求書"); os.makedirs(ld); os.makedirs(idr)
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(["仕入リスト 2026年10月"]); ws.append(HEAD)
    for r in ROWS: ws.append(r)
    wb.save(os.path.join(ld, "仕入リスト.xlsx"))
    src = os.path.join(root, "_src"); os.makedirs(src)
    for f in FILES:
        d = fitz.open(); d.new_page(); d.save(os.path.join(src, f)); d.close()   # 中身は白紙(スキャンと同じ扱い)
    if as_zip:
        zp = os.path.join(root, "inv.zip")
        with zipfile.ZipFile(zp, "w") as z:
            for f in FILES: z.write(os.path.join(src, f), "請求書/" + f)
        assert M.expand_zip(zp, idr) == len(FILES)
    else:
        for f in FILES: shutil.copy(os.path.join(src, f), idr)
    shutil.rmtree(src)

def check(sh):
    by = {r["pay"]: r for r in sh["rows"]}
    st = {k: v["status"] for k, v in by.items()}
    assert st == {"(株)アルファ": "OK", "ベータ電機": "OK", "GAMMA": "OK", "デルタ・ササキ": "OK", "イプシロン": "DIFF", "ゼータ": "DIFF", "イータ": "DIFF", "シータ商会": "NOINV", "通販サイト": "NOINV"}, st
    assert sh["count"] == {"OK": 4, "DIFF": 3, "NOINV": 2}
    assert len(by["ベータ電機"]["inv"]) == 2 and by["ベータ電機"]["inv_total"] == 3300
    assert by["GAMMA"]["inv"][0]["near"] and any("少し違います" in h for h in by["GAMMA"]["hints"])
    assert by["デルタ・ササキ"]["diff"] in (1, -1)
    assert by["イプシロン"]["diff"] == -66000 and any("請求書が、まだ無い" in h and "66,000" in h for h in by["イプシロン"]["hints"]), by["イプシロン"]["hints"]
    assert any("3%" in h for h in by["ゼータ"]["hints"]), by["ゼータ"]["hints"]
    assert any("取消" in h for h in by["イータ"]["hints"]), by["イータ"]["hints"]
    assert [i["name"] for i in sh["orphan"]] == ["オメガ工業"] and sh["unread"] == ["スキャン0001.pdf"]
    assert sh["n_list"] == len(ROWS) and sh["n_inv"] == len(FILES)

try:
    assert M.parse_invoice_name("20261031(株)マシンメンテサービス￥4,955520.pdf")[2] == 4955520   # カンマの打ちもれ
    assert M.parse_invoice_name("南九州福山通運株式会社¥6,710.pdf")[:2] == ("", "南九州福山通運株式会社")
    assert M.key("(株)八幡ねじ") in M.key("八幡ねじﾊﾟｰﾂEX") and M.key("さこ電空工業株") == M.key("さこ電空工業(株)")
    a = os.path.join(tmp, "a"); os.makedirs(a); build(a); check(M.run(a)["sh"])
    # 6) 金額が違う仕入先は、請求書の中身(明細)まで読んで、どの行がずれているかを出す(読み取りは、作りものの行で代用)
    assert M.line_nums("2026/10/13 26553021 売上 水栓 2. 00 2, 800. 00 5, 600 559-1552232") == [2.0, 2800.0, 5600.0]
    assert M.line_amount([2.0, 2800.0, 5600.0]) == 5600 and M.line_amount([520.0, 520.0]) == 520 and M.line_amount([1.0, 99000.0]) is None
    LINES = {"イプシロン": ["部品 1 式 40,000 40,000", "合計 44,000"],                          # 60,000 の作業費が、請求書に無い
             "ゼータ": ["部品 1 式 100000 10%", "値引き3% 1 式 -3000 10%", "売上合計 106700"],       # 値引きが、仕入リストに無い
             "イータ": ["部品 2 25,000 50,000", "取消 1 -8,000 -8,000", "TEL 0995-55-1701 FAX 0995-55-1702"]}   # 取消が、仕入リストに1回 多い
    rd = lambda p: (next(v for k, v in LINES.items() if k in os.path.basename(p)), [])
    by = {r["pay"]: r for r in M.run(a, reader=rd)["sh"]["rows"]}
    e = by["イプシロン"]["detail"]; assert e["verdict"] == "full" and [x["net"] for x in e["only_list"]] == [60000] and not e["only_inv"], e
    z = by["ゼータ"]["detail"]; assert z["verdict"] == "full" and [x["a"] for x in z["only_inv"]] == [-3000] and not z["only_list"], z
    t = by["イータ"]["detail"]; assert t["verdict"] == "full" and [x["net"] for x in t["only_list"]] == [-8000] and not t["only_inv"], t
    assert by["イプシロン"]["inv"][0]["dat"]["check"] == "ok" and e["verified"]   # 明細1行(数量×単価=金額)の合計が、請求書の税抜と合う → 検算OK
    # 7) 土台: 請求書をデータ化して、検算する(金額の列を、合計の検算で見つける)。位置つきの行(スキャンの読み取りと同じ形)
    def ln(text, page=0):   # 空白区切りの文字に、位置を付ける(金額は、右端 900 にそろえる)
        ws = text.split(); toks = [(w, 100 + 80 * k, 100 + 80 * k + 8 * len(w)) for k, w in enumerate(ws[:-1])] + [(ws[-1], 900 - 8 * len(ws[-1]), 900)]
        return {"text": text, "toks": toks, "page": page}
    INV = [ln("請求書 No.123"), ln("前回請求額 入金額 今回請求額 5,000 5,000 110,000"), ln("10/01 ボルト 10 100 1,000"), ln("10/02 ナット 5 200 1,000"), ln("小計 2,000"),
           ln("10/05 作業費 一式 58,000", 1), ln("10/09 部品A 2 20,000 40,000", 1), ln("小計 98,000", 1), ln("税抜合計 100,000", 1), ln("消費税 10,000", 1), ln("合計 110,000", 1)]
    dz = M.datify(INV, 110000); assert dz["check"] == "ok" and dz["target"] == 100000 and [x["a"] for x in dz["rows"]] == [1000, 1000, 58000, 40000], dz
    assert M.datify(INV, None)["amt"] == 110000   # ファイル名に金額が無くても、税抜+消費税=税込 から、合計を読む
    bad = [l for l in INV if "ナット" not in l["text"]]; assert M.datify(bad, 110000)["check"] == "ng"   # 1行 読みもれたら、検算で落ちる(黙って合格にしない)
    # 検算が通ったデータどうしの照合: 分け方の違い(請求書の1行=仕入リストの2行)は一致・無い行は出す
    LR = [{"d": "", "m": "", "n": "", "q": 1, "p": 0, "net": v, "g": round(v * 1.1), "c": ""} for v in (1000, 1000, 58000, 15000, 25000, 7777)]
    dd = M.detail(LR, [], (), 110000, inv_rows=dz["rows"]); assert [x["net"] for x in dd["only_list"]] == [7777] and not dd["only_inv"] and dd["n_grouped"] == 1, dd
    # 流れ全体: 位置つきで読めた請求書は『検算OK』になり、行まで照合される
    rd2 = lambda p: ([ln("部品 1 10,000 10,000"), ln("部品 1 20,000 20,000"), ln("税抜合計 30,000"), ln("消費税 3,000"), ln("合計 33,000")] if "アルファ" in os.path.basename(p) else [], [])
    al = {r["pay"]: r for r in M.run(a, reader=rd2)["sh"]["rows"]}["(株)アルファ"]
    assert al["inv"][0]["dat"]["check"] == "ok" and al["detail"]["verified"] and al["detail"]["verdict"] == "all", al
    b = os.path.join(tmp, "b"); os.makedirs(b); build(b, as_zip=True); check(M.run(b, reader=None)["sh"])
    # 8) 仕入リストを PDF で入れても、同じ結果(PDF → 表にする → 行ごとの検算 → 同じ手順で照合)
    import gen_sh_pdf as G
    c = os.path.join(tmp, "c"); os.makedirs(c); build(c); os.remove(os.path.join(c, "仕入リスト", "仕入リスト.xlsx"))
    PR = [[r[2], r[0], r[1], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10]] for r in ROWS]   # gen_sh_pdf の列の並びへ
    G.make(os.path.join(c, "仕入リスト", "仕入リスト.pdf"), PR, per_page=6)                         # 3ページに分かれる(見出しが、ページごとに出る)
    oc = M.run(c, reader=M.default_reader); check(oc["sh"])
    assert any(w.startswith("「仕入リスト.pdf」: ✅") and f"{len(ROWS)}行" in w for w in oc["warnings"]), oc["warnings"]
    # 読み違い(税込の数が1つ違う)は、行ごとの検算で、見つかる
    PR2 = [list(r) for r in PR]; PR2[0][9] += 300
    G.make(os.path.join(c, "仕入リスト", "仕入リスト.pdf"), PR2, per_page=6)
    assert any("検算(税抜+消費税=税込)が合いません" in w for w in M.run(c, reader=None)["warnings"])
    # 9) 途中経過を覚える(keep): 後から届いた請求書だけ読む・前回との違いを出す / ほかの月の日付の請求書は使わない(外したものは見せる)
    assert M.list_month([{"date": "2026-10-05"}, {"date": "2026-10-31"}, {"date": "2026-1"}]) == "2026-10"   # 途中で切れた日付からは、月を決めない
    assert M.inv_month_ok("20261031A￥1.pdf", "2026-10") and M.inv_month_ok("20260930MK電装￥26,125(10月).pdf", "2026-10") and not M.inv_month_ok("20260915A￥1.pdf", "2026-10") and M.inv_month_ok("名前だけ￥5.pdf", "2026-10")
    k = os.path.join(tmp, "keep_sh", "slot1"); os.makedirs(os.path.dirname(k)); build(k)
    late = ["20261031イプシロン￥44,000.pdf", "20261031ゼータ￥106,700.pdf"]; hold = os.path.join(tmp, "hold"); os.makedirs(hold)
    for f in late: shutil.move(os.path.join(k, "請求書", f), hold)
    shutil.copy(os.path.join(k, "請求書", "20261031(株)アルファ￥33,000.pdf"), os.path.join(k, "請求書", "20260915(株)アルファ￥777.pdf"))   # 先月の日付のもの
    calls = []
    import mc_core as C0
    real = C0.read_many
    def spy(jobs, *a, **kw): calls.append(len(jobs)); return real(jobs, *a, **kw)
    C0.read_many = spy
    try:
        s1 = M.run(k, keep=True)["sh"]
        assert s1["month"] == "2026-10" and s1["other_month"] == ["20260915(株)アルファ￥777.pdf"] and s1["count"]["NOINV"] == 4 and s1["n_cached"] == 0 and not s1["last_at"], s1["count"]
        for f in late: shutil.move(os.path.join(hold, f), os.path.join(k, "請求書"))
        s2 = M.run(k, keep=True)["sh"]
        assert s2["count"] == {"OK": 4, "DIFF": 3, "NOINV": 2} and sorted(s2["new_inv"]) == sorted(late) and s2["last_at"], (s2["count"], s2["new_inv"])
        assert {(c["pay"], c["from"], c["to"]) for c in s2["changes"]} == {("イプシロン", "NOINV", "DIFF"), ("ゼータ", "NOINV", "DIFF")}, s2["changes"]
        assert calls[-1] == 2 and s2["n_cached"] == s2["n_inv"] - 2, (calls, s2["n_cached"])   # 読んだのは、後から足した2枚だけ
        s3 = M.run(k, keep=True, all_months=True)["sh"]; assert not s3["other_month"] and {r["pay"]: r["status"] for r in s3["rows"]}["(株)アルファ"] == "DIFF"   # 全部の月を使うと、先月の分が足されて、合わなくなる
    finally:
        C0.read_many = real
    # 10) Excel で保存・「確認した」を覚える
    import server as S0
    S0.desktop_dir = lambda: tmp
    xp = S0.save_xlsx_to_desktop(json.dumps({"name": "試験", "sheets": [{"title": "結果/一覧", "rows": [["仕入先", "金額", "メモ"], ["アルファ", 33000, "=1+1"], ["ベータ", -5, "-5"]]}]}).encode("utf-8"))
    wsx = openpyxl.load_workbook(xp).worksheets[0]
    assert wsx.title == "結果_一覧" and wsx["B2"].value == 33000 and wsx["C2"].value == "'=1+1" and wsx["C3"].value == "-5" and wsx["A1"].font.bold, [c.value for c in wsx[2]]
    S0.DONEF = os.path.join(tmp, "done.json")
    S0.done_set(["sh|2026-10|アルファ|OK|0", "qo|a|b|DIFF|X|y"], True); S0.done_set(["qo|a|b|DIFF|X|y"], False)
    assert list(S0.done_load()) == ["sh|2026-10|アルファ|OK|0"]
    assert S0.slot_dir(1, "請求書").endswith(os.path.join("keep_sh", "slot1", "請求書")) and "keep_sh" not in S0.slot_dir(1, "見積")   # 残すのは、このタブの書類だけ
    # サーバーを通した形(画面に渡す形)
    import mc_core as C, server as S
    v = C.run_vendor(a, name="今月分", mode="sh"); res = S.serialize([v]); json.dumps(res)
    assert res["vendors"][0]["count"] == {"OK": 4, "DIFF": 3, "NOINV": 2} and res["vendors"][0]["sh"]["rows"]
    print("SH MATCH TEST OK")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
