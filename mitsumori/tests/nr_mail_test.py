# -*- coding: utf-8 -*-
"""nr_mail(Outlook のメール → 注文の回答の案)の試験。メールは全部 作り物。Outlook そのものは、ここでは動かさない"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import nr_mail as N

ok = True
def chk(name, cond, show=None):
    global ok
    print(("OK  " if cond else "NG  ") + name + ("" if cond or show is None else f"  → {show}"))
    ok = ok and bool(cond)

def O(no, sup, model, memo="", cno="", want="2030/1/20"):
    return {"no": no, "sup": sup, "model": model, "memo": memo, "cno": cno, "want_s": want, "ans_s": "", "qty": 1}

ORD = [O("2000001", "丁設備", "作業費", "3号機 表示器取付", "10078500011"), O("2000002", "丁設備", "作業費", "5号炉 圧力計取付工事", "10078500012"),
       O("2000003", "(株)戊メンテ", "作業費", "NC研磨機 吐出口改造"), O("2000004", "甲商事", "AB-100 3P 10A")]
def MAIL(i, frm, addr, subj, body, att=(), at="2029-12-04 10:51"):
    return {"id": f"ID{i}", "at": at, "from": frm, "addr": addr, "subject": subj, "body": body, "att": list(att)}

# 引用は読まない / 日付は『納期・完了・予定』の行だけ
b = "お世話になります。\n3号機の件、作業完了は 12月18日 の予定です。\n請求書は 12/25 発行日 です。\n\n-----Original Message-----\n希望納期 12/10 でお願いします。納期回答ください。"
d = N.mail_dates(N.own_text(b), "2029-12-04 10:00")
chk("日付: 『完了…予定』の行の日付だけを拾う(引用・発行日は拾わない)", [x[0] for x in d] == ["2029-12-18"], d)
chk("日付: 12月のメールの『1/12 納入予定』は、翌年", [x[0] for x in N.mail_dates("1/12 納入予定です", "2029-12-20 09:00")] == ["2030-01-12"])
chk("日付: 過ぎた日付は、回答にしない", N.mail_dates("11/1 に出荷しました", "2029-12-20 09:00") == [])

mem = {"senders": {}, "done": {}}
ms = [MAIL(1, "山田 太郎", "yamada@tei-setsubi.example", "Re: ご依頼の件", "3号機 表示器取付 の件、12/18 完了予定です。\n\n丁設備 山田"),
      MAIL(2, "m.s", "ms@bo-mente.example", "【急ぎ】見積書作成依頼", "見積書をお送りします。\n\n㈱戊メンテ 新川", att=["1947 NC研磨機吐出口改造.pdf"]),
      MAIL(3, "通販サイト", "order@shop.example", "ご注文の確認", "12/10 お届け予定です"),
      MAIL(4, "だれか", "x@other.example", "納期のご連絡", "注文番号 551-2000004 は 12/20 出荷予定です。"),
      MAIL(5, "山田 太郎", "yamada@tei-setsubi.example", "年末のごあいさつ", "本年もお世話になりました。\n丁設備 山田")]
r = N.suggest(ms, ORD, mem); by = {x["id"]: x for x in r["items"]}
chk("仕入先: 署名の会社名から分かる / 物件名で注文を1つに絞る / 日付の案", by["ID1"]["sup"] == "丁設備" and [c["no"] for c in by["ID1"]["cands"]] == ["2000001"] and by["ID1"]["dates"][0]["ans"] == "2029-12-18", by.get("ID1"))
chk("添付の名前の物件名で結ぶ((株)・㈱の違いは無視)。日付が無くても、案として出す", by["ID2"]["sup"] == "(株)戊メンテ" and [c["no"] for c in by["ID2"]["cands"]] == ["2000003"] and by["ID2"]["dates"] == [], by.get("ID2"))
chk("関係ない差出人は、中身を出さない(名前と通数だけ)", "ID3" not in by and any(u["addr"] == "order@shop.example" and u["n"] == 1 for u in r["unknown"]) and all("body" not in u for u in r["unknown"]))
chk("知らない差出人でも、こちらの注番があれば結ぶ", by["ID4"]["cands"][0]["no"] == "2000004" and by["ID4"]["cands"][0]["how"] == "注番" and by["ID4"]["sup"] == "甲商事", by.get("ID4"))
chk("仕入先からでも、注文にも日付にも当たらないメール(あいさつ)は出さない", "ID5" not in by)
chk("本文は、結果に入れない(件名・添付の名前・日付の行だけ)", all("body" not in x for x in r["items"]))

# 覚え: 差出人 → 仕入先 / 片づけたメール
tmp = tempfile.mkdtemp()
chk("覚える: 差出人 → 仕入先(同じ会社のアドレス全部)", N.set_sender(tmp, "Order@Shop.example", "甲商事", whole=True) and N.mem_load(tmp)["senders"] == {"@shop.example": "甲商事"})
r2 = N.suggest(ms + [MAIL(6, "別の人", "b@shop.example", "納期", "AB-100 3P 10A は 12/22 入荷予定")], ORD, N.mem_load(tmp)); by2 = {x["id"]: x for x in r2["items"]}
chk("覚えた差出人: 次からは仕入先として読む(型式で結ぶ)", by2["ID6"]["sup"] == "甲商事" and by2["ID6"]["cands"][0]["no"] == "2000004" and by2["ID6"]["cands"][0]["how"] == "型式" and by2["ID6"]["dates"][0]["ans"] == "2029-12-22", by2.get("ID6"))
N.set_done(tmp, "ID1")
chk("片づけたメールは、次から出さない", "ID1" not in {x["id"] for x in N.suggest(ms, ORD, N.mem_load(tmp))["items"]})
ms_, er_ = N.fetch(1)
print("fetch →", len(ms_), er_)
chk("Outlook の無い所では、落ちずに理由を返す", er_ != "" or isinstance(ms_, list))
# Windows(Outlook なし)では、PowerShell の中まで実行されて、理由つきで返ること(= 呼び出し方そのものの試験。何も返らないのは不合格)
chk("Windows: PowerShell のスクリプトが実際に動き、理由つきで返る", (not sys.platform.startswith("win")) or er_ == "" or ("くわしく" in er_ and "何も返ってきませんでした" not in er_), er_)
chk("よくある原因を、ふつうの言葉にする", "従来版" in N._why("", "80040154") and "管理者" in N._why("x", "80080005") and N._why("なにか", "12345678") == "")
# 言い方が違っても、人が1回 結びつけたら、同じやり取りは次から同じ注文
m7 = dict(MAIL(7, "山田 太郎", "yamada@tei-setsubi.example", "ハイテク煙突の件", "来週 伺います。12/19 作業予定です。\n丁設備 山田"), conv="CONV-A")
r = N.suggest([m7], ORD, N.mem_load(tmp)); x = r["items"][0]
chk("言い方が違うメール: 注文は決めない(その仕入先の注文を、選べるように並べる)", x["cands"] == [] and [o["no"] for o in x["open"]] == ["2000001", "2000002"] and x["key"] == "c:CONV-A" and not x["linked"], x)
N.set_link(tmp, x["key"], "2000002")
m8 = dict(MAIL(8, "山田 太郎", "yamada@tei-setsubi.example", "RE: ハイテク煙突の件", "作業は終わりました。\n丁設備 山田", at="2029-12-19 17:00"), conv="CONV-A")
x = N.suggest([m8], ORD, N.mem_load(tmp))["items"][0]
chk("結びつけを覚える: 同じやり取りの続きは、同じ注文。『終わりました』は完了の連絡として出す", x["linked"] and x["cands"][0]["no"] == "2000002" and x["cands"][0]["how"] == "前に結びつけた" and "終わりました" in x["fin"], x)
chk("完了の言い方: 『完了予定』『完了しますか』は、完了ではない", N.is_fin("12/18 完了予定です") == "" and N.is_fin("作業は完了しましたか") == "" and N.is_fin("本日、取付完了しました") != "" and N.is_fin("修理済みです") != "")
chk("会話の番号が無いときは、差出人 + 件名(Re: を外す)で見分ける", N.thread_key(MAIL(9, "a", "A@x.example", "RE: Re：煙突 の件", "")) == N.thread_key(MAIL(10, "a", "a@x.example", "煙突の件", "")))
N.set_link(tmp, N.subj_key(m7, "丁設備"), "2000002")
m12 = dict(MAIL(12, "山田 花子", "hanako@tei-setsubi.example", "ハイテク煙突の件", "部品が届きました。12/21 作業予定です。\n丁設備 山田", at="2029-12-20 09:00"), conv="CONV-NEW")
x = N.suggest([m12], ORD, N.mem_load(tmp))["items"][0]
chk("新しいメール(返信でない・同じ会社の別の人)でも、件名が同じなら、同じ注文", x["linked"] and x["cands"][0]["no"] == "2000002" and "件名が同じ" in x["cands"][0]["how"], x)
m13 = dict(MAIL(13, "山田 太郎", "yamada@tei-setsubi.example", "別の煙突の件", "12/25 作業予定です。\n丁設備 山田"), conv="CONV-X")
chk("件名が違えば、勝手に同じ注文にしない", not N.suggest([m13], ORD, N.mem_load(tmp))["items"][0]["linked"])
chk("件名が空のメールは、件名では結ばない", N.subj_key(MAIL(14, "a", "a@x.example", "RE: ", ""), "丁設備") == "")
# 言い方が少し違う / 引用の中の注番 / 番号(号機・号炉)
OR2 = [dict(O("2000011", "丁設備", "作業費", "スーパーハイパー煙突 修理"), want="2030-01-20"), dict(O("2000012", "丁設備", "作業費", "3号機 表示器取付"), want="2030-01-20"), dict(O("2000013", "丁設備", "作業費", "5号機 表示器取付"), want="2030-01-20")]
x = N.suggest([MAIL(20, "山田", "y@tei.example", "ご連絡", "ハイパー煙突の修理ですが、12/18 に伺う予定です。\n丁設備")], OR2, {"senders": {}, "done": {}})["items"][0]
chk("言い方が少し違う(スーパーハイパー煙突 ⇔ ハイパー煙突): いちばん近い1件を、確かめる案として出す", x["cands"][0]["no"] == "2000011" and "似ている" in x["cands"][0]["how"] and x["open"][0]["no"] == "2000011", x)
x = N.suggest([MAIL(21, "山田", "y@tei.example", "表示器の件", "5号機の表示器は 12/20 取付予定です。\n丁設備")], OR2, {"senders": {}, "done": {}})["items"][0]
chk("似た物件が2つ(3号機・5号機): 号機の番号が合う方を案にする", x["cands"][0]["no"] == "2000013", x)
x = N.suggest([MAIL(22, "山田", "y@tei.example", "表示器の件", "表示器は 12/20 取付予定です。\n丁設備")], OR2, {"senders": {}, "done": {}})["items"][0]
chk("似た物件が2つで、どちらとも言えないときは、決めない(人が選ぶ)", x["cands"] == [] and len(x["open"]) == 3, x)
x = N.suggest([MAIL(23, "山田", "y@tei.example", "RE: ご依頼", "承知しました。12/22 に伺う予定です。\n丁設備\n\n-----Original Message-----\n注文番号 551-2000012 の件、納期を教えてください。")], OR2, {"senders": {}, "done": {}})["items"][0]
chk("返信に引用された こちらの依頼の注番で結ぶ(日付は、相手が書いた部分からだけ)", x["cands"][0]["no"] == "2000012" and "引用" in x["cands"][0]["how"] and [d["ans"] for d in x["dates"]] == ["2029-12-22"], x)
N.count(tmp, True); N.count(tmp, False); N.count(tmp, False)
chk("数える: 案どおり / 自分で選んだ", list(N.mem_load(tmp)["stats"].values())[-1] == {"auto": 1, "pick": 2})
one = [O("2000009", "己工業", "作業費", "なにかの工事")]
x = N.suggest([MAIL(11, "己", "k@ki.example", "ご連絡", "12/22 に伺う予定です。\n己工業")], one, {"senders": {}, "done": {}})["items"][0]
chk("その仕入先の注文が1件だけなら、それを案にする", x["cands"][0]["no"] == "2000009" and "1件だけ" in x["cands"][0]["how"], x)
print("ALL OK" if ok else "FAILED"); sys.exit(0 if ok else 1)
