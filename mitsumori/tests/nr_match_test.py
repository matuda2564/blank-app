# -*- coding: utf-8 -*-
"""納期回答(毎日)の試験。作りものの受注一覧(CSV)と、作りものの仕入先の回答(Excel・CSV)で確かめる。
 1) 注番の書き方(範囲『551-1000001~03』・ほかの拠点の分)と、型式の書き方の違いを越えて、結ぶ
 2) 回答の日付の書き方(2026/12/4・261210・2612ﾏﾂ・未定)を読む
 3) 新しい回答 / 回答が変わった / まだ無い / 希望日に間に合わない が、分かれて出る
 4) 2回目に回答を足すと、前回から変わったところに印がつく / 一覧から消えた注文(売上済み)が出る
使い方: python nr_match_test.py"""
import os, sys, tempfile, shutil, csv, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
tmp = tempfile.mkdtemp(); os.environ["MC_WORK"] = os.path.join(tmp, "w")
import openpyxl, nr_match as M

ok = True
def chk(name, cond, extra=""):
    global ok
    print(("OK  " if cond else "NG  ") + name + (f"  {extra}" if extra and not cond else ""))
    if not cond: ok = False

# ---- 部品 ----
chk("注番: 範囲", M.order_nos("551-1000001~03") == ("551", ["1000001", "1000002", "1000003"]), M.order_nos("551-1000001~03"))
chk("注番: 並べ書き", M.order_nos("551-1000001,05") == ("551", ["1000001", "1000005"]))
chk("注番: 1件", M.order_nos("551-1000009") == ("551", ["1000009"]))
chk("注番: 読めない", M.order_nos("ABC") == (None, []))
chk("日付: 2026/12/4", M.parse_date("2026/12/4")[0] == "2026-12-04")
chk("日付: 261210", M.parse_date("261210")[0] == "2026-12-10")
chk("日付: 2612ﾏﾂ", M.parse_date("2612ﾏﾂ")[0] == "2026-12-31")
chk("日付: 未定", M.parse_date("未定")[0] == "")
chk("型式: 省略した書き方", M.msim("MSO-T10 2P 2.2KW AC200V", "MSO-T10 2.2 200V") >= 0.6, M.msim("MSO-T10 2P 2.2KW AC200V", "MSO-T10 2.2 200V"))
chk("型式: 別もの", M.msim("CP30-BA 2P 1-S 5A", "NV30-FA 3P 30A") < 0.6)

# ---- ひと通り ----
HEAD = ["受注No", "営業担当CD", "得意先", "型番", "品名", "受注数", "仕入先名", "発注回答", "受注納期", "発注納期", "客先注番", "納品書宛先", "納品書型番"]
def O(no, model, qty, sup, ans, want): return [no, "551", "テスト工業", model, "部品", qty, sup, ans, want, "", "C-" + no, "", ""]
ORD = [O("1000001", "AB-100 3P 10A", 2, "甲商事", "", "2030/01/20"),                 # 回答が来る(範囲の先頭)
       O("1000002", "AB-200 2P 5A", 1, "甲商事", "2030/02/12", "2030/03/01"),        # 回答が変わる
       O("1000003", "AB-300", 5, "甲商事", "2030/01/15", "2030/01/31"),             # 同じ回答
       O("1000004", "MSO-T10 2P 2.2KW AC200V", 1, "甲商事", "", "2030/01/10"),      # 型式の書き方が違う・希望日に間に合わない
       O("1000005", "ZZ-9", 3, "乙電機", "", "2020/01/10"),                        # 回答なし・希望日を過ぎた
       O("1000006", "QQ-1", 1, "乙電機", "", "2030/05/01"),                        # 『未定』= 回答なし
       O("1000007", "KK-7 100V", 4, "丙産業", "", "2030/04/01")]                   # 2回目に回答が来る

def build(root, orders):
    od, ad = os.path.join(root, "受注一覧"), os.path.join(root, "納期回答"); os.makedirs(od, exist_ok=True); os.makedirs(ad, exist_ok=True)
    with open(os.path.join(od, "受注一覧.csv"), "w", encoding="cp932", newline="") as f:
        w = csv.writer(f); w.writerow(HEAD); [w.writerow(r) for r in orders]
    return ad

root = os.path.join(tmp, "v"); ad = build(root, ORD)
wb = openpyxl.Workbook(); ws = wb.active
ws.append(["伝票NO", "取引先名称", "客先注番", "商品名１", "数量", "納期", "状況", "出荷予定日"])
ws.append(["1", "テスト", "551-1000001~03", "AB-100 3P 10A 100-200V", 2, "", "手配中", "2030/1/18"])
ws.append(["2", "テスト", "551-1000001~03", "AB-200 2P 5A", 1, "", "手配中", "2030/2/9"])
ws.append(["3", "テスト", "551-1000001~03", "AB-300", 5, "", "", "2030/1/15"])
ws.append(["4", "テスト", "551-1000004", "MSO-T10 2.2 200V", 1, "", "", "300212"])
ws.append(["5", "テスト", "551-1000006", "QQ-1", 1, "", "", "未定"])
ws.append(["6", "よその拠点", "559-2000001", "AB-100 3P 10A", 2, "", "", "2030/1/1"])       # ほかの担当 → 外す
ws.append(["7", "テスト", "551-0999999", "OLD-1", 1, "", "", "2029/12/1"])               # 一覧に無い = 売上済み
wb.save(os.path.join(ad, "甲商事.xlsx")); wb.save(os.path.join(tmp, "kou.xlsx"))

