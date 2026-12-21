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
_NEG = re.compile(r"^[-−－▲△ー]\s*([\d,，]+(?:\.\d+)?)\s*円?$|^[(（]\s*([\d,，]+(?:\.\d+)?)\s*[)）]$|^([\d,，]+)\s*円?\s*[-−－]$")
_SUMMARY = re.compile(r"小計|合計|総計|総額|見積金額|税込|税抜|頁計")
_TAX = re.compile(r"消費税|税額|消.{0,2}税|税\(?1?0?%|^税$")   # 写真では「消冀税」のように1字ずつ崩れて読まれる

# 写真・スキャンの読み取り(RapidOCR)は、中国語の字形で返すことがある。日本語の字に戻す(名前の表示と、言葉の見分けのため)
_ZH = str.maketrans("换经费诸检调查线业张纸给轮盘单价额值计运输设备电气机车门间时东种类务劳动际处关开压发实现场质规产对应书记说读认证码钢铁铜锁维护修缮测试装帧费损坏旧额净总称项细节内容样标准则", "換経費諸検調査線業張紙給輪盤単価額値計運輸設備電気機車門間時東種類務労動際処関開圧発実現場質規産対応書記説読認証碼鋼鉄銅鎖維護修繕測試装幀費損壊旧額浄総称項細節内容様標準則")
_ZH2 = str.maketrans("俩", "価")


def _scale(d, pg):
    """写真の座標(画素)を、紙の座標(A4の幅=595)にそろえる。列の位置の許し幅は、文字入りPDF(紙の座標)で決めてあるため"""
    try: return 595.0 / d.pages[pg][0].width
    except Exception: return 1.0


def _ocrfix(lines, d=None):
    """写真・スキャンの読み取りの直し: ①中国語の字形を日本語へ ②金額の「18.000」(カンマが点に見えた)を 18,000 に ③数字の中の O・l を 0・1 に。
    直した数字は、どの行も『確かめる行』のまま(合計との検算と、2つ目の読み取りとの一致で確かめる)"""
    out = []
    for L in lines:
        f = _scale(d, L.get("page", 0)) if d is not None else 1.0
        nt = []
        for t, a, b in L.get("toks") or []:
            t = t.translate(_ZH).translate(_ZH2); a, b = a * f, b * f
            u = unicodedata.normalize("NFKC", t).strip()
            sg = ""
            m = re.match(r"^([-−－▲△]|\()\s*(?=\d)", u)
            if m: sg, u = m.group(1), u[m.end():]   # 値引きの符号は、外して直してから戻す
            if re.search(r"\d", u) and len(u) > 1: u2 = u.strip("|lI[]!"); u = u2 if re.fullmatch(r"[\d,.Oo]+円?", u2 or "x") else u   # 表の罫線(|)が、数字の端に 1 や l として付いて読まれる
            if re.fullmatch(r"[\d,.OoIl|]+円?", u) and sum(ch.isdigit() for ch in u) >= 2:
                u = u.translate(str.maketrans("OoIl|", "00111"))
                if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+円?", u): u = u.replace(".", ",")
                t = sg + u
            elif sg: t = sg + u
            pv = unicodedata.normalize("NFKC", nt[-1][0]).strip() if nt else ""
            ps = re.match(r"^[-−－▲△]", pv); pv0 = pv[1:] if ps else pv
            if nt and a < nt[-1][2] and re.fullmatch(r"\d{1,3},\d{1,2}", pv0) and re.fullmatch(r"\d{3}", t) and pv0[-1] == t[0]:
                j = pv0 + t[1:]   # 「4,2」「200」: 重なって2度読まれた字を1つにする
                if re.fullmatch(r"\d{1,3},\d{3}", j): nt[-1] = ((pv[0] if ps else "") + j, nt[-1][1], b); continue
            if nt and re.fullmatch(r"\d{1,2}", t) and re.fullmatch(r"\d{1,2}", pv) and a - nt[-1][2] <= 1.2 * max(b - a, nt[-1][2] - nt[-1][1]):
                nt[-1] = (pv + t, nt[-1][1], b); continue   # 「4」「5」と1字ずつ割れて読まれた数字を、つなぐ
            if nt and re.fullmatch(r"[,.]?\d{3}(?:[,.]\d{3})*円?", t) and re.fullmatch(r"\d{1,3}(?:,\d{3})*[,.]?", pv0) and a - nt[-1][2] <= 1.5 * (b - a) / max(1, len(t)):
                nt[-1] = (pv.rstrip(",.") + "," + t.lstrip(",."), nt[-1][1], b); continue   # 「18」「,000」と2つに割れて読まれた金額を、1つに戻す
            nt.append((t, a, b))
        out.append(dict(L, toks=nt, text=L["text"].translate(_ZH).translate(_ZH2), **{k: L[k] * f for k in ("x0", "x1", "y0", "y1") if k in L}))
    return out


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
            nt = "".join(C.VARIANT.get(ch, ch) for ch in C.norm(t))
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
            hb = toks[j][2]   # 見出しの右端。数字の右端は、そこから少し右まで(遠くの列=隣の列の数字を、この列に取り込まない。写真で隣の見出しが読めなかったとき)
            cand = [c for c in cl if a < max(x for x, _ in c) <= nxt and max(x for x, _ in c) - hb <= 70]
            if not cand: continue
            c = max(cand, key=len); x1 = max(x for x, _ in c)
            toks[j] = (toks[j][0], toks[j][1], x1); moved = True   # 見出しの左端〜数字の右端=その列のます目(中心がます目の真ん中に来る)
        if moved: out[hi] = dict(H, toks=toks)
    return out


