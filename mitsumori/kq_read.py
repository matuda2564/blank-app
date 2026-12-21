"""見積を作る(京セラへ出す額): 下請けの見積(PDF・写真・Excel)を読んで、明細の名前と金額を取り出す。
読み取りは、このパソコンの中だけ(既存の読み取り mc_core.read_doc を使う。外へも AI へも送らない)。

戻すもの:
  rows   … [{name, qty, price, amount, sure}]  amount が読めない行は amount=None(画面で赤く出す)
  check  … 明細の合計と、書類に書いてある 小計・合計 が合うか(ok / ng / none)
  match  … 書類の会社名が、登録した率の会社のどれかに当たれば、その名前(当たらなければ None)
"""
import re, unicodedata
import mc_core as C
import qo_engine as Q

_ENDS = ("以下余白", "備考", "振込", "特記事項", "お支払", "支払条件")   # 表の終わり(小計・合計では止めない: 節ごとの小計や、小計の後の値引きも読むため)
_NEG = re.compile(r"^[-−－▲△]\s*([\d,，]+(?:\.\d+)?)\s*円?$|^[(（]\s*([\d,，]+(?:\.\d+)?)\s*[)）]$")
_SUMMARY = re.compile(r"小計|合計|総計|総額|見積金額|税込|税抜|頁計")
_TAX = re.compile(r"消費税|税額")


def _carry_header(lines):
    """2ページ目から見出し(品名・数量…)が無い見積は多い。前のページの見出しを、そのページの先頭に写して読めるようにする"""
    hdr, out = None, []
    for pg in sorted({L.get("page", 0) for L in lines}):
        pl = [L for L in lines if L.get("page", 0) == pg]
        h = next((L for L in pl if ("数量" in C.norm(L["text"]) or ("数" in L["text"] and "量" in L["text"])) and L.get("toks")), None)
        if h is None and hdr is not None and pl:
            y = min(L["y0"] for L in pl) - 20
            out.append(dict(hdr, page=pg, y0=y, y1=y + (hdr["y1"] - hdr["y0"])))
        hdr = h or hdr
        out += pl
    return out


_NUMHDR = (("qty", ("数量", "個数")), ("price", ("単価",)), ("amount", ("金額",)))


def _realign(lines):
    """見出しは左寄せ・数字は右寄せ、の見積は多い。そのままだと短い数字(180 など)が右の列(金額)に寄って読まれる。
    数字の右端がそろう位置を列ごとに探し、見つかった列は、見出しの位置をその右端に合わせる(見つからなければ、そのまま)"""
    out = list(lines)
    for pg in sorted({L.get("page", 0) for L in lines}):
        idx = [i for i, L in enumerate(out) if L.get("page", 0) == pg]
        hi = next((i for i in idx if out[i].get("toks") and any(w in C.norm(out[i]["text"]) for w in ("数量", "個数")) and ("単価" in C.norm(out[i]["text"]) or "金額" in C.norm(out[i]["text"]))), None)
        if hi is None: continue
        H = out[hi]; cols = []
        for j, (t, a, b) in enumerate(H["toks"]):
            nt = C.norm(t)
            for k, ws in _NUMHDR:
                if any(w == nt for w in ws): cols.append((a, j, k))
        if not cols: continue
        cols.sort(); qa = cols[0][0]
        ends = []
        for i in idx:
            L = out[i]
            if L["y0"] <= H["y0"]: continue
            for t, a, b in L.get("toks") or []:
                if b > qa - 2 and C.to_num(t)[0] is not None: ends.append((b, b - a))
        ends.sort(); cl = []
        for b, w in ends:
            if cl and b - cl[-1][-1][0] <= 3: cl[-1].append((b, w))
            else: cl.append([(b, w)])
        cl = [c for c in cl if len(c) >= 2]
        toks = list(H["toks"]); moved = False
        for n, (a, j, k) in enumerate(cols):
            nxt = cols[n + 1][0] if n + 1 < len(cols) else 1e9
            cand = [c for c in cl if a < max(x for x, _ in c) <= nxt]
            if not cand: continue
            c = max(cand, key=len); x1 = max(x for x, _ in c)
            toks[j] = (toks[j][0], toks[j][1], x1); moved = True   # 見出しの左端〜数字の右端=その列のます目(中心がます目の真ん中に来る)
        if moved: out[hi] = dict(H, toks=toks)
    return out


