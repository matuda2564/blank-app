# -*- coding: utf-8 -*-
"""見積の依頼先の提案(irai.py)の試験。データは全部 作り物(会社名・型式は架空)"""
import os, sys, csv, tempfile, zipfile, shutil
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import irai as I

HIST = [
    ["受注No", "受注日", "得意先", "型番", "品名", "受注数", "ﾒｰｶｰ", "仕入先名", "仕入単価"],
    ["1001", "2026/11/20", "テスト工業", "AB1200-5LZ-01", "電磁弁", "2", "アルファ電機", "(株)北商事", "5000"],
    ["1002", "2026/10/02", "テスト工業", "AB1200-5LZ-01", "電磁弁", "1", "アルファ電機", "(株)北商事", "5100"],
    ["1003", "2025/01/15", "テスト工業", "AB1200-5LZ-01", "電磁弁", "1", "アルファ電機", "南産業株式会社", "4800"],
    ["1004", "2026/09/01", "サンプル製作所", "AB1200-6MZ-02", "電磁弁", "3", "アルファ電機", "南産業株式会社", ""],
    ["1005", "2026/08/11", "サンプル製作所", "XK-T10 2P 2.2KW", "電磁接触器", "1", "ベータ電工", "東テック", "12000"],
    ["1006", "2026/07/07", "サンプル製作所", "QQ-900", "センサ", "5", "アルファ電機", "西電材", "800"],
    ["1007", "2026/07/08", "サンプル製作所", "", "空行", "5", "", "", ""],
]
REQ = [
    ["No", "メーカー", "型式", "品名", "数量"],
    ["1", "アルファ電機", "AB1200-5LZ-01", "電磁弁", "2"],      # 同じ型式 → 北商事が先(回数・直近)
    ["2", "", "AB1200-7NZ-03", "電磁弁", "1"],                   # 似た型式(頭 AB1200)
    ["3", "ベータ電工", "XK-T10 2.2KW 2P", "電磁接触器", "1"],  # 書き方違いの同じ型式
    ["4", "アルファ電機", "ZZ-1", "部品", "1"],                  # 同じメーカー
    ["5", "ガンマ", "NEW-0001", "新品", "1"],                    # 履歴なし
]


def wcsv(path, rows, enc="cp932"):
    with open(path, "w", newline="", encoding=enc) as f: csv.writer(f).writerows(rows)