r = M.run(root, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("読んだ数", r["n_orders"] == 7 and r["n_answers"] == 7, f'{r["n_orders"]} {r["n_answers"]}')
chk("新しい回答(範囲の注番)", by["1000001"]["status"] == "NEW" and by["1000001"]["a"]["ans"] == "2030-01-18", by["1000001"])
chk("回答が変わった", by["1000002"]["status"] == "CHANGED" and by["1000002"]["a"]["ans"] == "2030-02-09", by["1000002"])
chk("同じ回答", by["1000003"]["status"] == "SAME")
chk("型式の書き方が違っても結ぶ", by["1000004"]["status"] == "NEW" and by["1000004"]["a"]["ans"] == "2030-02-12", by["1000004"])
chk("希望日に間に合わない", "LATE" in by["1000004"]["flags"] and "LATE" not in by["1000001"]["flags"])
chk("回答なし・希望日を過ぎた", by["1000005"]["status"] == "NOANS" and "OVERDUE" in by["1000005"]["flags"])
chk("未定は、回答なし", by["1000006"]["status"] == "NOANS", by["1000006"])
chk("ほかの拠点は外す", r["other"] == 1, r["other"])
chk("一覧に無い注番(売上済み)", len(r["gone"]) == 1, r["gone"])
chk("結べなかった回答は無い", len(r["miss"]) == 0, r["miss"])
chk("1回目は、前回からの印なし", not any("UPDATED" in x["flags"] or "NEWORDER" in x["flags"] for x in r["rows"]))

# ---- 2回目: 回答を足す・注文が1つ消えて、1つ増える ----
time.sleep(1.1)
with open(os.path.join(ad, "丙産業.csv"), "w", encoding="cp932", newline="") as f:
    w = csv.writer(f); w.writerow(["客先注番", "型番", "受注数", "受注回答"]); w.writerow(["551-1000007", "KK-7 100V", 4, "2030/3/20"]); w.writerow(["551-1000001", "AB-100 3P 10A", 2, "2030/1/25"])
build(root, [x for x in ORD if x[0] != "1000003"] + [O("1000008", "NEW-8", 1, "乙電機", "", "2030/06/01")])
r = M.run(root, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("2回目: 新しく来た回答に印", by["1000007"]["status"] == "NEW" and "UPDATED" in by["1000007"]["flags"], by["1000007"])
chk("2回目: あとのファイルの回答を採る・変わった印", by["1000001"]["a"]["ans"] == "2030-01-25" and "UPDATED" in by["1000001"]["flags"], by["1000001"])
chk("2回目: 変わっていないものは印なし", "UPDATED" not in by["1000002"]["flags"], by["1000002"]["flags"])
chk("2回目: 新しい注文", "NEWORDER" in by["1000008"]["flags"])
chk("2回目: 消えた注文(売上済み)", [x["no"] for x in r["done_since"]] == ["1000003"], r["done_since"])

# ---- 3回目: 何も変わらなくても、『確認した』を押すまで赤枠は残る。押したら消える ----
r = M.run(root, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("3回目: 確認するまで、印は残る", "UPDATED" in by["1000007"]["flags"] and "UPDATED" in by["1000001"]["flags"])
chk("3回目: 前回の回答を覚えている", by["1000001"]["a"]["prev"] == "2030-01-18", by["1000001"]["a"])
chk("確認した → 帳面に入る", M.ack(root, ["1000007", "1000001"]) == 2)
r = M.run(root, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("4回目: 確認したものは、印が消える", not any("UPDATED" in x["flags"] for x in r["rows"]), [x["no"] for x in r["rows"] if "UPDATED" in x["flags"]])

# ---- 仕入先ごとの棚: 同じ仕入先のファイルは、新しい順に3つだけ残す(4つ目からは古いものが消える)。消しても、中身は帳面が覚えている ----
kou = os.path.join(ad, "甲商事.xlsx")
def kou_file(name, ship):                                                     # 甲商事から、あと3回 届いた(1000001 の回答だけ、毎回 違う)
    w2 = openpyxl.load_workbook(kou); w2.active.cell(2, 8).value = ship; w2.save(os.path.join(ad, name)); w2.close()
kou_file("甲商事20241203.xlsx", "2030/1/23"); kou_file("甲商事20241210.xlsx", "2030/1/24"); kou_file("甲商事20241205.xlsx", "2030/1/22")   # 入れた順は、日付の順ではない
os.rename(kou, os.path.join(ad, "甲商事20241101.xlsx"))
r = M.run(root, "t")["nr"]
chk("同じ仕入先の4つ目のファイルが届いたら、いちばん古いものを消す", r["removed"] == ["甲商事20241101.xlsx"] and len(os.listdir(ad)) == 4, (r["removed"], os.listdir(ad)))
sh = {x["name"]: x for x in r["sups"]}
chk("棚の順番は、入れた順ではなく、ファイル名の日付の順", [g["file"] for g in sh["甲商事"]["gens"]] == ["甲商事20241210.xlsx", "甲商事20241205.xlsx", "甲商事20241203.xlsx"] and sh["甲商事"]["gens"][0]["by"] == "ファイル名の日付" and len(sh["丙産業"]["gens"]) == 1, sh)
chk("いちばん新しい日付のファイルの回答を採る(あとから入れた古いファイルに、負けない)", {x["no"]: x for x in r["rows"]}["1000002"]["a"]["file"] == "甲商事20241210.xlsx", {x["no"]: x for x in r["rows"]}["1000002"]["a"])
shutil.copy(os.path.join(ad, "甲商事20241210.xlsx"), os.path.join(ad, "甲商事20241210(1).xlsx"))          # 同じものを、もう一度 入れてしまった
r = M.run(root, "t")["nr"]
chk("同じ中身のファイルは、1つにまとめる", len(r["dup"]) == 1 and len([f for f in os.listdir(ad) if f.startswith("甲")]) == 3, (r["dup"], os.listdir(ad)))
for f in [f for f in os.listdir(ad) if f.startswith("甲")]: os.remove(os.path.join(ad, f))
t = M.fdate(os.path.join(tmp, "kou.xlsx")); chk("日付: ファイル名に無ければ、Excelの保存日時", t[1] == "Excelの保存日時" and abs(t[0] - time.time()) < 86400, t)
chk("日付: 6けた(261203)", time.strftime("%Y-%m-%d", time.localtime(M.fdate("/x/回答261203.csv")[0])) == "2026-12-03")
chk("日付: 日付でない数字は、採らない", M.fdate("/x/回答551234.csv")[1] == "ファイルの更新日時")
r = M.run(root, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("消したあとも、前に届いた回答が出る", by["1000002"]["status"] == "CHANGED" and by["1000002"]["a"]["ans"] == "2030-02-09" and by["1000002"]["a"]["kept"], by["1000002"])
chk("消したあとも、印は増えない", not any("UPDATED" in x["flags"] for x in r["rows"]), [(x["no"], x["a"]) for x in r["rows"] if "UPDATED" in x["flags"]])
chk("ファイルが入っていない仕入先の棚も、残る", any(x["name"] == "甲商事" and x["absent"] for x in r["sups"]), r["sups"])
import json
sz = os.path.getsize(os.path.join(root, "_last_nr.json")); bk = json.load(open(os.path.join(root, "_last_nr.json"), encoding="utf-8"))
chk("帳面は、いま残っている注文の分だけ", set(bk["book"]) <= set(bk["nos"]) and "1000003" not in bk["book"] and sz < 20000, sz)

# ---- 対応表: 一度結んだ書き方は、注番が無くても結ぶ ----
chk("対応表: 注番で結べた書き方を覚えた", M.mkey("MSO-T10 2P 2.2KW AC200V") in bk["map"].get(M.mkey("MSO-T10 2.2 200V"), []), bk["map"])
root3 = os.path.join(tmp, "v3"); ad3 = build(root3, ORD + [O("1000009", "PUMP-55 TYPE-B", 1, "丁機工", "", "2030/07/01")])
def noban(d, name, when):
    with open(os.path.join(d, name), "w", encoding="cp932", newline="") as f:
        w = csv.writer(f); w.writerow(["型式", "数量", "回答納期"]); w.writerow(["ポンプ55B型", 1, when])
noban(ad3, "丁.csv", "2030/6/1")
r = M.run(root3, "t")["nr"]
chk("対応表: 知らない書き方は、結ばない(捨てずに出す)", len(r["miss"]) == 1)
bk = json.load(open(os.path.join(root3, "_last_nr.json"), encoding="utf-8")); bk["map"][M.mkey("ポンプ55B型")] = [M.mkey("PUMP-55 TYPE-B")]
json.dump(bk, open(os.path.join(root3, "_last_nr.json"), "w", encoding="utf-8"), ensure_ascii=False)
r = M.run(root3, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("対応表: 覚えた書き方は、注番が無くても結ぶ", by["1000009"]["status"] == "NEW" and by["1000009"]["a"]["ans"] == "2030-06-01" and "CHECK" not in by["1000009"]["flags"], by["1000009"])

# ---- 違う会社のファイルを続けて入れても、混ざらない ----
root4 = os.path.join(tmp, "v4"); ad4 = build(root4, ORD)
shutil.copy(os.path.join(tmp, "kou.xlsx"), os.path.join(ad4, "回答0001.xlsx"))          # 名前では分からないファイル(注番から、甲商事と決める)
r = M.run(root4, "t")["nr"]; f = r["files"][0]
chk("ファイルの仕入先を、注番から決める", f["sup"] and f["sup"]["name"] == "甲商事" and f["sup"]["by"] == "注番", f["sup"])
chk("ファイルごとの検算(行数 = 結んだ + ほかの拠点 + 売上済み + 結べず)", f["sum_ok"] and f["stat"] == {"hit": 5, "other": 1, "gone": 1, "miss": 0}, f["stat"])
chk("初めての形のファイルは、知らせる", f["first"] is True)
time.sleep(1.1)
with open(os.path.join(ad4, "乙電機 回答.csv"), "w", encoding="cp932", newline="") as fh:   # 乙電機のファイルに、丙産業の注文と同じ型式が、注番なしで載っている
    w = csv.writer(fh); w.writerow(["型式", "数量", "回答納期"]); w.writerow(["KK-7 100V", 4, "2030/3/5"]); w.writerow(["ZZ-9", 3, "2030/2/2"])
r = M.run(root4, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}; f2 = [x for x in r["files"] if x["file"].startswith("乙")][0]
chk("ファイル名から仕入先を決める", f2["sup"] and f2["sup"]["name"] == "乙電機" and f2["sup"]["by"] == "ファイル名", f2["sup"])
chk("よその仕入先の注文には、結ばない", by["1000007"]["a"] is None and len(r["miss"]) == 1, (by["1000007"]["a"], r["miss"]))
chk("自分の仕入先の注文には、結ぶ", by["1000005"]["status"] == "NEW" and by["1000005"]["a"]["ans"] == "2030-02-02", by["1000005"])
chk("別の会社のファイルを足しても、前の会社の分は『変わった』にならない", [x["no"] for x in r["rows"] if "UPDATED" in x["flags"]] == ["1000005"], [x["no"] for x in r["rows"] if "UPDATED" in x["flags"]])
chk("同じ形の2回目は、知らせない", [x for x in r["files"] if x["file"] == "回答0001.xlsx"][0]["first"] is False)
os.remove(os.path.join(ad4, "回答0001.xlsx"))                                             # 甲商事のファイルを外して、乙電機だけで照合
r = M.run(root4, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("前の会社のファイルを外しても、その回答は残る・『変わった』にならない", by["1000001"]["a"]["ans"] == "2030-01-18" and "UPDATED" not in by["1000001"]["flags"], by["1000001"])

# ---- 同じ仕入先の、前のファイルと今回のファイルを比べる: 消えた行(注文はまだ残っている)を出す ----
root5 = os.path.join(tmp, "v5"); ad5 = build(root5, ORD)
def otsu(name, rows, back):
    q = os.path.join(ad5, name)
    with open(q, "w", encoding="cp932", newline="") as fh:
        w = csv.writer(fh); w.writerow(["客先注番", "型番", "受注数", "受注回答"]); [w.writerow(x) for x in rows]
    t = time.time() - back; os.utime(q, (t, t))
otsu("乙電機1.csv", [["551-1000005", "ZZ-9", 3, "2030/2/2"], ["551-1000006", "QQ-1", 1, "2030/4/1"]], 100)
shutil.copy(os.path.join(tmp, "kou.xlsx"), os.path.join(ad5, "甲.xlsx"))
r = M.run(root5, "t")["nr"]; sh = {x["name"]: x for x in r["sups"]}
chk("棚: 1回目は、消えた行なし", sh["乙電機"]["dropped"] == [] and sh["甲商事"]["dropped"] == [])
otsu("乙電機2.csv", [["551-1000005", "ZZ-9", 3, "2030/2/2"]], 10)               # 乙電機の2回目: 1000006 の行が消えた。甲商事は、そのまま
r = M.run(root5, "t")["nr"]; sh = {x["name"]: x for x in r["sups"]}
chk("棚: 同じ仕入先の前のファイルと比べて、消えた行を出す", [x["no"] for x in sh["乙電機"]["dropped"]] == ["1000006"], sh["乙電機"]["dropped"])
chk("棚: ほかの仕入先(甲商事)は、何も変わらない", sh["甲商事"]["dropped"] == [] and len(sh["甲商事"]["gens"]) == 1)
r = M.run(root5, "t")["nr"]; sh = {x["name"]: x for x in r["sups"]}
chk("棚: もう一度 照合しても、消えた行は出たまま(新しいファイルが届くまで)", [x["no"] for x in sh["乙電機"]["dropped"]] == ["1000006"], sh["乙電機"]["dropped"])

# ---- ファイル名に日付が無くても、中身(手配日・注番)で、古い・新しいを決める ----
root6 = os.path.join(tmp, "v6"); ad6 = build(root6, ORD + [O("1000010", "TT-1", 1, "戊商会", "", "2030/09/01"), O("1000011", "TT-2", 1, "戊商会", "", "2030/09/01")])
def bo(name, rows, mt):
    q = os.path.join(ad6, name)
    with open(q, "w", encoding="cp932", newline="") as fh:
        w = csv.writer(fh); w.writerow(["客先注番", "型番", "数量", "手配日", "回答納期"]); [w.writerow(x) for x in rows]
    os.utime(q, (mt, mt))
now = time.time()
bo("a.csv", [["551-1000010", "TT-1", 1, "2026/11/01", "2030/8/1"]], now - 30)                                         # 2つを同時に保存した(日時が同じ)。中身は b のほうが新しい(手配日 11/20 の行がある)
bo("b.csv", [["551-1000010", "TT-1", 1, "2026/11/01", "2030/8/20"], ["551-1000011", "TT-2", 1, "2026/11/20", "2030/8/25"]], now - 40)
r = M.run(root6, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}; g = [x for x in r["sups"] if x["name"] == "戊商会"][0]["gens"]
chk("日時が同じなら、中身(手配日・注番)で新旧を決める", by["1000010"]["a"]["ans"] == "2030-08-20" and [x["file"] for x in g] == ["b.csv", "a.csv"] and g[0]["by"].startswith("中身"), (by["1000010"]["a"], g))
bo("c.csv", [["551-1000010", "TT-1", 1, "2026/11/01", "2030/8/21"], ["551-1000011", "TT-2", 1, "2026/11/20", "2030/8/25"]], now - 40)   # 中身の手がかりも、日時も、b と同じ
r = M.run(root6, "t")["nr"]; g = [x for x in r["sups"] if x["name"] == "戊商会"][0]["gens"]
chk("中身も日時も同じなら、『決めきれない』と知らせる", sum(1 for x in g if x["tie"] == "tie") == 2, g)
os.remove(os.path.join(ad6, "c.csv")); bo("a.csv", [["551-1000010", "TT-1", 1, "2026/11/01", "2030/8/1"]], now + 3600)   # 古い中身の a を、あとで保存し直した(日時は、いちばん新しい)
r = M.run(root6, "t")["nr"]; g = [x for x in r["sups"] if x["name"] == "戊商会"][0]["gens"]
chk("日時と中身が食い違うときは、日時を採って、知らせる", g[0]["file"] == "a.csv" and g[0]["tie"] == "odd", g)

# ---- PDF・FAXの画像・写真の回答: 読み取って表にしてから、同じ手順で結ぶ ----
import fitz
def kou_pdf(path, scan=False):
    HD = ["貴社注文番号", "品名・型式", "数量", "出荷予定日", "状況"]; XX = [30, 150, 360, 420, 520]
    RW = [["551-1000001", "AB-100 3P 10A", "2", "2030/1/18", "手配中"], ["551-1000002", "AB-200 2P 5A", "1", "2030/2/9", ""], ["551-1000004", "MSO-T10 2.2 200V", "1", "2030/2/12", ""], ["551-1000006", "QQ-1", "1", "未定", ""]]
    d = fitz.open(); pg = d.new_page(width=595, height=842); pg.insert_text((30, 40), "納期回答書  甲商事株式会社", fontname="japan", fontsize=12)
    for j, h in enumerate(HD): pg.insert_text((XX[j], 80), h, fontname="japan", fontsize=9)
    for k, rw in enumerate(RW):
        for j, v in enumerate(rw): pg.insert_text((XX[j], 100 + 18 * k), v, fontname=("helv" if v.isascii() else "japan"), fontsize=10)
    if scan: pg.get_pixmap(dpi=200).save(path)
    else: d.save(path)
    d.close()
root7 = os.path.join(tmp, "v7"); ad7 = build(root7, ORD); kou_pdf(os.path.join(ad7, "FAX0001.pdf"))
r = M.run(root7, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}; f = r["files"][0]
chk("PDF: 表として読む(4行・検算が合う)", f["n"] == 4 and f["sum_ok"] and f["stat"]["hit"] == 4, f)
chk("PDF: どの仕入先のものかを、注番から決める", f["sup"] and f["sup"]["name"] == "甲商事", f["sup"])
chk("PDF: 回答を結ぶ(型式が列からはみ出していても、個数と混ざらない)", by["1000001"]["a"]["ans"] == "2030-01-18" and by["1000004"]["a"]["ans"] == "2030-02-12" and by["1000004"]["a"]["qty"] == 1 and by["1000004"]["a"]["model"] == "MSO-T10 2.2 200V", by["1000004"]["a"])
chk("PDF: 読み取った回答には、目で確かめる印", "OCR" in by["1000001"]["flags"] and by["1000006"]["status"] == "NOANS", by["1000001"]["flags"])
chk("画像の日付の読み違い(/ を 7 と読む・間に空白)を直す", M._doc_date("20307279")[0] == "2030-02-09" and M._doc_date("2030/ 2/ 9")[0] == "2030-02-09" and M._doc_date("未定")[0] == "")
try:
    import rapidocr_onnxruntime; has_ocr = True
except Exception: has_ocr = False
if has_ocr:
    root8 = os.path.join(tmp, "v8"); ad8 = build(root8, ORD); kou_pdf(os.path.join(ad8, "写真.png"), scan=True)
    r = M.run(root8, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
    chk("写真(OCR): 回答を結ぶ", by["1000001"]["a"] and by["1000001"]["a"]["ans"] == "2030-01-18" and by["1000002"]["a"]["ans"] == "2030-02-09" and by["1000004"]["a"]["ans"] == "2030-02-12", [(k, (v["a"] or {}).get("ans")) for k, v in by.items()])
else: print("--  写真(OCR)の試験は、この環境に OCR が無いので飛ばした")

# ---- 仕入先が、注番を書き間違えたとき ----
root9 = os.path.join(tmp, "v9"); ad9 = build(root9, ORD)
with open(os.path.join(ad9, "甲商事.csv"), "w", encoding="cp932", newline="") as fh:
    w = csv.writer(fh); w.writerow(["客先注番", "型番", "受注数", "受注回答"])
    w.writerow(["551-1000002", "AB-100 3P 10A", 2, "2030/1/18"])      # 1000001 の品物なのに、注番を 1000002 と書いてきた(1000002 は、まるで違う型式)
    w.writerow(["551-1000004", "DOKONIMO-NAI 9", 1, "2030/1/19"])     # 注番は 1000004 だが、型式が、どの注文とも合わない
    w.writerow(["551-1000099", "AB-300", 5, "2030/1/20"])             # 1000003 の品物なのに、一覧に無い注番を書いてきた
    w.writerow(["551-1000098", "NAI-0", 9, "2030/1/21"])              # 一覧に無い注番・型式も無い = ほんとうに売上済み
r = M.run(root9, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("注番が違う注文を指している → 同じ仕入先の、型式と個数が合う注文へ、印つきで結ぶ", by["1000001"]["a"]["ans"] == "2030-01-18" and "NUMREP" in by["1000001"]["flags"] and by["1000002"]["a"] is None, (by["1000001"]["a"], by["1000002"]["a"]))
chk("注番は合うが、型式がどの注文とも合わない → 黙って結ばず、赤い印", "NUMODD" in by["1000004"]["flags"] and "CHECK" in by["1000004"]["flags"], by["1000004"]["flags"])
chk("注番の書き間違いは、対応表に覚えない", not json.load(open(os.path.join(root9, "_last_nr.json"), encoding="utf-8"))["map"])
chk("注番が一覧に無い → 型式と個数が同じ注文が1つだけなら、印つきで結ぶ", by["1000003"]["a"] and by["1000003"]["a"]["ans"] == "2030-01-20" and "NUMGONE" in by["1000003"]["flags"] and "CHECK" in by["1000003"]["flags"], by["1000003"])
chk("注番が一覧に無く、同じ注文も無い → 売上済みのまま", len(r["gone"]) == 1 and r["gone"][0]["model"] == "NAI-0" and r["files"][0]["sum_ok"], (r["gone"], r["files"][0]["stat"]))

# ---- 仕入先が、何品目かを、1つの注番にまとめて書いてきたとき(担当者さんの話: 5品目なのに、注番は1つだけ) ----
root10 = os.path.join(tmp, "v10"); ad10 = build(root10, ORD)
with open(os.path.join(ad10, "甲商事.csv"), "w", encoding="cp932", newline="") as fh:
    w = csv.writer(fh); w.writerow(["客先注番", "型番", "受注数", "受注回答"])
    w.writerow(["551-1000001", "AB-100 3P 10A", 2, "2030/1/18"]); w.writerow(["551-1000001", "AB-200 2P 5A", 1, "2030/2/1"]); w.writerow(["551-1000001", "AB-300", 5, "2030/1/15"]); w.writerow(["551-1000001", "MSO-T10 2.2 200V", 1, "2030/2/2"])
    w.writerow(["551-1000001", "KK-7 100V", 4, "2030/3/3"])           # これは 丙産業 の注文と同じ型式(甲商事の注文には無い)
r = M.run(root10, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("まとめ注番: 1行目は、その注番の注文に、ふつうに結ぶ", by["1000001"]["a"]["ans"] == "2030-01-18" and "NUMODD" not in by["1000001"]["flags"] and "NUMREP" not in by["1000001"]["flags"], by["1000001"])
chk("まとめ注番: ほかの行は、同じ仕入先の注文から、型式と個数で結ぶ(印つき)", by["1000002"]["a"]["ans"] == "2030-02-01" and by["1000003"]["a"]["ans"] == "2030-01-15" and by["1000004"]["a"]["ans"] == "2030-02-02" and all("NUMREP" in by[k]["flags"] for k in ("1000002", "1000003", "1000004")), [(k, (by[k]["a"] or {}).get("ans"), by[k]["flags"]) for k in ("1000002", "1000003", "1000004")])
chk("まとめ注番: よその仕入先の注文には結ばず、ちゃんと合っている1行目も上書きしない(結べなかった行に出す)", by["1000007"]["a"] is None and len(r["miss"]) == 1 and r["files"][0]["sum_ok"], (by["1000007"]["a"], r["miss"], r["files"][0]["stat"]))

# ---- 注番も、ファイル名の手がかりも無い回答: 型式の多数決で、どの会社のものかを決める。同じ型式を2社に頼んでいる行だけ、要確認 ----
root11 = os.path.join(tmp, "v11"); ad11 = build(root11, ORD + [O("1000020", "AB-300", 5, "丙産業", "", "2030/05/05")])    # AB-300 を、甲商事にも 丙産業にも 5個ずつ頼んでいる
with open(os.path.join(ad11, "未設定.csv"), "w", encoding="cp932", newline="") as fh:
    w = csv.writer(fh); w.writerow(["型式", "数量", "回答納期"]); w.writerow(["AB-100 3P 10A", 2, "2030/1/18"]); w.writerow(["AB-200 2P 5A", 1, "2030/2/9"]); w.writerow(["MSO-T10 2P 2.2KW AC200V", 1, "2030/2/12"]); w.writerow(["AB-300", 5, "2030/1/16"])
r = M.run(root11, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}; f = r["files"][0]
chk("注番なし: 型式の多数決で会社を決める(4行のうち3行が、甲商事にしか無い型式)", f["sup"] and f["sup"]["name"] == "甲商事" and f["sup"]["by"] == "型式" and f["sup"]["n"] == 3, f["sup"])
chk("注番なし: 会社が決まり、型式も個数もひとつに決まる行は、印なしで結ぶ", by["1000001"]["a"]["ans"] == "2030-01-18" and by["1000001"]["flags"] == [] and by["1000004"]["a"]["ans"] == "2030-02-12" and "CHECK" not in by["1000004"]["flags"], (by["1000001"]["flags"], by["1000004"]["flags"]))
chk("注番なし: 2社に頼んでいる型式は、決めた会社の注文に結び、『要確認』を出す", by["1000003"]["a"]["ans"] == "2030-01-16" and "DUPSUP" in by["1000003"]["flags"] and by["1000020"]["a"] is None, (by["1000003"]["flags"], by["1000020"]["a"]))
root12 = os.path.join(tmp, "v12"); ad12 = build(root12, ORD + [O("1000020", "AB-300", 5, "丙産業", "", "2030/05/05")])
with open(os.path.join(ad12, "未設定.csv"), "w", encoding="cp932", newline="") as fh:
    w = csv.writer(fh); w.writerow(["型式", "数量", "回答納期"]); w.writerow(["AB-300", 5, "2030/1/16"])                     # 1行だけ・しかも2社に頼んでいる型式 = 決めようがない
r = M.run(root12, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("注番なし: 決めようがないときは、会社を決めず、結ばずに出す", r["files"][0]["sup"] is None and len(r["miss"]) == 1 and by["1000003"]["a"] is None and by["1000020"]["a"] is None, (r["files"][0]["sup"], r["miss"]))

# ---- 利用者が付けたファイル名(『三菱納期』= メーカーの名前で、仕入先の名前ではない)を、覚える ----
root13 = os.path.join(tmp, "v13"); ad13 = build(root13, ORD + [O("1000020", "AB-300", 5, "丙産業", "", "2030/05/05")])
with open(os.path.join(ad13, "三菱納期.csv"), "w", encoding="cp932", newline="") as fh:                  # 1回目: 注番あり → 中身から、甲商事と決まる
    w = csv.writer(fh); w.writerow(["客先注番", "型番", "受注数", "受注回答"]); w.writerow(["551-1000001", "AB-100 3P 10A", 2, "2030/1/18"]); w.writerow(["551-1000002", "AB-200 2P 5A", 1, "2030/2/9"])
r = M.run(root13, "t")["nr"]
chk("名前を覚える: 1回目は、注番から会社を決める", r["files"][0]["sup"]["name"] == "甲商事" and r["files"][0]["sup"]["by"] == "注番" and M.fstem("三菱納期(2).csv") == "三菱", (r["files"][0]["sup"], M.fstem("三菱納期(2).csv")))
os.remove(os.path.join(ad13, "三菱納期.csv"))
with open(os.path.join(ad13, "三菱納期(1).csv"), "w", encoding="cp932", newline="") as fh:               # 2回目: 同じ名前・注番なし・1行だけで、2社に頼んでいる型式 = 中身だけでは決めようがない
    w = csv.writer(fh); w.writerow(["型式", "数量", "回答納期"]); w.writerow(["AB-300", 5, "2030/1/16"])
r = M.run(root13, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}; f = [x for x in r["files"] if x["file"].startswith("三菱")][0]
chk("名前を覚える: 2回目は、覚えた名前から会社を決めて、結ぶ(2社に頼んだ型式なので、要確認つき)", f["sup"] and f["sup"]["name"] == "甲商事" and f["sup"]["by"] == "覚えた名前" and by["1000003"]["a"]["ans"] == "2030-01-16" and "DUPSUP" in by["1000003"]["flags"] and by["1000020"]["a"] is None, (f["sup"], by["1000003"]["a"]))

with open(os.path.join(ad13, "三菱納期(2).csv"), "w", encoding="cp932", newline="") as fh:               # 3回目: 同じ名前だが、中身は 乙電機 の型式ばかり(別の代理店から、同じ名前で届いた)
    w = csv.writer(fh); w.writerow(["型式", "数量", "回答納期"]); w.writerow(["ZZ-9", 3, "2030/2/2"]); w.writerow(["QQ-1", 1, "2030/4/4"])
r = M.run(root13, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}; f = [x for x in r["files"] if x["file"] == "三菱納期(2).csv"][0]
chk("名前を覚える: 覚えた名前より、中身(型式の多数決)を先に信じる", f["sup"]["name"] == "乙電機" and f["sup"]["by"] == "型式" and by["1000005"]["a"]["ans"] == "2030-02-02", f["sup"])
chk("名前を覚える: いつもと違う会社の中身だったら、知らせる", f["name_was"] == "甲商事", f.get("name_was"))
r = M.run(root13, "t")["nr"]; f = [x for x in r["files"] if x["file"] == "三菱納期(2).csv"][0]
f1 = [x for x in r["files"] if x["file"] == "三菱納期(1).csv"][0]
chk("名前を覚える: 知らせても、覚えは書き換えない(同じ名前の、いつもの会社のファイルは、いつもの会社のまま)", f["name_was"] == "甲商事" and f1["sup"]["name"] == "甲商事" and f1["name_was"] == "", (f["name_was"], f1["sup"]))

# ---- 『要確認』に人が答える → 覚えて、次から、その答えどおりに結ぶ ----
root14 = os.path.join(tmp, "v14"); ad14 = build(root14, ORD + [O("1000020", "AB-300", 5, "丙産業", "", "2030/05/05")])
def f14(when):
    with open(os.path.join(ad14, "未設定.csv"), "w", encoding="cp932", newline="") as fh:
        w = csv.writer(fh); w.writerow(["型式", "数量", "回答納期"]); w.writerow(["AB-100 3P 10A", 2, "2030/1/18"]); w.writerow(["AB-200 2P 5A", 1, "2030/2/9"]); w.writerow(["MSO-T10 2P 2.2KW AC200V", 1, "2030/2/12"]); w.writerow(["AB-300", 5, when])
f14("2030/1/16"); r = M.run(root14, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("要確認: 1回目は、甲商事の注文に結んで『要確認』", "DUPSUP" in by["1000003"]["flags"] and by["1000003"]["a"]["pk"], by["1000003"])
chk("要確認: 違う → 正しい注文(丙産業の 1000020)へ付け替える", M.pin(root14, by["1000003"]["a"]["pk"], "1000020") and not M.pin(root14, by["1000003"]["a"]["pk"], "9999999"))
r = M.run(root14, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("要確認: 付け替えたとおりに結ぶ(要確認は消え、『人が決めた』の印)", by["1000020"]["a"] and by["1000020"]["a"]["ans"] == "2030-01-16" and "PINNED" in by["1000020"]["flags"] and "DUPSUP" not in by["1000020"]["flags"] and "CHECK" not in by["1000020"]["flags"] and by["1000003"]["a"] is None, (by["1000020"], by["1000003"]["a"]))
f14("2030/1/30"); time.sleep(0.05); r = M.run(root14, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("要確認: 次のファイルで同じ行が来ても、覚えた注文へ結ぶ(回答の日付は新しくなる)", by["1000020"]["a"]["ans"] == "2030-01-30" and "PINNED" in by["1000020"]["flags"], by["1000020"]["a"])
root15 = os.path.join(tmp, "v15"); ad15 = build(root15, ORD + [O("1000020", "AB-300", 5, "丙産業", "", "2030/05/05")]); ad14, _ad = ad15, ad14
f14("2030/1/16"); ad14 = _ad; r = M.run(root15, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("要確認: 合っている →『確認した』で覚える", "DUPSUP" in by["1000003"]["flags"] and M.ack(root15, ["1000003"]) == 1)
r = M.run(root15, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("要確認: 確認したあとは、同じ行に『要確認』を出さない", "DUPSUP" not in by["1000003"]["flags"] and "PINNED" in by["1000003"]["flags"] and by["1000003"]["a"]["ans"] == "2030-01-16", by["1000003"]["flags"])
# 覚えた答えを使ってよいのは、状況が同じときだけ。同じ型式の注文が増えたら、もう一度 聞く
build(root15, ORD + [O("1000020", "AB-300", 5, "丙産業", "", "2030/05/05"), O("1000030", "AB-300", 5, "甲商事", "", "2030/06/06")])    # 甲商事に、同じ型式・同じ個数の注文が、もう1つ増えた
r = M.run(root15, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("覚えた答え: 同じ型式の注文が増えたら、自動では結ばない(もう一度 人に聞く)", "PINNED" not in by["1000003"]["flags"] and not (by["1000030"]["a"] and by["1000030"]["a"].get("pinned")) and (len(r["miss"]) == 1 or "REASK" in by["1000003"]["flags"] or "REASK" in by["1000030"]["flags"]), (by["1000003"]["flags"], by["1000030"]["flags"], r["miss"]))
build(root15, ORD + [O("1000020", "AB-300", 5, "丙産業", "", "2030/05/05")])                                                    # 元の状況に戻る(増えた注文が、売上で消えた)
r = M.run(root15, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("覚えた答え: 状況が元に戻れば、また覚えた答えで結ぶ", "PINNED" in by["1000003"]["flags"], by["1000003"]["flags"])
build(root15, [x for x in ORD if x[0] != "1000003"] + [O("1000020", "AB-300", 5, "丙産業", "", "2030/05/05")])                    # 覚えた先の注文(1000003)が、売上で消えた
r = M.run(root15, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("覚えた答え: 覚えた先の注文が消えたら、覚えも消える(よその会社の注文へ、勝手に付け替えない)", not json.load(open(os.path.join(root15, "_last_nr.json"), encoding="utf-8"))["pins"] and by["1000020"]["a"] is None, by["1000020"]["a"])
with open(os.path.join(ad15, "未設定.csv"), "a", encoding="cp932", newline="") as fh: csv.writer(fh).writerow(["AB-200 2P 5A", 1, "2030/2/20"])   # 同じ行(AB-200×1)が、ファイルに2つ
r0 = M.run(root15, "t")["nr"]; M.ack(root15, ["1000002"]); r = M.run(root15, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("覚えた答え: ファイルに同じ行が2つあるときは、覚えた答えを使わない", "PINNED" not in by["1000002"]["flags"], by["1000002"]["flags"])

# 会社が分からないファイルに、人が会社を決める
root16 = os.path.join(tmp, "v16"); ad16 = build(root16, ORD + [O("1000020", "AB-300", 5, "丙産業", "", "2030/05/05")])
with open(os.path.join(ad16, "山田さんから.csv"), "w", encoding="cp932", newline="") as fh:
    w = csv.writer(fh); w.writerow(["型式", "数量", "回答納期"]); w.writerow(["AB-300", 5, "2030/1/16"])
r = M.run(root16, "t")["nr"]
chk("会社が分からないファイル: 1回目は、結ばない", r["files"][0]["sup"] is None and len(r["miss"]) == 1 and "丙産業" in r["sup_names"])
chk("会社が分からないファイル: 人が会社を決める(知らない会社名は、受けつけない)", M.setsup(root16, "山田さんから.csv", "丙産業") and not M.setsup(root16, "山田さんから.csv", "どこにも無い会社"))
r = M.run(root16, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("会社が分からないファイル: 決めた会社の注文に結ぶ", r["files"][0]["sup"]["name"] == "丙産業" and by["1000020"]["a"]["ans"] == "2030-01-16" and by["1000003"]["a"] is None, (r["files"][0]["sup"], by["1000020"]["a"]))

# ---- 会社が決まらないファイルも、ファイル名ごとに棚を分けて、前回と今回を比べる ----
root17 = os.path.join(tmp, "v17"); ad17 = build(root17, ORD + [O("1000020", "AB-300", 5, "丙産業", "", "2030/05/05"), O("1000021", "ZZ-9", 3, "甲商事", "", "2030/05/05")])
def nn(name, rows, back):
    q = os.path.join(ad17, name)
    with open(q, "w", encoding="cp932", newline="") as fh:
        w = csv.writer(fh); w.writerow(["型式", "数量", "回答納期"]); [w.writerow(x) for x in rows]
    t = time.time() - back; os.utime(q, (t, t))
nn("山田納期.csv", [["AB-300", 5, "2030/1/16"], ["ZZ-9", 3, "2030/1/17"]], 500)        # どちらの行も、2社に頼んでいる型式 = 会社は決めようがない
r = M.run(root17, "t")["nr"]; sh = {x["name"]: x for x in r["sups"]}
chk("会社未定のファイル: ファイル名の芯で、棚ができる", r["files"][0]["sup"] is None and any(x["noname"] and "山田" in x["name"] and len(x["gens"]) == 1 for x in r["sups"]), r["sups"])
nn("山田納期(1).csv", [["AB-300", 5, "2030/1/20"]], 10)
r = M.run(root17, "t")["nr"]; g = [x for x in r["sups"] if x["noname"]][0]
chk("会社未定のファイル: 同じ名前の次のファイルが、同じ棚に入る(新しい順に並ぶ)", [x["file"] for x in g["gens"]] == ["山田納期(1).csv", "山田納期.csv"], g["gens"])
sh = {x["name"]: x for x in M.run(root13, "t")["nr"]["sups"]}
chk("会社が決まった棚には、届くファイルの名前も出す", "三菱" in sh["乙電機"]["stems"] or "三菱" in sh.get("甲商事", {}).get("stems", []), {k: v["stems"] for k, v in sh.items()})

# ---- 1つの会社の分だけ、まっさらに戻す(ほかの会社の分は、そのまま) ----
root18 = os.path.join(tmp, "v18"); ad18 = build(root18, ORD)
shutil.copy(os.path.join(tmp, "kou.xlsx"), os.path.join(ad18, "甲商事.xlsx"))
with open(os.path.join(ad18, "丙産業.csv"), "w", encoding="cp932", newline="") as fh:
    w = csv.writer(fh); w.writerow(["客先注番", "型番", "受注数", "受注回答"]); w.writerow(["551-1000007", "KK-7 100V", 4, "2030/3/20"])
M.run(root18, "t"); r = M.run(root18, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("会社ごとに消す: 消す前は、2社とも回答がある", by["1000001"]["a"] and by["1000007"]["a"] and len(r["sups"]) == 2)
chk("会社ごとに消す: 甲商事だけ消す(無い会社は、消せない)", M.forget(root18, "甲商事") == 1 and M.forget(root18, "どこにも無い会社") == -1 and os.listdir(ad18) == ["丙産業.csv"], os.listdir(ad18))
r = M.run(root18, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("会社ごとに消す: 甲商事の回答・棚は消え、丙産業はそのまま(『変わった』にもならない)", by["1000001"]["a"] is None and by["1000002"]["a"] is None and by["1000007"]["a"]["ans"] == "2030-03-20" and "UPDATED" not in by["1000007"]["flags"] and [x["name"] for x in r["sups"]] == ["丙産業"] and os.path.exists(os.path.join(root18, "受注一覧", "受注一覧.csv")), ([x["name"] for x in r["sups"]], by["1000007"]["flags"]))

# ---- 表の形でない回答(FAXで返ってきた注文書・1件だけの回答書・受注確認書): 注番を目印に、そばの日付を拾う ----
def doc_pdf(path, items):
    """items: [(x, y, 文字)]。文字入りのPDF(1ページ)を作る"""
    d = fitz.open(); pg = d.new_page(width=842, height=595)
    for x, y, t in items: pg.insert_text((x, y), t, fontname=("helv" if t.isascii() else "japan"), fontsize=9)
    d.save(path); d.close()
dd = os.path.join(tmp, "docs"); os.makedirs(dd)
# ① 受注確認書: 回答は文の中に1つだけ(『出荷予定日は11月27日です』)。同じ注番で、型式が2つ
doc_pdf(os.path.join(dd, "a.pdf"), [(300, 40, "受注確認書"), (600, 40, "2029年11月27日"), (40, 70, "テスト工業 御中"), (40, 100, "ご注文ありがとうございます。"), (40, 115, "出荷予定日は11月27日です。"), (40, 130, "よろしくお願い申し上げます。"),
                                   (40, 170, "品名"), (200, 170, "寸法"), (400, 170, "数量"), (40, 190, "AB-100"), (400, 190, "2"), (40, 205, "551-1000001"), (40, 230, "AB-200"), (400, 230, "1"), (40, 245, "551-1000001")])
rows, notes = M.read_answers(os.path.join(dd, "a.pdf"))
chk("書類: 文の中の回答の日付を、全部の注番に使う(年は書類の日付から)", [(r["ono"], r["model"], r["ans"]) for r in rows] == [("551-1000001", "AB-100", "2029-11-27"), ("551-1000001", "AB-200", "2029-11-27")], rows)
# ② こちらの注文書がFAXで返ってきた形: 『希望納期』の真下の日付は回答ではない。回答が手書きで読めない → 注番だけ拾って、読めなかったと出す
doc_pdf(os.path.join(dd, "b.pdf"), [(380, 40, "注文書"), (650, 40, "2029年11月27日"), (40, 70, "甲商事 御中"), (40, 100, "下記の商品を発注致します。"), (40, 130, "発注番号"), (150, 130, "型式"), (380, 130, "数量"), (480, 130, "金額"), (600, 130, "希望納期"), (720, 130, "回答納期"),
                                   (40, 150, "551-1000002"), (150, 150, "AB-200"), (380, 150, "1"), (480, 150, "9,720"), (600, 150, "29/12/03"), (40, 400, "納期・価格の返信をお願いします。")])
rows, notes = M.read_answers(os.path.join(dd, "b.pdf"))
chk("書類: 希望納期を、回答と取り違えない(回答が読めなければ、読めなかったと出す)", len(rows) == 1 and rows[0]["ono"] == "551-1000002" and rows[0]["ans"] == "" and "読めません" in rows[0]["st"], rows)
# ③ 希望納期と回答が、ひとかたまりに並んでいる(『29/12/07 12/8予定』)→ 『予定』の付いたほうが回答
doc_pdf(os.path.join(dd, "c.pdf"), [(380, 40, "注文書"), (650, 40, "2029年12月03日"), (40, 70, "甲商事 御中"), (40, 100, "下記の商品を発注致します。"), (40, 130, "発注番号"), (150, 130, "型式"), (380, 130, "数量"), (600, 130, "希望納期 回答納期"),
                                   (40, 150, "551-1000003"), (150, 150, "AB-300"), (380, 150, "5"), (600, 150, "29/12/07 12/8予定"), (40, 300, "ご注文ありがとうございました。"), (40, 315, "12/8納入予定です。")])
rows, notes = M.read_answers(os.path.join(dd, "c.pdf"))
chk("書類: 希望と回答が並んでいたら、『予定』の付いたほうを採る", len(rows) == 1 and rows[0]["ans"] == "2029-12-08", rows)
chk("書類: 年の無い日付が、書類の日付より ずっと前になるなら、翌年", M._doc_dates("1/15予定", 2029)[0][0] == "2029-01-15")
# ④ 書類の回答を、受注に結ぶ(型式が読めなくても、注番で結ぶ・目で確認の印)
root19 = os.path.join(tmp, "v19"); ad19 = build(root19, ORD)
for n in ("a.pdf", "c.pdf"): shutil.copy(os.path.join(dd, n), os.path.join(ad19, n))
doc_pdf(os.path.join(ad19, "d.pdf"), [(300, 40, "納期回答書"), (600, 40, "2029年12月01日"), (40, 70, "テスト工業 御中"), (40, 100, "ご注文の商品は下記内容にて納品致します。"), (40, 130, "お問合せ番号"), (40, 160, "品番"), (300, 160, "数量"), (40, 180, "551-1000005"), (40, 195, "ご注文の商品は、12月03日着予定です。"), (40, 300, "以上"), (40, 320, "よろしくお願いします")])
r = M.run(root19, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("書類: 受注に結ぶ", by["1000001"]["a"]["ans"] == "2029-11-27" and by["1000003"]["a"]["ans"] == "2029-12-08" and "OCR" in by["1000001"]["flags"], [(k, (v["a"] or {}).get("ans"), v["flags"]) for k, v in by.items() if v["a"]])
chk("書類: 型式が読めなくても、注番だけで結ぶ(目で確認の印つき・赤い『型式が違う』は出さない)", by["1000005"]["a"] and by["1000005"]["a"]["ans"] == "2029-12-03" and "CHECK" in by["1000005"]["flags"] and "NUMODD" not in by["1000005"]["flags"], by["1000005"])
# ⑤ Excel: 注番が『発注NO=551』『行備考1=1000007』の2列に分かれている形 / 頭の番号を読み違えても、番号が一覧にあれば自分の分
root20 = os.path.join(tmp, "v20"); ad20 = build(root20, ORD)
wb2 = openpyxl.Workbook(); w2 = wb2.active; w2.append(["得意先コード", "発注NO", "行備考1", "品名", "型番", "発注数", "ステータス", "出荷予定日"]); w2.append(["KO1", "551", "1000007", "部品", "KK-7 100V", 4, "引当", "2030-03-20"]); w2.append(["KO1", "559", "2000001", "部品", "YOSO-1", 1, "手配中", ""]); wb2.save(os.path.join(ad20, "丙.xlsx")); wb2.close()
with open(os.path.join(ad20, "読み違い.csv"), "w", encoding="cp932", newline="") as fh:
    w = csv.writer(fh); w.writerow(["客先注番", "型番", "受注数", "受注回答"]); w.writerow(["51-1000005", "ZZ-9", 3, "2030/2/2"])
r = M.run(root20, "t")["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("注番が2列に分かれたExcelを読む(ほかの拠点の行は外す)", by["1000007"]["a"] and by["1000007"]["a"]["ans"] == "2030-03-20" and by["1000007"]["a"]["ono"] == "551-1000007" and r["other"] == 1, (by["1000007"]["a"], r["other"]))
chk("頭の番号が違っていても、番号が一覧にあれば、ほかの拠点として外さない", by["1000005"]["a"] and by["1000005"]["a"]["ans"] == "2030-02-02", by["1000005"]["a"])

# ---- 京セラの督促(見積回答遅延一覧): 京セラの番号で、受注(客先注番)を引く → 担当分かどうかと、いまの段階 ----
root21 = os.path.join(tmp, "v21")
ad21 = build(root21, [O("1000001", "AB-100 3P 10A", 2, "甲商事", "", "2030/01/20")[:10] + ["10078500001", "", ""], O("1000007", "KK-7 100V", 4, "丙産業", "", "2030/04/01")[:10] + ["10078500002", "", ""]] + ORD[1:6])
with open(os.path.join(ad21, "丙産業.csv"), "w", encoding="cp932", newline="") as fh:
    w = csv.writer(fh); w.writerow(["客先注番", "型番", "受注数", "受注回答"]); w.writerow(["551-1000007", "KK-7 100V", 4, "2030/3/20"])
kd21 = os.path.join(root21, "京セラ督促"); os.makedirs(kd21)
doc_pdf(os.path.join(kd21, "督促.pdf"), [(300, 40, "見積回答遅延一覧"), (600, 40, "発信日 2029年12月01日"), (40, 80, "納期・単価が未回答です。"), (40, 110, "注文予定番号"), (200, 110, "品名"), (600, 110, "希望納期"),
                                         (40, 140, "10078500001"), (200, 140, "1号機 部品交換作業"), (600, 140, "2029/12/10"), (40, 170, "10078500002"), (200, 170, "ローラーガイド"), (600, 170, "2029/12/21"),
                                         (40, 200, "10078599999"), (200, 200, "4号炉 緊急修理"), (600, 200, "2029/11/27"), (40, 300, "EDIでご回答いただく場合、FAXでのご返信は不要です。"), (40, 320, "電話 090-1234-5678 FAX 03-1234-5678")])
r = M.run(root21, "t")["nr"]; ky = {x["kno"]: x for x in r["kyo"]}
chk("督促: 京セラの番号と希望納期を読む(電話番号は拾わない)", sorted(ky) == ["10078500001", "10078500002", "10078599999"] and ky["10078500001"]["want"] == "2029-12-10" and "部品交換" in ky["10078500001"]["name"], r["kyo"])
chk("督促: 受注の一覧にあれば、自分の担当。段階も出す(回答待ち / 回答あり)", ky["10078500001"]["mine"] and ky["10078500001"]["orders"][0]["status"] == "NOANS" and ky["10078500002"]["mine"] and ky["10078500002"]["orders"][0]["status"] == "NEW" and ky["10078500002"]["orders"][0]["ans_s"] == "2030/3/20", (ky["10078500001"]["orders"], ky["10078500002"]["orders"]))
chk("督促: 一覧に無い番号は、担当と決めつけない", ky["10078599999"]["mine"] is False and ky["10078599999"]["orders"] == [])
chk("督促: 『私のじゃない』を覚える前は、担当外の印なし", ky["10078599999"]["skip"] is False and ky["10078599999"]["first"])
chk("督促: 『私のじゃない』を覚える(自分の番号でないものだけ)", M.kskip(root21, "10078599999") and not M.kskip(root21, "12345"))
r = M.run(root21, "t")["nr"]; ky = {x["kno"]: x for x in r["kyo"]}
chk("督促: 覚えた番号は、次から担当外として出る。受注にある番号は、覚えても担当のまま", ky["10078599999"]["skip"] is True and M.kskip(root21, "10078500001") and {x["kno"]: x for x in M.run(root21, "t")["nr"]["kyo"]}["10078500001"]["skip"] is False)
M.kskip(root21, "10078599999", False)
chk("督促: 『戻す』で、覚えたものを取り消せる", {x["kno"]: x for x in M.run(root21, "t")["nr"]["kyo"]}["10078599999"]["skip"] is False)

# ---- アシスタント・物件名を読む / 和暦の日付(注文書の備考)は、回答の日付にしない ----
root22 = os.path.join(tmp, "v22"); od22 = os.path.join(root22, "受注一覧"); os.makedirs(od22); os.makedirs(os.path.join(root22, "納期回答"))
with open(os.path.join(od22, "受注.csv"), "w", encoding="cp932", newline="") as fh:
    w = csv.writer(fh); w.writerow(["受注No", "得意先", "営業担当CD", "客先注番", "型番", "品名", "受注数", "仕入先名", "発注回答", "受注納期", "発注納期", "ｱｼｽﾀﾝﾄ", "注文書備考", "物件名"])
    w.writerow(["2000001", "乙工場", "551", "10078500011", "作業費", "", 1, "丁設備", "", "2030/01/20", "2030/01/20", "山田", "3号機 表示器取付", ""])
    w.writerow(["2000002", "乙工場", "551", "10078500012", "作業費", "", 1, "丁設備", "", "2030/01/25", "2030/01/25", "鈴木", "5号炉 備考", "5号炉 圧力計取付"])
r22 = {x["no"]: x for x in M.run(root22, "t")["nr"]["rows"]}
chk("受注一覧: アシスタントと、物件名(無ければ注文書の備考)を読む", r22["2000001"]["asst"] == "山田" and r22["2000001"]["memo"] == "3号機 表示器取付" and r22["2000002"]["asst"] == "鈴木" and r22["2000002"]["memo"] == "5号炉 圧力計取付", r22)
chk("和暦の日付(令和 8年12月 1日 No.2330)は、日付として拾わない。ふつうの日付は拾う", M._doc_dates("令和 8年12月 1日 No.2330", 2030) == [] and [d[0] for d in M._doc_dates("回答 2030/1/18", 2030)] == ["2030-01-18"])
chk("手で入れる回答: 日付でないものは受け付けない / 入れると、次の照合で『回答あり(販売管理は空白)』になる", M.manual(root22, "2000001", "あした") is None and M.manual(root22, "2000001", "2030/1/18") == ("2030-01-18", "2030/1/18"))
r22 = {x["no"]: x for x in M.run(root22, "t")["nr"]["rows"]}
chk("手で入れる回答: 状態と印(希望日より前なら、間に合う)", r22["2000001"]["status"] == "NEW" and r22["2000001"]["a"]["manual"] and r22["2000001"]["a"]["ans"] == "2030-01-18" and "LATE" not in r22["2000001"]["flags"] and r22["2000002"]["status"] == "NOANS", r22["2000001"])
M.manual(root22, "2000001", "2030/2/1"); r22 = {x["no"]: x for x in M.run(root22, "t")["nr"]["rows"]}
chk("手で入れる回答: 希望日より後なら『間に合わない』。消すと『回答なし』に戻る", "LATE" in r22["2000001"]["flags"] and M.manual(root22, "2000001", "") == ("", "") and {x["no"]: x for x in M.run(root22, "t")["nr"]["rows"]}["2000001"]["status"] == "NOANS")
M.manual(root22, "2000002", "", fin=True, src="メール 12/19 山田"); M.manual(root22, "2000002", "2030/1/24", src="メール 12/10 山田")
r22 = {x["no"]: x for x in M.run(root22, "t")["nr"]["rows"]}
chk("作業完了の印: 日付とは別に付く。回答の出どころ(メール)も残る", r22["2000002"]["fin"] and "FIN" in r22["2000002"]["flags"] and r22["2000002"]["a"]["ans"] == "2030-01-24" and "メール 12/10" in r22["2000002"]["a"]["file"], r22["2000002"])
M.manual(root22, "2000002", "", fin=False); M.manual(root22, "2000002", "")
chk("作業完了の印: 外せる。日付も消すと、元どおり", {x["no"]: x for x in M.run(root22, "t")["nr"]["rows"]}["2000002"]["flags"] == [] or "FIN" not in {x["no"]: x for x in M.run(root22, "t")["nr"]["rows"]}["2000002"]["flags"])

# ---- 京セラの見積依頼(Web-EDI の TSV・画面)を読む ----
tp = os.path.join(tmp, "irai.tsv")
with open(tp, "w", encoding="cp932", newline="") as fh:
    fh.write("No.\t見積依頼年月日\t見積依頼番号\t発注者名\t納入先名\t品名(品名仕様)\t見積依頼数量\t希望納期(自)\t希望納期(至)\r\n")
    fh.write("1\t2029/12/04\t10078500021\t乙工場\tA棟(無形品)\t3号機 表示器取付\t1.000\t2029/12/10\t2029/12/14\r\n2\t2029/12/04\t10078500022\t乙工場\tB棟\t5号炉 点検\t1.000\t\t2029/12/20\r\n")
it, nt = M.read_tokusoku(tp); kk = {x["kno"]: x for x in it}
chk("見積依頼(TSV): 番号・希望納期(至)・品名を、見出しから読む", sorted(kk) == ["10078500021", "10078500022"] and kk["10078500021"]["want"] == "2029-12-14" and kk["10078500021"]["name"] == "3号機 表示器取付" and kk["10078500022"]["want"] == "2029-12-20" and kk["10078500021"]["kind"] == "irai", it)
tp2 = os.path.join(tmp, "irai2.txt")
with open(tp2, "w", encoding="utf-8") as fh: fh.write("2029/12/04\t10078500023\t乙工場\t7号機 配線工事\t1\t2029/12/25\n")
it, nt = M.read_tokusoku(tp2)
chk("見積依頼(見出しの無い表): 行ごとに、番号・あとの日付・いちばん長い言葉を拾う", len(it) == 1 and it[0]["kno"] == "10078500023" and it[0]["want"] == "2029-12-25" and "配線工事" in it[0]["name"], it)
ip = os.path.join(tmp, "irai.pdf")
doc_pdf(ip, [(300, 40, "見積依頼情報一覧(新着)"), (40, 110, "見積依頼番号"), (300, 110, "品名"), (600, 110, "希望納期"), (40, 140, "2029/12/04"), (140, 140, "10078500024"), (300, 140, "8号機 電圧表示形取付"), (600, 140, "2029/12/14")])
it, nt = M.read_tokusoku(ip)
chk("見積依頼(画面): 依頼日と希望納期が並ぶ行は、あとの日付が希望納期。種類は『見積依頼』", len(it) == 1 and it[0]["want"] == "2029-12-14" and it[0]["kind"] == "irai", it)
chk("督促のFAXは、種類が『督促』", all(x["kind"] == "tokusoku" for x in M.read_tokusoku(os.path.join(kd21, "督促.pdf"))[0]))

# ---- 前の回答を、3回分まで覚える ----
for d in ("2030/2/3", "2030/2/4", "2030/2/5", "2030/2/6"):
    with open(os.path.join(ad4, "乙電機 回答.csv"), "w", encoding="cp932", newline="") as fh:
        w = csv.writer(fh); w.writerow(["型式", "数量", "回答納期"]); w.writerow(["ZZ-9", 3, d])
    r = M.run(root4, "t")["nr"]
h = {x["no"]: x for x in r["rows"]}["1000005"]["a"]
chk("前の回答を3回分", [x["v"] for x in h["hist"]] == ["2030-02-03", "2030-02-04", "2030-02-05"] and h["ans"] == "2030-02-06", h["hist"])

# ---- 番号なし(型式と個数だけ) ----
root2 = os.path.join(tmp, "v2"); ad2 = build(root2, ORD)
with open(os.path.join(ad2, "番号なし.csv"), "w", encoding="cp932", newline="") as f:
    w = csv.writer(f); w.writerow(["型式", "数量", "回答納期"]); w.writerow(["KK-7 100V", 4, "2030/3/5"]); w.writerow(["XX-NONE", 1, "2030/3/5"])
r = M.run(root2, "t", keep=False)["nr"]; by = {x["no"]: x for x in r["rows"]}
chk("番号なし: 型式と個数で結ぶ(確かめる印つき)", by["1000007"]["status"] == "NEW" and "CHECK" in by["1000007"]["flags"], by["1000007"])
chk("番号なし: 当てはまらない回答は、黙って捨てない", len(r["miss"]) == 1, r["miss"])

shutil.rmtree(tmp, ignore_errors=True)
print("ALL OK" if ok else "FAILED"); sys.exit(0 if ok else 1)