_QTYW = ("員数", "台数", "本数", "必要数", "数")   # 「数量」の別の書き方
_NAMEW = ("項目", "内容", "作業内容", "工事内容", "件名", "明細", "品名規格", "品名・規格", "品名/規格", "品名仕様", "品名・仕様", "工事名", "作業名")


def _relabel(lines):
    """見出しの書き方は会社ごとに違う(員数・台数 / 項目・内容・件名 …)。金額か単価がある行だけ、読み取りが知っている言葉(数量・品名)に置き換える"""
    out = []
    for L in lines:
        tk = L.get("toks") or []
        t = C.norm(L["text"])
        if tk and ("金額" in t or "単価" in t) and len(t) <= 60:
            have_q = "数量" in t or "個数" in t
            have_n = any(w in t for w in C.HDR["name"] + C.HDR["model"])
            nt = []
            have_p = "単価" in t
            for x, a, b in tk:
                n = C.norm(x)
                if not have_p and n in ("単", "価", "単値", "単偭") and ("金額" in t): x = "単価"; have_p = True   # 写真で「単価」が「単」だけに読まれた
                elif not have_q and n in _QTYW: x = "数量"; have_q = True
                elif not have_n and n in _NAMEW: x = "品名"; have_n = True
                nt.append((x, a, b))
            if nt != tk: L = dict(L, toks=nt, text=" ".join(x for x, _, _ in nt))
        out.append(L)
    return out


_SKIPW = ("番号", "NO.", "TEL", "FAX", "〒", "電話", "有効", "期限", "日付", "登録", "口座", "振込", "納期", "見積日", "発行日")


def _noheader(lines):
    """表の見出しが無い見積(「交換作業 一式 …… 18,000」と並ぶだけ)。右端がそろった金額の列を探し、その列に金額がある行だけを明細にする。
    すべて『確かめる行』にし、書類の合計との検算で読み落としを見る"""
    last = [(L.get("toks") or [])[-1] for L in lines if len(L.get("toks") or []) >= 2 and C.to_num(L["toks"][-1][0])[0] is not None]
    if len(last) < 2: return []
    best = None   # 金額の列: 右端がそろう(右寄せ)か、左端がそろう(左寄せ)か、多くそろう方
    for side in (2, 1):
        es = [round(t[side]) for t in last]
        e = max(set(es), key=lambda e: sum(abs(e - x) <= 3 for x in es)); n = sum(abs(e - x) <= 3 for x in es)
        if best is None or n > best[2]: best = (side, e, n)
    if best[2] < 2: return []
    side, edge = best[0], best[1]
    rows = []
    for L in lines:
        tk = L.get("toks") or []
        if len(tk) < 2 or abs(tk[-1][side] - edge) > 3: continue
        v = C.to_num(tk[-1][0])[0]
        left = " ".join(x for x, _, _ in tk[:-1]).strip()
        if v is None or not re.search(r"[^\d\s,.\-]", left): continue
        if any(w in C.norm(left) for w in _SKIPW): continue
        left = re.sub(r"\s*(?:一式|壱式|\d+(?:\.\d+)?\s*式)$", "", left).strip() or left
        rows.append({"left": left, "qty": None, "price": None, "amount": v, "page": L.get("page", 0), "raw": L["text"], "problems": ["見出しなし"]})
    return rows