def main():
    td = tempfile.mkdtemp()
    try:
        h = os.path.join(td, "受注検索.csv"); wcsv(h, HIST)
        z = os.path.join(td, "受注検索.zip")
        with zipfile.ZipFile(z, "w") as zf: zf.write(h, "受注検索_2026.csv")
        q = os.path.join(td, "見積依頼.csv"); wcsv(q, REQ, "utf-8-sig")
        for src in (h, z):
            out = I.run([src], [q], today="2026-12-09")
            assert out["hist"]["rows"] == 6, out["hist"]
            it = out["files"][0]["items"]
            assert [x["label"] for x in it] == ["同じ型式", "似た型式", "同じ型式", "同じメーカー", "初めての品目"], [x["label"] for x in it]
            assert it[0]["cands"][0]["sup"] == "(株)北商事" and it[0]["cands"][0]["n"] == 2, it[0]["cands"]
            assert it[0]["cands"][1]["sup"] == "南産業株式会社", it[0]["cands"]
            assert it[0]["cands"][0]["last_cost"] == 5000, it[0]["cands"][0]
            assert {c["sup"] for c in it[1]["cands"]} == {"(株)北商事", "南産業株式会社"}, it[1]["cands"]
            assert it[1]["maker_guess"] == "アルファ電機", it[1]
            assert it[2]["cands"][0]["sup"] == "東テック", it[2]
            assert {c["sup"] for c in it[3]["cands"]} >= {"西電材"}, it[3]
            assert it[4]["cands"] == [], it[4]
        out = I.run([h, z], [q], today="2026-12-09")      # 同じ記録を2回入れても、二重に数えない
        assert out["hist"]["rows"] == 6, out["hist"]
        # 受注検索には仕入先CD しか無い → 受注No が同じ『受注残の一覧』(仕入先名つき)から、名前を付ける
        I.SUPMAP.clear()
        hc = os.path.join(td, "cd.csv")
        wcsv(hc, [["受注No", "入力日", "型番", "ﾒｰｶｰ", "仕入先CD", "進捗", "受注単価", "粗利金額", "受注数"],
                  ["2001", "2026/11/01", "AB1200-5LZ-01", "アルファ電機", "12", "出荷済", "6000", "2000", "2"],
                  ["2002", "2026/11/02", "AB1200-5LZ-01", "アルファ電機", "12", "出荷済", "6000", "1000", "1"],
                  ["2003", "2026/11/03", "AB1200-5LZ-01", "アルファ電機", "34", "削除", "6000", "1000", "1"],
                  ["2004", "2026/10/03", "AB1200-5LZ-01", "アルファ電機", "56", "出荷済", "6000", "1000", "1"]])
        nl = os.path.join(td, "nr.csv")
        wcsv(nl, [["受注No", "型番", "発注回答", "仕入先名", "受注数"], ["2001", "AB1200-5LZ-01", "", "甲商事", "2"]])
        out = I.run([hc], [q], today="2026-12-09", name_lists=[nl])
        c0 = out["files"][0]["items"][0]["cands"]
        assert out["hist"]["rows"] == 3, out["hist"]                          # 削除の行は数えない
        assert c0[0]["sup"] == "甲商事" and c0[0]["n"] == 2, c0                # CD 12 に名前が付く
        assert c0[0]["last_cost"] == 5000 and c0[1]["sup"] == "#56", c0        # 仕入単価 = 受注単価 − 粗利 ÷ 数量 / 名前の分からない先は #CD
        # 見出しの無い文章(メールの本文を貼り付けた形)・京セラの見積依頼(TSV)・zip に入れた依頼
        I.SUPMAP.clear()
        tx = os.path.join(td, "paste.txt")
        open(tx, "w", encoding="utf-8").write("お世話になります。下記のお見積りをお願いします。\n1. 電磁弁 AB1200-5LZ-01 2個\n2) XK-T10 電磁接触器 ×3\nTEL 03-0000-0000\n〒000-0000 テスト県\n")
        ky = os.path.join(td, "kyo.tsv")
        open(ky, "w", encoding="utf-8").write("見積依頼番号\t依頼日\t品名\t希望納期\n10000000011\t2026/12/01\tAB1200-5LZ-01 電磁弁\t2026/12/20\n10000000012\t2026/12/01\tQQ-900 センサ アルファ電機\t2026/12/25\n")
        zq = os.path.join(td, "irai.zip")
        with zipfile.ZipFile(zq, "w") as zf: zf.write(tx, "paste.txt"); zf.write(ky, "kyo.tsv")
        out = I.run([h], [zq], today="2026-12-09")
        fs = {f["file"]: f for f in out["files"]}
        assert set(fs) == {"paste.txt", "kyo.tsv"}, list(fs)
        p_ = fs["paste.txt"]["items"]
        assert [(x["model"], x["qty"]) for x in p_] == [("AB1200-5LZ-01", 2), ("XK-T10", 3)], p_
        assert p_[0]["name"] == "電磁弁" and p_[0]["label"] == "同じ型式" and p_[1]["cands"][0]["sup"] == "東テック", p_
        k_ = fs["kyo.tsv"]["items"]
        assert [(x["kno"], x["model"], x["want"]) for x in k_] == [("10000000011", "AB1200-5LZ-01", "2026/12/20"), ("10000000012", "QQ-900", "2026/12/25")], k_
        assert k_[1]["maker"] == "アルファ電機" and k_[1]["cands"][0]["sup"] == "西電材", k_[1]
        # 1文字違い・読み違い・型番の無い品目
        I.SUPMAP.clear()
        q2 = os.path.join(td, "q2.csv")
        wcsv(q2, [["型式", "品名", "数量"], ["AB12OO-5LZ-O1", "電磁弁", "1"], ["AV1200-5LZ-01", "電磁弁", "1"], ["", "電磁接触器", "1"], ["ZZZZ-9999", "", "1"]], "utf-8-sig")
        it = I.run([h], [q2], today="2026-12-09")["files"][0]["items"]
        assert [x["label"] for x in it][:2] == ["初めての品目", "初めての品目"], it[:2]          # 文字で打たれた型式では、1文字違いを同じ品物とみなさない
        H = I.History(I.read_history([h])[0], today="2026-12-09")
        it = [dict(r, **H.suggest(r["model"], "", r["name"], True)) for r in I.read_request(q2)[0][:2]] + it[2:]   # 画像から読んだ型式なら、読み違い・1文字違いを候補にする
        assert [x["label"] for x in it] == ["似た型式", "似た型式", "同じ品名", "初めての品目"], [(x["label"], x.get("note")) for x in it]
        assert "読み違い" in it[0]["note"] and "1文字" in it[1]["note"] and it[0]["via"] == ["AB1200-5LZ-01"], it[:2]
        assert it[2]["cands"][0]["sup"] == "東テック", it[2]
        # 発注の記録の帳面(4つの枠で1つ): 入れた記録は帳面に足して消す / 同じ記録は二重に足さない / 毎週の分を足すと、増えた分が分かる
        I.SUPMAP.clear()
        base = os.path.join(td, "keep_ir"); s1, s2 = os.path.join(base, "slot1"), os.path.join(base, "slot2")
        I.REQ_ROOT = os.path.join(td, "work")
        for d in (os.path.join(s1, "発注の記録"), os.path.join(I.REQ_ROOT, "slot1", "見積依頼"), os.path.join(I.REQ_ROOT, "slot2", "見積依頼")): os.makedirs(d)
        shutil.copy(h, os.path.join(s1, "発注の記録")); shutil.copy(q, os.path.join(I.REQ_ROOT, "slot1", "見積依頼")); shutil.copy(q, os.path.join(I.REQ_ROOT, "slot2", "見積依頼"))
        o1 = I.run_dir(s1, today="2026-12-09")["ir"]
        assert o1["merged"]["added"] == 6 and o1["store"]["rows"] == 6 and not os.listdir(os.path.join(s1, "発注の記録")), o1["merged"]   # 足したら、元のファイルは消える
        shutil.copy(h, os.path.join(s1, "発注の記録"))
        o1 = I.run_dir(s1, today="2026-12-09")["ir"]
        assert o1["merged"]["added"] == 0 and o1["merged"]["dup"] == 6 and o1["store"]["rows"] == 6, o1["merged"]                       # 同じものを入れ直しても増えない
        wk = os.path.join(s1, "発注の記録", "week.csv")
        wcsv(wk, [HIST[0], ["2001", "2026/12/08", "サンプル製作所", "NEW-0001", "新品", "1", "ガンマ", "新顔商会", "900"]])
        o1 = I.run_dir(s1, today="2026-12-09")["ir"]
        assert o1["merged"]["added"] == 1 and o1["merged"]["new_sups"] == ["新顔商会"] and o1["merged"]["n_new_models"] == 1, o1["merged"]
        assert o1["files"][0]["items"][4]["cands"][0]["sup"] == "新顔商会", o1["files"][0]["items"][4]                              # 初めてだった品目が、次から分かる
        o2 = I.run_dir(s2, today="2026-12-09")
        assert o2["ir"]["hist"]["rows"] == 7 and not o2["warnings"], o2["warnings"]                                                      # 2つ目の枠も、同じ帳面を使う
        # 人が選んだ依頼先を覚える(型式ごと)
        assert I.save_pick(s1, "AB1200-5LZ-01", "", ["西電材", "南産業株式会社"])
        o1 = I.run_dir(s1, today="2026-12-09")["ir"]["files"][0]["items"]
        assert o1[0]["picked"] == ["西電材", "南産業株式会社"] and "picked" not in o1[1], o1[0]
        assert I.save_pick(s1, "AB1200-5LZ-01", "", [])                                                                                 # 空にすると忘れる
        assert "picked" not in I.run_dir(s1, today="2026-12-09")["ir"]["files"][0]["items"][0]
        I.clear_store(base)                                                                                                              # 全部消す
        assert I.store_info(base)["rows"] == 0 and not os.path.exists(os.path.join(s1, "_picks.json"))
        # 中身が多すぎる zip は、上限までで止める
        I.ZIP_MAX_FILES = 3
        zb = os.path.join(td, "many.zip")
        with zipfile.ZipFile(zb, "w") as zf:
            for n in range(10): zf.writestr(f"a{n}.csv", "型番,仕入先名\nX-1,甲\n")
        fs, tm = I._expand([zb]); assert len(fs) == 3, fs
        for t in tm: shutil.rmtree(t)
        I.ZIP_MAX_FILES = 2000
        # 点検(2026-12-09)で見つかった穴の試験: 数字だけの長い行 / とても長い型式 / 長い名前の zip の中身 / 一部しか読めない記録は消さない / 帳面の形が違う
        import time as _t
        t0 = _t.time(); I.lines_to_items(["ABC123 " + "1" * 50000]); assert _t.time() - t0 < 2, _t.time() - t0
        H2 = I.History([dict(no="", cd="", sup="甲", model="A1" * 5000, mmodel="", name="", maker="", date="", qty=None, cost=None)], today="2026-12-09")
        t0 = _t.time(); H2.suggest("B2" * 20000, "", "", True); H2.suggest("AB1200-5LZ-0Q", "", "", True); assert _t.time() - t0 < 2
        zl = os.path.join(td, "long.zip")
        with zipfile.ZipFile(zl, "w") as zf: zf.writestr("x" * 300 + ".csv", "型番,仕入先名\nX-1,甲\n")
        fs, tm = I._expand([zl]); assert len(fs) == 1 and len(os.path.basename(fs[0])) < 100, fs
        for t in tm: shutil.rmtree(t)
        base3 = os.path.join(td, "keep3"); s3 = os.path.join(base3, "slot1"); os.makedirs(os.path.join(s3, "発注の記録"))
        shutil.copy(h, os.path.join(s3, "発注の記録")); bad = os.path.join(s3, "発注の記録", "bad.csv"); wcsv(bad, [["foo", "bar"], ["1", "2"]])
        o3 = I.run_dir(s3, today="2026-12-09")
        assert sorted(os.listdir(os.path.join(s3, "発注の記録"))) == ["bad.csv"] and any("bad.csv" in w for w in o3["warnings"]), (os.listdir(os.path.join(s3, "発注の記録")), o3["warnings"])
        import gzip
        with gzip.open(os.path.join(base3, "_store", "hist.csv.gz"), "wt", encoding="utf-8") as f: f.write("a,b\n1,2\n")
        o3 = I.run_dir(s3, today="2026-12-09")
        assert any("形が違う" in w for w in o3["warnings"]) and any(x.startswith("hist.csv.gz.bak_") for x in os.listdir(os.path.join(base3, "_store"))), o3["warnings"]
        # 確かめ役(2026-12-09)の指摘: 仕入先の一覧だけを入れても名前が残る / 途中で文字化けする CSV は消さない / 壊れた帳面は退ける
        I.SUPMAP.clear(); base4 = os.path.join(td, "keep4"); s4 = os.path.join(base4, "slot1"); os.makedirs(os.path.join(s4, "発注の記録"))
        c4 = os.path.join(s4, "発注の記録", "cd.csv"); wcsv(c4, [["受注No", "型番", "仕入先CD"], ["3001", "AB1200-5LZ-01", "77"]])
        I.run_dir(s4, today="2026-12-09")
        m4 = os.path.join(s4, "発注の記録", "master.csv"); wcsv(m4, [["仕入先CD", "仕入先名"], ["77", "乙商会"]])
        I.run_dir(s4, today="2026-12-09"); I.SUPMAP.clear()
        assert I.load_store(base4)[0]["sup"] == "乙商会" and not os.path.exists(m4), I.load_store(base4)
        mix = os.path.join(s4, "発注の記録", "mix.csv")
        with open(mix, "wb") as f:
            f.write(("受注No,型番,仕入先名\n" + "".join(f"{4000+n},M-{n},甲\n" for n in range(60000))).encode("utf-8") + "9999,Z-1,丙\n".encode("cp932"))
        o4 = I.run_dir(s4, today="2026-12-09")
        assert os.path.exists(mix) and any("mix.csv" in w for w in o4["warnings"]), o4["warnings"]
        with open(os.path.join(base4, "_store", "hist.csv.gz"), "wb") as f: f.write(b"\x1f\x8b\x08broken")
        o4 = I.run_dir(s4, today="2026-12-09")
        assert any("形が違う" in w for w in o4["warnings"]), o4["warnings"]
        # 『納期回答』のタブの回答ファイルの名前から、仕入先CD に名前を付ける(中の注番 → 受注No → CD)。一度読んだファイルは読み直さない
        I.SUPMAP.clear(); I.SUPGUESS.clear(); root5 = os.path.join(td, "w5"); s5 = os.path.join(root5, "keep_ir", "slot1"); a5 = os.path.join(root5, "keep_nr", "slot1", "納期回答")
        os.makedirs(os.path.join(s5, "発注の記録")); os.makedirs(a5)
        wcsv(os.path.join(s5, "発注の記録", "rec.csv"), [["受注No", "型番", "仕入先CD"], ["2001001", "AB1200-5LZ-01", "88"], ["2001002", "QQ-900", "88"], ["2001003", "XK-T10", "99"]])
        assert I.name_from_file("26.12.01丁商事納期回答テスト支店.pdf") == "丁商事" and I.name_from_file("20261203.csv") == ""
        wcsv(os.path.join(a5, "丁商事納期.csv"), [["客先注番", "型番", "受注数", "回答"], ["551-2001001", "AB1200-5LZ-01", "1", "2026/12/20"], ["551-2001002", "QQ-900", "1", "2026/12/21"]])
        o5 = I.run_dir(s5, today="2026-12-09")["ir"]
        assert I.SUPMAP.get("88") == "丁商事" and "99" not in I.SUPMAP and any("回答ファイルの名前" in n for n in o5["hist"]["notes"]), (I.SUPMAP, o5["hist"]["notes"])
        assert "丁商事" in o5["sup_names"], o5["sup_names"]
        o5 = I.run_dir(s5, today="2026-12-09")["ir"]
        assert not any("回答ファイルの名前" in n for n in o5["hist"]["notes"])          # 2回目は読み直さない(覚えている)
        wcsv(os.path.join(s5, "発注の記録", "named.csv"), [["受注No", "型番", "仕入先名", "仕入先CD"], ["2001009", "QQ-900", "丁商事株式会社", "88"]])
        I.run_dir(s5, today="2026-12-09"); I.SUPMAP.clear(); I.SUPGUESS.clear(); I.load_store(os.path.join(root5, "keep_ir"))
        assert I.SUPMAP["88"] == "丁商事株式会社" and "88" not in I.SUPGUESS, I.SUPMAP      # 受注検索の『仕入先名』の列が、ファイル名から推し量った名前より優先
        # 人が仕入先CD に名前を付ける画面: 一覧(多い順)と、名前を覚える・消す
        cl = I.cd_list(os.path.join(root5, "keep_ir"), today="2026-12-09")
        assert [a["cd"] for a in cl["cds"]] == ["88", "99"] and cl["cds"][0]["name"] == "丁商事株式会社" and cl["named"] == 1, cl
        I.set_names(os.path.join(root5, "keep_ir"), [["99", "戊電機"], ["88", ""]]); I.SUPMAP.clear()
        cl = I.cd_list(os.path.join(root5, "keep_ir"), today="2026-12-09")
        assert {a["cd"]: a["name"] for a in cl["cds"]} == {"88": "", "99": "戊電機"}, cl
        # 点検(2026-12-09・2回目)の指摘: 名前を消すと番号に戻る(帳面に焼き付けない)/ 一時的に開けないだけでは帳面を退けない / ファイル名の採り方
        I.set_names(os.path.join(root5, "keep_ir"), [["99", ""]]); I.SUPMAP.clear(); I.SUPGUESS.clear()
        wcsv(os.path.join(s5, "発注の記録", "w2.csv"), [["受注No", "型番", "仕入先CD"], ["2001010", "ZZ-2", "99"]])
        I.run_dir(s5, today="2026-12-09")
        I.set_names(os.path.join(root5, "keep_ir"), [["88", "己工業"]]); I.SUPMAP.clear(); I.SUPGUESS.clear()
        st5 = I.load_store(os.path.join(root5, "keep_ir"))
        assert {r["sup"] for r in st5 if r["cd"] == "88"} == {"己工業"} and {r["sup"] for r in st5 if r["cd"] == "99"} == {"#99"}, {(r["cd"], r["sup"]) for r in st5}
        I.set_names(os.path.join(root5, "keep_ir"), [["88", ""]]); I.SUPMAP.clear()
        assert {r["sup"] for r in I.load_store(os.path.join(root5, "keep_ir")) if r["cd"] == "88"} == {"#88"}
        import gzip as _gz
        _orig = _gz.open
        def _deny(*a, **k): raise PermissionError("locked")
        _gz.open = _deny
        try:
            try: I.load_store(os.path.join(root5, "keep_ir")); assert False
            except I.StoreError as e: assert "開けませんでした" in str(e)
        finally: _gz.open = _orig
        assert os.path.exists(os.path.join(root5, "keep_ir", "_store", "hist.csv.gz"))                     # 退けていない
        for fn, ok in (("scan20261201.pdf", ""), ("IMG_0042.jpg", ""), ("返信.pdf", ""), ("丁商事(株納期回答.pdf", "丁商事"), ("=A1+丁商事納期回答.pdf", "A1+丁商事"), ("丁商事\u200b納期回答.pdf", "丁商事"), ("\u202e丁商事納期.pdf", "丁商事")):
            assert I.name_from_file(fn) == ok, (fn, I.name_from_file(fn))
        # 確かめ役(2026-12-10)の指摘: 名前の控えが読めないときは、書き込まない(名前を消さない)/ 見えない文字 / 1行だけ当たる回答 / 『(株)』
        k5 = os.path.join(root5, "keep_ir"); I.set_names(k5, [["88", "庚電機"]]); I.SUPMAP.clear(); I.SUPGUESS.clear()
        _open = open
        import builtins
        def _deny(f, *a, **k):
            if str(f).endswith("meta.json"): raise PermissionError("locked")
            return _open(f, *a, **k)
        wcsv(os.path.join(s5, "発注の記録", "w3.csv"), [["受注No", "型番", "仕入先CD"], ["2001011", "ZZ-3", "88"]])
        builtins.open = _deny
        try: o5 = I.run_dir(s5, today="2026-12-09")
        finally: builtins.open = _open
        assert any("名前の控え" in w for w in o5["warnings"]) and os.path.exists(os.path.join(s5, "発注の記録", "w3.csv")), o5["warnings"]
        I.SUPMAP.clear(); I.load_store(k5); assert I.SUPMAP.get("88") == "庚電機", I.SUPMAP        # 名前は消えていない
        for fn, ok in (("丁商事\xad納期回答.pdf", "丁商事"), ("丁商事\u3164納期回答.pdf", "丁商事"), ("丁商事\U000e0041納期.pdf", "丁商事"), ("(株)丁商事納期回答.pdf", "(株)丁商事"), ("(12.1)丁商事納期回答.pdf", "丁商事")):
            assert I.name_from_file(fn) == ok, (fn, I.name_from_file(fn))
        assert I.name_from_file("(株)納期回答.pdf") == "" and I.name_from_file("株式会社納期.pdf") == ""
        print("irai_test OK")
    finally: shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__": main()
