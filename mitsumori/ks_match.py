# -*- coding: utf-8 -*-
"""京セラ用の照合(注文番号を鍵に、金額まで合わせる)。

本物の書類(自社の請求書 / 京セラの検収明細表 / 販売管理の売上明細CSV)で分かったこと:
  ・同じ注文番号が、複数の行に分かれることがある(京セラの SEQ 008・009=分納、自社のセット品の0円の内訳の行)。
  ・数量と単価の書き方が、会社で違うことがある(自社 104時間×3,500円 / 京セラ 1式×364,000円)。金額は同じ。
  ・自社の行の注文番号が、空だったり、書き間違っていたりする。そのときは、相手側に『同じ金額で、番号だけ違う行』が残る。
だから、次の順で比べる:
  ① 注文番号ごとに、両方の行を集める。0円の行は、内訳として、OK。
  ② 行を1対1に組む(数量・単価・金額が同じ → 金額が同じ → 残りは順番)。金額が同じなら一致。行の分け方が違っても、注文番号の合計が同じなら一致。
  ③ 片方にしか無い行どうしを、『金額が同じ』で突き合わせ、『注文番号が違う(または空)』として知らせる。品名の近さ・番号の近さで、相手を選ぶ。
  ④ それでも相手が無い行は、『こちらにだけある』。
結果の形は、qo_engine.build と同じ: [(左の書類, 右の書類, 理由, 結果の一覧, 比べた項目, 比べなかった項目)]"""
import mc_core as C
import qo_engine as Q


def _f(v):
    if v is None: return "―"
    return f"{v:,.2f}".rstrip("0").rstrip(".") if isinstance(v, float) and v != int(v) else f"{int(v):,}"


def _zero(r):
    return (r.get("amount") or 0) == 0 and (r.get("price") or 0) == 0


def _label(r):
    return f"{r.get('model_raw') or '(注文番号なし)'} {(r.get('name') or '')[:14]}".strip()


def _amt_eq(a, b):
    return a is not None and b is not None and abs(a - b) < 0.5