def _unneg(lines):
    """値引き(-3,000 / △3,000 / ▲3,000 / (3,000))は、読み取りが負の数を読まないので、正の数に直して読み、あとで負に戻す"""
    out, neg = [], set()
    for L in lines:
        tk = L.get("toks") or []; nt = []; hit = False
        for t, a, b in tk:
            m = _NEG.match(unicodedata.normalize("NFKC", t).strip())
            if m: nt.append(((m.group(1) or m.group(2) or m.group(3)), a, b)); hit = True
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


def _parse(d, src_lines):
    """1つの読み取り(行のリスト)から、明細・小計・消費税を取り出す"""
    rows, neg = [], set()
    if src_lines:
        lines, neg = _unneg(_carry_header(_realign(_relabel(src_lines))))
        rows, _found = C.item_rows(lines, end_words=_ENDS, loose=True)
    nohdr = False
    if not rows and src_lines and not d.rows:
        rows = _noheader(_unneg(src_lines)[0]); nohdr = bool(rows)
    from_lines = bool(rows)
    if not rows and d.rows: rows = d.rows   # Excel や、列の位置で取れなかった書類は、ふつうの読み取りの行
    items, sums, tax, warn = [], [], None, []
    for r, name in zip(rows, _labels(rows)):
        raw = C.norm(r.get("raw") or "")
        if r.get("qty") is None and re.search(r"一式|壱式", raw): r = dict(r, qty=1)   # 「一式」は数量1
        a = _amount(r); key = C.norm(name)
        if (r.get("page", 0), r.get("raw")) in neg and a is not None: a = -abs(a)
        nnum = sum(r.get(k) is not None for k in ("qty", "price", "amount"))
        # 消費税・小計・合計の行: 名前か行の全文が、その言葉『だけ』のとき。合計の数字が単価の列に寄った行や、写真で「(1」「0」「%)」が数字として拾われた行も
        lk = _line_kind(key if name != "(名前なし)" else "", raw)
        if lk:
            v = r.get("amount") if r.get("amount") is not None else (a if a is not None else next((r[k] for k in ("price", "qty") if r.get(k) is not None), None))
            if v is not None:
                if lk == "tax": tax = v
                else: sums.append(v)
                continue
        if re.search(r"値引|値下|出精|割引", key) and a is not None and a > 0:
            if re.fullmatch(r"(?:値引き?|値下げ?|割引き?|出精)?(?:額)?", re.sub(r"特別|お|御|出精|端数|調整|サービス|\s", "", key)):   # 名前が値引きの言葉だけ(「特別 お値引き」「出精値引」)
                a = -a; warn.append(f"「{name}」を、引く額(-{abs(a):,})として扱いました")
            else: warn.append(f"「{name}」は、値引きの行と別の行が1つに混ざって読めた可能性があります。見積と見比べてください"); r = dict(r, problems=(r.get("problems") or []) + ["値引きと混ざった"])
        sure = d.src != "ocr" and not r.get("problems") and a is not None
        items.append({"name": name, "qty": r.get("qty"), "price": r.get("price"), "amount": a, "sure": sure, "y": (r.get("page", 0), r.get("y0") or 0, r.get("y1") or 0)})
    # 名前の無い行が、合計の行そのもの(写真で「合計」が「Sit」などに崩れた): ほかの明細の合計(か、それに消費税を足した額)と同じ額なら、明細から外して合計にする
    for x in [x for x in items if x["name"] == "(名前なし)" and x["amount"]]:
        rest = sum(y["amount"] for y in items if y is not x and y["amount"] is not None)
        if x["amount"] in sums or x["amount"] == tax or (d.src == "ocr" and (x["amount"] == rest or (tax is not None and x["amount"] == rest + tax))):
            items.remove(x)
            if x["amount"] not in sums and x["amount"] != tax: sums.append(x["amount"])
            warn.append(f"名前の無い行({x['amount']:,})は、小計・合計の行とみなして明細から外しました。見積と見比べてください")
    s = sum(x["amount"] for x in items if x["amount"] is not None)
    final = sums[-1] if sums else (d.total if not from_lines else None)
    if tax is not None and any(x["name"] == "(名前なし)" and x["amount"] == tax for x in items):   # 名前の無い行が消費税と同じ額: 税を明細に数えている恐れ
        warn.append(f"名前の無い行({tax:,})が、消費税と同じ額です。明細でなければ消してください"); items = [dict(x, sure=False) for x in items]
    if final is None or not items: check = "none"
    elif tax is not None and s == final and any(x["name"] == "(名前なし)" and x["amount"] == tax for x in items): check = "ng"   # 税込みの合計に、税の行を足して合っただけ
    elif s == final or (tax is not None and s + tax == final): check = "ok"
    elif s in sums: check = "part"   # 途中の小計とだけ合う(後ろの明細・値引きの読み落としの可能性)
    else: check = "ng"
    return {"items": items, "sums": sums, "tax": tax, "warn": warn, "nohdr": nohdr, "s": s, "final": final, "check": check}