def _unneg(lines):
    """値引き(-3,000 / △3,000 / ▲3,000 / (3,000))は、読み取りが負の数を読まないので、正の数に直して読み、あとで負に戻す"""
    out, neg = [], set()
    for L in lines:
        tk = L.get("toks") or []; nt = []; hit = False
        for t, a, b in tk:
            m = _NEG.match(unicodedata.normalize("NFKC", t).strip())
            if m: nt.append(((m.group(1) or m.group(2)), a, b)); hit = True
            else: nt.append((t, a, b))
        if hit: L = dict(L, toks=nt); neg.add((L.get("page", 0), L["text"]))
        out.append(L)
    return out, neg


def _amount(r):
    if r.get("amount") is not None: return r["amount"]
    if r.get("qty") and r.get("price") is not None: return r["qty"] * r["price"]
    return None


def _labels(rows):
    """左の文字を明細の名前にする。先頭の行番号(1, 2, 3 … と順に並ぶものだけ)は外す(2.5sq・3相 のような名前の数字は残す)"""
    out, k = [], 1
    for r in rows:
        t = re.sub(r"[\t\r\n\u2028\u2029]+", " ", ((r.get("left") or "").strip() or (r.get("name") or "") or (r.get("model_raw") or ""))).strip()
        m = re.match(r"^\s*(?:No\.?\s*)?(\d{1,3})(?:[.)](?!\d)\s*|\s+)", t)
        if m and int(m.group(1)) == k and not re.match(r"^\s*\d+\.\d", t):
            t = t[m.end():].strip(); k += 1
        out.append((t or "(名前なし)")[:80])
    return out


def _pick_company(d, rate_names):
    """書類の会社名を、登録した率の会社に当てる。宛先(御中の会社)は除く。似ているだけ・同点のときは選ばず、候補を返す"""
    selfs = Q.learn_self([d])
    names = [n for n in Q.names_in(d) if not any(Q.nsim(n, s) >= 0.9 for s in selfs)]
    score = {}
    for n in names:
        for rn in rate_names:
            score[rn] = max(score.get(rn, 0.0), Q.nsim(n, rn))
    ranked = sorted(((v, rn) for rn, v in score.items() if v >= 0.7), reverse=True)
    match = None
    if ranked and ranked[0][0] >= 0.95 and (len(ranked) == 1 or ranked[1][0] < ranked[0][0] - 0.05):
        match = ranked[0][1]
    return match, [rn for _, rn in ranked][:4], names[:5]


def extract(d, rate_names=()):
    rows, neg = [], set()
    if d.lines:
        lines, neg = _unneg(_carry_header(_realign(d.lines)))
        rows, _found = C.item_rows(lines, end_words=_ENDS, loose=True)
    from_lines = bool(rows)
    if not rows and d.rows: rows = d.rows   # Excel や、列の位置で取れなかった書類は、ふつうの読み取りの行
    items, sums, tax, warn = [], [], None, []
    for r, name in zip(rows, _labels(rows)):
        a = _amount(r); key = C.norm(name)
        if (r.get("page", 0), r.get("raw")) in neg and a is not None: a = -abs(a)
        if r.get("qty") is None and r.get("price") is None and a is not None:
            # 小計・消費税・合計は、表の右下(単価の列あたり)に書く見積が多い=左の名前が空になる。行の全文で見分ける
            whole = re.sub(r"[\d,，.%()（）\-−¥￥円:：]", "", C.norm(r.get("raw") or ""))
            if _TAX.search(key) or _TAX.search(whole): tax = a; continue
            if (_SUMMARY.search(key) and len(key) <= 14) or (_SUMMARY.search(whole) and len(whole) <= 14): sums.append(a); continue
        if "値引" in key and a is not None and a > 0:
            a = -a; warn.append(f"「{name}」を、引く額(-{abs(a):,})として扱いました")
        sure = d.src != "ocr" and not r.get("problems") and a is not None
        items.append({"name": name, "qty": r.get("qty"), "price": r.get("price"), "amount": a, "sure": sure})
    s = sum(x["amount"] for x in items if x["amount"] is not None)
    final = sums[-1] if sums else (d.total if not from_lines else None)
    if final is None or not items: check = "none"
    elif s == final or (tax is not None and s + tax == final): check = "ok"
    elif s in sums: check = "part"   # 途中の小計とだけ合う(後ろの明細・値引きの読み落としの可能性)
    else: check = "ng"
    match, cands, names = _pick_company(d, rate_names)
    unsure = [x["name"] for x in items if not x["sure"]]
    return {"rows": items, "sum": s, "final": final, "tax": tax, "sums": sums[:6], "check": check, "names": names, "match": match, "cands": cands,
            "kind": d.kind or "", "ocr": d.src == "ocr", "notes": (warn + d.notes)[:8], "unsure": unsure[:20], "n_unsure": len(unsure)}