def build(lefts, rights, labels):
    LA, LB = labels
    L = [(d, r) for d in lefts for r in (getattr(d, "rows", None) or [])]
    R = [(d, r) for d in rights for r in (getattr(d, "rows", None) or [])]
    if not lefts or not rights: return []
    res = []   # (左の書類|None, 右の書類|None, 結果)
    def out(ld, rd, st, lr, rr, msg, checks=None):
        ocr = any(x is not None and x.src == "ocr" for x in (ld, rd))
        probs = list((lr or {}).get("problems", [])) + list((rr or {}).get("problems", []))
        if ocr:   # 画像から読んだ書類は、断定しない
            st = {"OK": "OK_IMG", "DIFF": "REVIEW"}.get(st, st)
        if probs and st == "OK":
            st = "REVIEW"; msg = (msg + " / " if msg else "") + "読み取りに自信がない: " + " / ".join(dict.fromkeys(probs))
        res.append((ld, rd, {"status": st, "model": _label(lr or rr), "msg": msg, "qrow": lr, "orow": rr, "checks": checks or []}))

    def checks_of(lr, rr, kind="一致"):
        ck = [("注文番号", "ok" if kind == "一致" else "ng", kind)]
        ns = Q.name_sim(lr.get("name"), rr.get("name"))
        ck.append(("品名", "na" if ns is None else ("ok" if ns >= Q.NAME_NG else "na"), "読み取れず/短すぎる" if ns is None else ("近い" if ns >= Q.NAME_NG else f"書き方が違う({LA}「{(lr.get('name') or '')[:16]}」/ {LB}「{(rr.get('name') or '')[:16]}」)")))
        for k, lab in (("qty", "個数"), ("price", "単価"), ("amount", "金額")):
            a, b = lr.get(k), rr.get(k)
            same = a is not None and b is not None and abs(a - b) < (0.5 if k == "amount" else 1e-9)
            ck.append((lab, "ok" if same else ("ng" if k == "amount" else "na"), "一致" if same else f"{LA} {_f(a)} / {LB} {_f(b)}"))
        return ck

    def pair_msg(lr, rr):
        """金額が同じ1組。数量・単価の書き方が違えば、添える"""
        if lr.get("qty") == rr.get("qty") and lr.get("price") == rr.get("price"): return ""
        return f"金額は同じ({_f(lr.get('amount'))}円)。数量・単価の書き方だけが違う: {LA} {_f(lr.get('qty'))}×{_f(lr.get('price'))} / {LB} {_f(rr.get('qty'))}×{_f(rr.get('price'))}"

    gl, gr = {}, {}
    for d, r in L: gl.setdefault(r.get("model_raw") or "", []).append((d, r))
    for d, r in R: gr.setdefault(r.get("model_raw") or "", []).append((d, r))
    poolL, poolR = list(gl.pop("", [])), list(gr.pop("", []))   # 注文番号が無い行
    for key in sorted(set(gl) | set(gr)):
        A, B = list(gl.get(key, [])), list(gr.get(key, []))
        if not A or not B:
            (poolL if A else poolR).extend(A or B); continue
        zA = [x for x in A if _zero(x[1])]; zB = [x for x in B if _zero(x[1])]
        A = [x for x in A if not _zero(x[1])]; B = [x for x in B if not _zero(x[1])]
        for d, r in zA: out(d, B[0][0] if B else (zB[0][0] if zB else rights[0]), "OK", r, None, "0円の内訳の行(セット品の部品など)。請求の金額には、影響しません")
        for d, r in zB: out(A[0][0] if A else (zA[0][0] if zA else lefts[0]), d, "OK", None, r, "0円の内訳の行(セット品の部品など)。請求の金額には、影響しません")
        if not A or not B:
            (poolL if A else poolR).extend(A or B); continue
        sa = sum(x[1].get("amount") or 0 for x in A); sb = sum(x[1].get("amount") or 0 for x in B)
        pairs = []; ua, ub = list(A), list(B)
        for test in (lambda a, b: a.get("qty") == b.get("qty") and a.get("price") == b.get("price") and _amt_eq(a.get("amount"), b.get("amount")),
                     lambda a, b: _amt_eq(a.get("amount"), b.get("amount"))):
            for xa in list(ua):
                for xb in list(ub):
                    if test(xa[1], xb[1]): pairs.append((xa, xb)); ua.remove(xa); ub.remove(xb); break
        total_ok = _amt_eq(sa, sb)
        split_note = f"この注文番号は、{LA} {len(A)}行 / {LB} {len(B)}行。合計は同じ({_f(sa)}円)" if (len(A) != 1 or len(B) != 1) else ""
        for xa, xb in pairs:
            m = pair_msg(xa[1], xb[1])
            if (len(A) > 1 or len(B) > 1) and total_ok and (ua or ub): m = (m + " / " if m else "") + split_note
            out(xa[0], xb[0], "OK", xa[1], xb[1], m, checks_of(xa[1], xb[1]))
        if total_ok:   # 行の分け方が違うだけ(合計は同じ)
            for i in range(max(len(ua), len(ub))):
                xa = ua[i] if i < len(ua) else None; xb = ub[i] if i < len(ub) else None
                out(xa[0] if xa else (xb and A[0][0]), xb[0] if xb else B[0][0], "OK", xa and xa[1], xb and xb[1], "行の分け方が違うだけ。" + split_note)
        elif len(ua) == len(ub) == 1 and not pairs:   # 1行ずつで、金額が違う
            xa, xb = ua[0], ub[0]; da = (xa[1].get("amount") or 0) - (xb[1].get("amount") or 0)
            out(xa[0], xb[0], "DIFF", xa[1], xb[1], f"金額が違う: {LA} {_f(xa[1].get('amount'))}円 ⇔ {LB} {_f(xb[1].get('amount'))}円(差 {_f(abs(da))}円。{LA if da > 0 else LB}のほうが多い)" + (f" / 個数: {LA} {_f(xa[1].get('qty'))} ⇔ {LB} {_f(xb[1].get('qty'))}" if xa[1].get("qty") != xb[1].get("qty") else "") + (f" / 単価: {LA} {_f(xa[1].get('price'))} ⇔ {LB} {_f(xb[1].get('price'))}" if xa[1].get("price") != xb[1].get("price") else ""), checks_of(xa[1], xb[1]))
        else:   # 余った行は、ほかの注文番号の行と、金額で突き合わせる(番号の書き間違いの可能性)
            for x in ua: x[1]["_grp"] = (key, sa, sb, len(A), len(B))
            for x in ub: x[1]["_grp"] = (key, sa, sb, len(A), len(B))
            poolL.extend(ua); poolR.extend(ub)
    # ③ 片方にしか無い行どうしを、金額で突き合わせる
    cand = []
    for i, (da, ra) in enumerate(poolL):
        if _zero(ra): continue
        for j, (db, rb) in enumerate(poolR):
            if _zero(rb) or not _amt_eq(ra.get("amount"), rb.get("amount")): continue
            ns = Q.name_sim(ra.get("name"), rb.get("name")) or 0.0
            ka, kb = ra.get("model_raw") or "", rb.get("model_raw") or ""
            lv = C.lev(ka, kb) if ka and kb else 9
            sc = ns * 10 + (6 if lv <= 2 else 3 if lv <= 4 else 0) + (2 if ra.get("qty") == rb.get("qty") else 0)
            cand.append((sc, i, j))
    cand.sort(reverse=True)
    usedL, usedR = set(), set()
    nL = {}; nR = {}
    for sc, i, j in cand: nL[i] = nL.get(i, 0) + 1; nR[j] = nR.get(j, 0) + 1
    for sc, i, j in cand:
        if i in usedL or j in usedR: continue
        usedL.add(i); usedR.add(j)
        (da, ra), (db, rb) = poolL[i], poolR[j]
        ka, kb = ra.get("model_raw") or "", rb.get("model_raw") or ""
        ns = Q.name_sim(ra.get("name"), rb.get("name"))
        weak = (ns is None or ns < Q.NAME_NG) and (nL[i] > 1 or nR[j] > 1) and not (ka and kb and C.lev(ka, kb) <= 2)   # 同じ金額の候補が、ほかにもあって、品名も番号も近くない → 断定しない
        if not ka and not kb:   # どちらの書類でも、注文番号が空の行(同じ金額)
            both_ok = ns is not None and ns >= 0.5 and not weak
            out(da, db, "REVIEW", ra, rb, f"どちらの書類でも、この行に、注文番号が書かれていない(金額 {_f(ra.get('amount'))}円は同じ" + ("、品名も近い" if both_ok else "") + ")。注文番号を、書類に入れてください", checks_of(ra, rb, "両方とも空"))
            continue
        if not ka: head = f"{LA}の行に、注文番号が書かれていない。{LB}の、同じ金額の行は、注文番号 {kb}「{(rb.get('name') or '')[:20]}」"
        elif not kb: head = f"{LB}の行に、注文番号が書かれていない。{LA}の、同じ金額の行は、注文番号 {ka}「{(ra.get('name') or '')[:20]}」"
        else: head = f"注文番号が違う: {LA} {ka} ⇔ {LB} {kb}。金額({_f(ra.get('amount'))}円)は同じ。どちらかの番号の、書き間違いの可能性"
        if ra.get("_grp"): head += f"({LA}では、{ka} が {ra['_grp'][3]}行ある。{LB}は {ra['_grp'][4]}行)"
        out(da, db, "REVIEW" if weak else "DIFF", ra, rb, head + ("。※同じ金額の行が、ほかにもあるので、相手は、目で確かめてください" if weak else ""), checks_of(ra, rb, f"違う({ka or '空'} / {kb or '空'})"))
    # ④ 相手が無い行
    mainR = rights[0]; mainL = lefts[0]
    for i, (da, ra) in enumerate(poolL):
        if i in usedL: continue
        if _zero(ra): out(da, mainR, "OK", ra, None, "0円の内訳の行(セット品の部品など)。請求の金額には、影響しません"); continue
        g = ra.get("_grp")
        out(da, mainR, "DIFF", ra, None, (f"注文番号 {g[0]} の合計が合わない({LA} {g[3]}行 合計 {_f(g[1])}円 / {LB} {g[4]}行 合計 {_f(g[2])}円)。{LA}の、この行の相手が無い" if g else f"{LA}にだけある({LB}に、この注文番号も、同じ金額の行も無い)。金額 {_f(ra.get('amount'))}円。検収が、翌月に回っていないか、確認してください"))
    for j, (db, rb) in enumerate(poolR):
        if j in usedR: continue
        if _zero(rb): out(mainL, db, "OK", None, rb, "0円の内訳の行(セット品の部品など)。請求の金額には、影響しません"); continue
        g = rb.get("_grp")
        out(mainL, db, "DIFF", None, rb, (f"注文番号 {g[0]} の合計が合わない({LA} {g[3]}行 合計 {_f(g[1])}円 / {LB} {g[4]}行 合計 {_f(g[2])}円)。{LB}の、この行の相手が無い" if g else f"{LB}にだけある({LA}に、この注文番号も、同じ金額の行も無い)。金額 {_f(rb.get('amount'))}円。請求もれが無いか、確認してください"))
    for d, r in L + R: r.pop("_grp", None)
    # 書類の組ごとに、まとめる
    tl = sum(r.get("amount") or 0 for d, r in L); tr_ = sum(r.get("amount") or 0 for d, r in R)
    tot = f"金額の合計: {LA} {_f(tl)}円({len(L)}行) / {LB} {_f(tr_)}円({len(R)}行)" + ("。合計は一致" if _amt_eq(tl, tr_) else f"。差 {_f(abs(tl - tr_))}円({LA if tl > tr_ else LB}のほうが多い)")
    groups = {}
    for ld, rd, r in res: groups.setdefault((id(ld), id(rd)), [ld, rd, []])[2].append(r)
    order = {"DIFF": 0, "REVIEW": 1, "OK_IMG": 2, "OK": 3}
    outp = []
    for ld, rd, rs in groups.values():
        rs.sort(key=lambda r: order.get(r["status"], 9))
        nd = sum(1 for r in rs if r["status"] == "DIFF")
        why = f"{len(rs)}件を比べた(根拠: 注文番号。番号が違う・空の行は、金額で相手を探した)。違い {nd}件。{tot}"
        outp.append((ld, rd, why, rs, ["注文番号", "品名", "個数", "単価", "金額"], []))
    return outp