def _strip_nums(d, x):
    """その行だけを切り出し、2倍に拡大して、2つの読み取りで読み直す。戻り: 金額の候補(右端の数字・数量×単価)"""
    pg, y0, y1 = x["y"]
    if not d.pages or pg >= len(d.pages): return set()
    f = 1.0 / _scale(d, pg); y0, y1 = y0 * f, y1 * f
    P = d.pages[pg][0]; h = max(y1 - y0, 10)
    box = (0, max(0, int(y0 - 0.35 * h)), P.width, min(P.height, int(y1 + 0.35 * h)))
    im = P.crop(box); im = im.resize((im.width * 2, im.height * 2), C.Image.LANCZOS)
    out = {}   # 値 → それを出した読み取り(2つとも出した値か、数量×単価が金額と合う値だけを候補にする)
    for ei, fn in enumerate((C.ocr_rapid, C.ocr_tess)):
        try: segs = fn(im)
        except Exception: continue
        toks = [t for L in C.group_lines(segs) for t in C.tokens_of(L)]
        toks = _ocrfix([{"text": "", "toks": toks}])[0]["toks"]   # 切り出した画像の中の座標(そろえない)
        nums = [C.to_num(t)[0] for t, a, b in sorted(toks, key=lambda z: z[2])]
        nums = [v for v in nums if v is not None and v >= 10]   # 1桁は、罫線の読み違いが多い(金額に1桁は、まず無い)
        if nums: out.setdefault(nums[-1], set()).add(ei)
        if len(nums) >= 3 and nums[-3] * nums[-2] == nums[-1]: out.setdefault(nums[-1], set()).update({0, 1})   # その読み取りの中で検算が合った
    return {v: len(e) >= 2 for v, e in out.items() if v}   # 値 → 2つの読み取りの両方が出したか


def _repair(d, P, targets, taxes=()):
    """2段で探す: ①2つの読み取りの両方が出した候補だけで、2行まで直す ②片方だけの候補も使うなら、直すのは1行だけ(偶然の一致を避ける)"""
    xs = P["items"]
    if not targets or not xs or len(xs) > 40 or not d.pages: return False
    got = [_strip_nums(d, x) for x in xs]
    return _repair1(P, targets, taxes, got, True, 2) or _repair1(P, targets, taxes, got, False, 1)


def _repair1(P, targets, taxes, got, strong, cap):
    """写真の明細の合計が、書類の合計と合わないとき: 行ごとに切り出して読み直した候補の中から、合計が合う組み合わせを探す。
    直す行が一番少ない組み合わせが1つだけ見つかったときだけ使う(複数あれば、決めずに『合わない』のまま)。直した行は、確かめる行に印を付ける"""
    xs = P["items"]
    cands = []
    for x, g in zip(xs, got):
        c = [x["amount"]] if x["amount"] is not None else []
        neg = x["amount"] is not None and x["amount"] < 0
        c += [(-v if neg else v) for v in sorted(g) if (g[v] or not strong) and (-v if neg else v) not in c]
        if not strong and not neg and x.get("qty") and x.get("price"):   # 同じ行の 数量×単価(1行だけ直すときの候補。合計と合わなければ使わない)
            qp = x["qty"] * x["price"]
            if qp == int(qp) and int(qp) not in c: c.append(int(qp))
        c = c[:5]
        if x["name"] == "(名前なし)" and 0 not in c: c.append(0)   # 名前の無い行は、罫線やゴミの読み違いのことがある(0=無い行として扱う候補)
        cands.append(c or [None])
    reach = {0: (0, ())}   # 合計 → (直した数, 選んだ番号)
    amb = set()
    for x, c in zip(xs, cands):
        nxt = {}
        for tot, (ch, pick) in reach.items():
            for k, v in enumerate(c):
                if v is None: continue
                key = tot + v; val = (ch + (v != x["amount"]), pick + (k,))
                if key in nxt:
                    if val[0] < nxt[key][0]: nxt[key] = val
                    elif val[0] == nxt[key][0] and val[1] != nxt[key][1]: amb.add((key, val[0]))
                else: nxt[key] = val
        reach = nxt
        if len(reach) > 20000: return False
    hits = [(reach[t][0], t) for t in targets if t in reach]
    if not hits: return False
    ch, t = min(hits)
    if ch > cap: return False   # 3行以上を直して合う形は、偶然の一致が混ざりやすい(使わない)
    if ch == 0 or (t, ch) in amb or sum(1 for c_, t_ in hits if c_ == ch and t_ != t): return False
    if any(x["name"] == "(名前なし)" and c[k] in taxes for x, c, k in zip(xs, cands, reach[t][1])): return False   # 税の行を明細に数えて合った形は使わない
    for x, c, k in zip(xs, cands, reach[t][1]):
        if c[k] != x["amount"]:
            old = x["amount"]; x["amount"] = c[k]; x["sure"] = False
            if c[k] == 0 and x["name"] == "(名前なし)": P["warn"].append(f"名前の無い行({old if old is None else format(old, ',')})は、明細でないとみなしました。見積と見比べてください"); continue
            P["warn"].append(f"「{x['name']}」の金額を、写真から読み直して {c[k]:,} にしました(最初は {old if old is None else format(old, ',')})。見積と見比べてください")
    P["s"] = sum(x["amount"] for x in xs if x["amount"] is not None); P["check"] = "ok"
    if P["final"] is None or (P["s"] != P["final"] and not (P["tax"] is not None and P["s"] + P["tax"] == P["final"])): P["final"] = t
    return True


_TAXLINE = re.compile(r"内?消.{0,2}税(?:等|額|等相当額)?(?:対象)?|税額|税")
_SUMLINE = re.compile(r"(?:御|ご)?(?:見積|請求)?(?:小計|合計|総計|総額|金額|合計金額|総合計|頁計)(?:額)?(?:税込み?|税抜き?)?|税(?:込|抜)み?(?:合計|金額|価格|総額)?")


def _line_kind(key, raw):
    """消費税・小計・合計の行か。名前、または行の全文から数字と記号を除いたものが、その言葉『だけ』のときに限る
    (「消費税対応改修費」「合計カウンタ交換」のような品名を、税・合計の行と取り違えない)"""
    whole = re.sub(r"[\d,，.%()（）\-−¥￥円:：【】\[\]「」・/＊*]", "", raw)
    for t in (key, whole):
        t = re.sub(r"[()（）%\d【】\[\]「」:：・]", "", t or "")
        if not t: continue
        if _TAXLINE.fullmatch(t): return "tax"
        if _SUMLINE.fullmatch(t): return "sum"
    w = re.sub(r"[()（）%\d【】\[\]「」:：・]", "", whole)
    if 0 < len(w) <= 5 and not key:   # 名前の無い短い行(写真で「小計计」「消冀税(」のように崩れた)
        if "消" in w and "税" in w: return "tax"
        if re.search(r"小計|合計|総計|総額|頁計", w): return "sum"
    return None


_RANK = {"ok": 3, "part": 2, "ng": 1, "none": 0}


def _same_row(x, ys):
    pg, y0, y1 = x["y"]; h = max(y1 - y0, 8)
    return any(p == pg and abs((a + b) / 2 - (y0 + y1) / 2) < 0.7 * h and v == x["amount"] for p, a, b, v in ys)


def extract(d, rate_names=()):
    if d.src == "ocr" and d.lines:
        # 写真・スキャン: 2つの読み取り(RapidOCR / Tesseract)を、それぞれ最後まで読み、合計と合う方を使う。
        # 行ごとに、もう片方の読み取りと金額が一致し、かつ合計とも合うときだけ『確実』にする(片方だけの読みは、確かめる行)
        A = _parse(d, _ocrfix(d.lines, d)); B = _parse(d, _ocrfix(getattr(d, "lines2", None) or [], d)) if getattr(d, "lines2", None) else None
        cand = [A] + ([B] if B and B["items"] else [])
        P = max(cand, key=lambda R: (_RANK[R["check"]], sum(x["amount"] is not None for x in R["items"]), R is A))
        O = next((R for R in cand if R is not P), None)
        if P["check"] != "ok":   # 合計が合わない: 2つの読み取りで見つかった小計・合計(と、消費税を引いた額)を的にして、行を読み直す
            tots = set(A["sums"] + (B["sums"] if B else [])); taxes = {R["tax"] for R in (A, B) if R and R["tax"] is not None}
            good = sorted({(a, t, a + t) for a in tots for t in taxes if a + t in tots}, key=lambda z: -z[2])   # 小計+消費税=合計 が成り立つ組は、合計の読みとして確か
            if good:
                sub, tx, fin = good[0]; targets = {sub, fin}
                P["sums"] = [sub, fin]; P["tax"] = tx; P["final"] = fin
                P["check"] = "ok" if P["s"] in (sub, fin) and not (P["s"] == fin and any(x["name"] == "(名前なし)" and x["amount"] == tx for x in P["items"])) else ("part" if P["s"] == sub else "ng")
            else:
                targets = tots | {a - t for a in tots for t in taxes if a - t > 0}
        if P["check"] != "ok":
            if _repair(d, P, targets, taxes) and not P["sums"]: P["sums"] = sorted(tots)
        ys = [(x["y"][0], x["y"][1], x["y"][2], x["amount"]) for x in (O["items"] if O else [])]
        for x in P["items"]:
            x["sure"] = x["amount"] is not None and P["check"] == "ok" and O is not None and _same_row(x, ys) and not P["nohdr"]   # 見出しの無い見積は、全部 確かめる行
        if O is not None and O["check"] == "ok" and P["check"] == "ok" and O["s"] != P["s"]:
            for x in P["items"]: x["sure"] = False
            P["warn"].append("2つの読み取りが、別々の合計で、それぞれ合いました。見積と見比べてください")
    else:
        P = _parse(d, d.lines)
    items, sums, tax, warn, nohdr, s, final, check = (P[k] for k in ("items", "sums", "tax", "warn", "nohdr", "s", "final", "check"))
    if final is not None and items and check != "ok" and final < max(abs(x["amount"] or 0) for x in items):   # 合計が、明細1行より小さい=合計の読み違い(53,790 を 53 と読んだ等)。それらしい数字を見せない
        warn.append(f"書類の合計を、読み取れませんでした({final:,} と読めたが、明細より小さいので読み違い)。合計は見積で確かめてください"); final = None; check = "none"
    for x in items: x.pop("y", None)
    notes = [n for n in d.notes if not (items and ("見出し行" in n or "見出しを読めない" in n)) and not (final is not None and "合計を読めなかった" in n)]   # 読めたのに残る「見出しが見つからない」は出さない
    if nohdr: warn.insert(0, "表の見出し(品名・数量・金額)が無い見積なので、右端にそろった金額を明細として読みました。全部の行を、見積と見比べてください")
    match, cands, names = _pick_company(d, rate_names)
    unsure = [x["name"] for x in items if not x["sure"]]
    return {"rows": items, "sum": s, "final": final, "tax": tax, "sums": sums[:6], "check": check, "names": names, "match": match, "cands": cands,
            "kind": d.kind or "", "ocr": d.src == "ocr", "notes": (warn + notes)[:8], "unsure": unsure[:20], "n_unsure": len(unsure)}
