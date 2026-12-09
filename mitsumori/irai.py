# -*- coding: utf-8 -*-
"""見積の依頼先の提案。
目的: 部品のリスト(京セラの見積依頼など)を入れると、過去の受注・発注の記録(販売管理の『受注検索』の一覧)から、
      部品ごとに『どの仕入先に見積を頼めばよいか』の候補を出す。
探す順番(上ほど確か):
 ①同じ型式   … 前に同じ型式を、どこから仕入れたか
 ②似た型式   … 型式の頭(品番の本体)が同じ・かたまりが大きく重なる型式を、どこから仕入れたか
 ③同じメーカー … そのメーカーの品物を、どこから仕入れたか(型式は違う)
 ④履歴なし   … 過去の記録に手がかりが無い(新しい依頼先を、人が探す)
候補の並べ方: 回数が多い順。同じなら、最後に仕入れた日が新しい順。直近180日の回数は2倍に数える(今も付き合いがある先を上に)。
本物の記録は、利用者のパソコンの中だけで読む(リポジトリには入れない。試験は作り物のデータだけ)。"""
import os, re, datetime, zipfile, tempfile, shutil, bisect
from collections import defaultdict
import nr_match as N

nf, mkey, mtokens, msim, supkey, parse_date = N.nf, N.mkey, N.mtokens, N.msim, N.supkey, N.parse_date

# 見出しの言葉(左ほど優先)。完全一致を先に探し、無ければ『含む』で探す
HIST_COLS = {
    "no": ("受注No", "受注番号", "発注No", "発注番号", "伝票No", "伝票番号"),
    "model": ("型番", "型式", "品番", "商品コード"),
    "mmodel": ("ﾒｰｶｰ型番", "メーカー型番"),
    "name": ("品名", "商品名", "品目"),
    "sup": ("仕入先名", "仕入先", "発注先名", "発注先", "仕入れ先"),
    "supcd": ("仕入先CD", "仕入先コード", "仕入先ｺｰﾄﾞ", "仕入先No"),
    "maker": ("ﾒｰｶｰ", "メーカー", "メーカー名", "ﾒｰｶｰ名"),
    "date": ("受注日", "発注日", "受注年月日", "発注年月日", "伝票日付", "仕入日", "入力日", "日付"),
    "cust": ("得意先名", "得意先", "客先"),
    "qty": ("受注数", "発注数", "数量"),
    "cost": ("仕入単価", "発注単価", "原単価", "原価"),
    "price": ("受注単価", "売単価"),
    "gross": ("粗利金額", "粗利"),
    "prog": ("進捗", "状態"),
}
SKIP_PROG = ("削除", "打切", "取消", "キャンセル")   # 取り消した注文は、仕入れていないので数えない
SUPMAP = {}   # 仕入先CD → 名前(仕入先の一覧・名前の列がある記録から覚える。画面で付けた名前も、ここに入る)
REQ_COLS = {
    "model": ("型番", "型式", "品番", "部品番号", "部品No", "商品コード"),
    "name": ("品名", "商品名", "部品名", "品目", "名称"),
    "maker": ("ﾒｰｶｰ", "メーカー", "メーカー名", "ﾒｰｶｰ名", "製造元"),
    "qty": ("数量", "受注数", "個数", "員数"),
}
RECENT_DAYS = 180
TOPN = 3


def _cell(c):
    return re.sub(r"[\s　]", "", nf(c))


def find_header(g, cols, need, scan=40):
    """見出しの行と、役割→列の番号。need の役割が全部そろった最初の行"""
    for i, r in enumerate(g[:scan]):
        cells = [_cell(c) for c in r]
        got, used = {}, set()
        for exact in (True, False):
            for role, ws in cols.items():
                if role in got: continue
                for w in ws:
                    w = _cell(w)
                    js = [j for j, c in enumerate(cells) if j not in used and c and ((c == w) if exact else (w in c and len(c) <= len(w) + 6))]
                    if js: got[role] = js[0]; used.add(js[0]); break
        if all(k in got for k in need): return i, got
    return None, None


def makerkey(s):
    """メーカー名を比べる形に((株)・空白を外す。カタカナの半角全角もそろう)"""
    return supkey(s)


def head(model):
    """型式の頭(品番の本体): 'SY5120-5LZD-01' → 'SY5120'、'MSO-T10 2P' → 'MSOT10'(先頭が短い記号なら次とつなぐ)"""
    t = nf(model).upper()
    parts = [p for p in re.split(r"[\s\-‐ー－_/,()]+", t) if p]
    if not parts: return ""
    h = parts[0]
    if len(parts) > 1 and (len(h) <= 3 and not re.search(r"\d", h)): h += parts[1]
    return mkey(h)


# ---------- 過去の記録 ----------
def _expand(paths):
    """zip は中の CSV・Excel を取り出す。→ (読むファイル, 片づける一時フォルダ)"""
    out, tmps = [], []
    for p in paths:
        if p.lower().endswith(".zip"):
            td = tempfile.mkdtemp(prefix="irai_"); tmps.append(td)
            with zipfile.ZipFile(p) as z:
                for zi in z.infolist():
                    if zi.is_dir(): continue
                    name = zi.filename
                    try:
                        if zi.flag_bits & 0x800 == 0: name = zi.filename.encode("cp437").decode("cp932")   # Windows の zip は、日本語名が cp932
                    except Exception: pass
                    base = os.path.basename(name)
                    if not base.lower().endswith((".csv", ".xlsx", ".xlsm")): continue
                    if zi.file_size > 300 * 1024 * 1024: continue
                    dst = os.path.join(td, f"{len(out):03d}_{re.sub(r'[^0-9A-Za-z._一-龥ぁ-んァ-ヶｦ-ﾟー]', '_', base)}")
                    with z.open(zi) as src, open(dst, "wb") as f: shutil.copyfileobj(src, f)
                    out.append(dst)
        else: out.append(p)
    return out, tmps


def read_history(paths):
    """→ (行の一覧, 知らせ)。行 = {model, name, sup, maker, date, cust, qty, cost, file}"""
    files, tmps = _expand(paths)
    rows, notes, seen = [], [], set()
    try:
        for p in files:
            try: g = N.grid(p)
            except Exception as e: notes.append(f"{os.path.basename(p)}: 読めませんでした({type(e).__name__})"); continue
            hi, ix = find_header(g, HIST_COLS, ("model",))
            if hi is not None and "sup" not in ix and "supcd" not in ix: hi = None
            if hi is None:
                if _learn_supmap(g): notes.append(f"{os.path.basename(p)}: 仕入先の一覧として読みました(仕入先CD → 名前)"); continue
                notes.append(f"{os.path.basename(p)}: 『型番』と『仕入先』の見出しが見つからないので、使いませんでした"); continue
            n0 = len(rows)
            for r in g[hi + 1:]:
                def c(k): return r[ix[k]] if k in ix and ix[k] < len(r) else ""
                model, sup, cd = nf(c("model")), nf(c("sup")), nf(c("supcd"))
                if cd and sup: SUPMAP.setdefault(cd, sup)
                if not sup and cd: sup = "#" + cd           # 名前が無い記録は、仕入先CD で数える(名前は、あとで一覧から付ける)
                if not model or not sup: continue
                if any(w in nf(c("prog")) for w in SKIP_PROG): continue
                cost = N.fnum(c("cost"))
                if cost is None:                            # 仕入単価の列が無いときは、受注単価 − 粗利 ÷ 数量 で出す
                    pr, gr, q = N.fnum(c("price")), N.fnum(c("gross")), N.fnum(c("qty"))
                    if pr is not None and gr is not None and q: cost = round(pr - gr / q, 2)
                no = nf(c("no"))
                key = ("no", no, mkey(model), N.fnum(c("qty"))) if no else (mkey(model), supkey(sup), parse_date(c("date"))[0], nf(c("qty")), nf(c("cust")))
                if key in seen: continue      # 同じ記録を2回入れても(期間が重なる一覧・入れ直し)、二重に数えない
                seen.add(key)
                rows.append({"no": no, "cd": cd, "model": model, "mmodel": nf(c("mmodel")), "name": nf(c("name")), "sup": sup, "maker": nf(c("maker")), "date": parse_date(c("date"))[0],
                             "cust": nf(c("cust")), "qty": N.fnum(c("qty")), "cost": cost, "file": os.path.basename(p)})
            cols = "・".join(f"{k}={nf(g[hi][v])}" for k, v in ix.items())
            bn = os.path.basename(p)
            if p.startswith(tuple(tmps)): bn = bn[4:]      # zip から出したファイルは、頭の連番を外して見せる
            notes.append(f"{bn}: {len(rows) - n0}行を読みました({cols})")
    finally:
        for t in tmps: shutil.rmtree(t, ignore_errors=True)
    learn_names({r["no"]: r["sup"] for r in rows if r["no"] and not r["sup"].startswith("#")}, rows)
    for r in rows:                                          # 仕入先CD だけの行に、分かった名前を付ける
        if r["sup"].startswith("#") and SUPMAP.get(r["sup"][1:]): r["sup"] = SUPMAP[r["sup"][1:]]
    nocd = len({r["sup"] for r in rows if r["sup"].startswith("#")})
    if nocd: notes.append(f"仕入先の名前が分からないものが {nocd}社あります(仕入先CD で出します)。販売管理の『仕入先の一覧』(仕入先CD と 仕入先名 の列)を、発注の記録の枠に一緒に入れると、名前で出ます")
    return rows, notes


def learn_names(name_by_no, rows):
    """受注No が同じ行から、仕入先CD → 名前 を覚える(受注検索には CD しか無く、受注残の一覧には名前がある)"""
    n = 0
    for r in rows:
        nm = name_by_no.get(r.get("no"))
        if r.get("cd") and nm and r["cd"] not in SUPMAP: SUPMAP[r["cd"]] = nm; n += 1
    return n


def _learn_supmap(g):
    """仕入先の一覧(仕入先CD と 名前)なら、覚えて True"""
    hi, ix = find_header(g, {"cd": ("仕入先CD", "仕入先コード", "仕入先ｺｰﾄﾞ", "取引先CD", "ｺｰﾄﾞ", "コード", "CD"), "name": ("仕入先名", "仕入先略称", "取引先名", "仕入先", "名称", "略称")}, ("cd", "name"))
    if hi is None: return False
    n = 0
    for r in g[hi + 1:]:
        cd = nf(r[ix["cd"]]) if ix["cd"] < len(r) else ""; nm = nf(r[ix["name"]]) if ix["name"] < len(r) else ""
        if cd and nm: SUPMAP[cd] = nm; n += 1
    return n > 0


class History:
    def __init__(self, rows, today=None):
        self.rows = rows
        self.today = today or datetime.date.today().isoformat()
        self.by_key, self.by_head, self.by_maker = defaultdict(list), defaultdict(list), defaultdict(list)
        for r in rows:
            r["_k"], r["_h"] = mkey(r["model"]), head(r["model"])
            self.by_key[r["_k"]].append(r)
            mk = mkey(r.get("mmodel") or "")
            if mk and mk != r["_k"]: self.by_key[mk].append(r)   # メーカーの型番でも引けるように
            if r["_h"]: self.by_head[r["_h"]].append(r)
            if r["maker"]: self.by_maker[makerkey(r["maker"])].append(r)
        ds = sorted(r["date"] for r in rows if r["date"])
        self.span = (ds[0], ds[-1]) if ds else ("", "")
        self._mrank = {}
        self.keys = sorted(self.by_key)                     # 型式の『頭が同じ』を、二分探索で速く引く
        self.by_tok = defaultdict(set)                      # 型式のかたまり → 型式(似た型式を、全部と比べずに探す)
        for kk, rs in self.by_key.items():
            for t in mtokens(rs[0]["model"]):
                if len(t) >= 3 and not t.isdigit(): self.by_tok[t].add(kk)

    def _recent(self, d):
        if not d: return False
        try: return (datetime.date.fromisoformat(self.today) - datetime.date.fromisoformat(d)).days <= RECENT_DAYS
        except ValueError: return False

    def rank(self, rs):
        """仕入先ごとにまとめて並べる"""
        g = {}
        for r in rs:
            k = supkey(r["sup"])
            a = g.setdefault(k, {"sup": r["sup"], "n": 0, "recent": 0, "last": "", "models": [], "costs": []})
            a["n"] += 1; a["recent"] += self._recent(r["date"])
            if r["date"] > a["last"]: a["last"], a["sup"] = r["date"], r["sup"]
            if r["model"] not in a["models"]: a["models"].append(r["model"])
            if r["cost"] is not None: a["costs"].append((r["date"], r["cost"]))
        out = []
        for a in g.values():
            a["score"] = a["n"] + a["recent"]
            a["last_cost"] = max(a["costs"])[1] if a["costs"] else None
            a["models"] = a["models"][:3]; del a["costs"]
            out.append(a)
        out.sort(key=lambda a: (-a["score"], -a["n"], a["last"] and -int(a["last"].replace("-", "")) or 0, a["sup"]))
        return out

    def suggest(self, model, maker="", name=""):
        """→ {level, label, cands[], maker_guess, note}"""
        k, h = mkey(model), head(model)
        same = list(self.by_key.get(k, [])) if k else []
        if k and not same:   # 書き方の違い(順番・抜け)だけの同じ型式
            tk = mtokens(model)
            for r in self.by_head.get(h, []):
                if mtokens(r["model"]) == tk: same.append(r)      # かたまりが全部同じで、順番だけ違う
        mg = maker or _major([r["maker"] for r in same if r["maker"]])
        if same: return self._out(1, "同じ型式", self.rank(same), mg, len(same))
        sim = [r for r in self.by_head.get(h, [])] if h and len(h) >= 3 else []
        if k and len(k) >= 4:
            near = set()
            i = bisect.bisect_left(self.keys, k)            # k で始まる型式(k の後ろに、記号や枝番が付いたもの)
            while i < len(self.keys) and self.keys[i].startswith(k) and len(near) < 2000: near.add(self.keys[i]); i += 1
            for j in range(4, len(k)):                      # k の頭の部分と同じ型式(記録のほうが、短く書かれている)
                if k[:j] in self.by_key: near.add(k[:j])
            for kk in near:
                rs = self.by_key[kk]
                if rs and rs[0]["_h"] != h: sim += rs
        if not sim and model:                               # かたまりを共有する型式だけと比べる(全部と比べると、遅い)
            cand = set()
            for t in mtokens(model):
                if len(t) >= 3 and not t.isdigit() and len(self.by_tok.get(t, ())) <= 3000: cand |= self.by_tok.get(t, set())
            for kk in cand:
                rs = self.by_key[kk]
                if msim(model, rs[0]["model"]) >= 0.6: sim += rs
        mg = maker or _major([r["maker"] for r in sim if r["maker"]])
        if sim:
            if maker: sim = [r for r in sim if not r["maker"] or makerkey(r["maker"]) == makerkey(maker)] or sim
            return self._out(2, "似た型式", self.rank(sim), mg, len(sim))
        mk = makerkey(maker) if maker else ""
        if mk and self.by_maker.get(mk):
            if mk not in self._mrank: self._mrank[mk] = self.rank(self.by_maker[mk])   # メーカーごとの並べ方は、何度も使うので覚えておく
            return self._out(3, "同じメーカー", self._mrank[mk], maker, len(self.by_maker[mk]))
        if mk:   # メーカー名の書き方違い(『三菱電機』と『三菱』)
            hits = [r for kk, rs in self.by_maker.items() if kk and (kk in mk or mk in kk) and min(len(kk), len(mk)) >= 2 for r in rs]
            if hits: return self._out(3, "同じメーカー", self.rank(hits), maker, len(hits))
        return {"level": 4, "label": "履歴なし", "cands": [], "maker_guess": maker, "n": 0}

    def _out(self, lv, lab, ranked, mg, n):
        return {"level": lv, "label": lab, "cands": ranked[:TOPN], "more": max(0, len(ranked) - TOPN), "maker_guess": mg, "n": n}


def _major(xs):
    if not xs: return ""
    c = defaultdict(int)
    for x in xs: c[x] += 1
    return max(c.items(), key=lambda t: t[1])[0]


# ---------- 見積の依頼(部品のリスト) ----------
def read_request(path):
    """→ (行の一覧, 知らせ)。行 = {model, name, maker, qty}。Excel・CSV は見出しで / PDF・画像は読み取ってから表にして"""
    grids = []
    if path.lower().endswith(N.DOC_EXT):
        l1, l2, dn = N.doc_reader(path)
        for ls in (l1, l2):
            ls = [({"text": l} if isinstance(l, str) else l) for l in (ls or [])]
            for m in ("zone", "edge", "mid"):
                g = N.grid_from_lines(ls, m) if ls else None
                if g: grids.append((g, True))
    else: grids.append((N.grid(path), False))
    best = None
    for g, ocr in grids:
        hi, ix = find_header(g, REQ_COLS, ("model",))
        if hi is None: continue
        rows = []
        for r in g[hi + 1:]:
            def c(k): return r[ix[k]] if k in ix and ix[k] < len(r) else ""
            model = nf(c("model"))
            if not model or model in ("合計", "小計"): continue
            rows.append({"model": model, "name": nf(c("name")), "maker": nf(c("maker")), "qty": N.fnum(c("qty")), "ocr": ocr})
        if best is None or len(rows) > len(best[0]): best = (rows, ix, g[hi])
    if not best: return [], ["部品のリストとして読めませんでした(『型番』『型式』『品番』の見出しが、見つかりません)"]
    rows, ix, hr = best
    notes = [f"{len(rows)}行を読みました(" + "・".join(f"{k}={nf(hr[v])}" for k, v in ix.items()) + ")"]
    if any(r["ocr"] for r in rows): notes.append("PDF・画像から読みました。型式の読み間違いがあり得るので、候補が出ない行は型式を目で確かめてください")
    return rows, notes


def run(hist_paths, req_paths, today=None, name_lists=()):
    rows, hn = read_history(hist_paths)
    if name_lists and any(r["sup"].startswith("#") for r in rows):
        nb = {}
        for p in name_lists:
            try: os_, _ = N.read_orders(p)
            except Exception: continue
            for o in os_:
                if o.get("no") and o.get("sup"): nb[o["no"]] = o["sup"]
        k = learn_names(nb, rows)
        for r in rows:
            if r["sup"].startswith("#") and SUPMAP.get(r["sup"][1:]): r["sup"] = SUPMAP[r["sup"][1:]]
        if k: hn.append(f"『納期回答』のタブの受注一覧から、仕入先の名前を {k}社ぶん 付けました")
    H = History(rows, today)
    out = {"hist": {"rows": len(rows), "sups": len({supkey(r["sup"]) for r in rows}), "span": H.span, "notes": hn}, "files": []}
    for p in req_paths:
        items, rn = read_request(p)
        res = []
        for it in items:
            s = H.suggest(it["model"], it["maker"], it["name"])
            res.append(dict(it, **s))
        cnt = defaultdict(int)
        for r in res: cnt[r["label"]] += 1
        out["files"].append({"file": os.path.basename(p), "notes": rn, "items": res, "count": dict(cnt)})
    return out


def run_dir(vdir, name=None, roles=("発注の記録", "見積依頼"), today=None):
    """アプリの枠(フォルダ)から: roles[0] = 過去の発注の記録(CSV・Excel・zip) / roles[1] = 見積の依頼(部品のリスト)"""
    def files(role):
        d = os.path.join(vdir, role)
        return [os.path.join(d, f) for f in sorted(os.listdir(d)) if not f.startswith((".", "_"))] if os.path.isdir(d) else []
    hp, rp = files(roles[0]), files(roles[1])
    warn = []
    if not hp: warn.append("過去の発注の記録(販売管理の『受注検索』の一覧)が入っていません。左の枠に入れてください")
    if not rp: warn.append("見積の依頼(部品のリスト)が入っていません。右の枠に入れてください")
    # 名前の手がかり: 『納期回答』のタブに入れた受注残の一覧(受注No と 仕入先名)。受注検索には仕入先CD しか無いため
    nr_lists = []
    base = os.path.dirname(os.path.dirname(os.path.abspath(vdir)))
    for sd in sorted(os.listdir(os.path.join(base, "keep_nr"))) if os.path.isdir(os.path.join(base, "keep_nr")) else []:
        d = os.path.join(base, "keep_nr", sd, "受注一覧")
        if os.path.isdir(d): nr_lists += [os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith((".csv", ".xlsx", ".xlsm"))]
    o = run(hp, rp, today, nr_lists) if hp else {"hist": {"rows": 0, "sups": 0, "span": ("", ""), "notes": []}, "files": []}
    if hp and not o["hist"]["rows"]: warn.append("過去の発注の記録から、1行も読めませんでした(『型番』と『仕入先』の見出しが必要です)")
    cnt = defaultdict(int)
    for f in o["files"]:
        for k, v in f["count"].items(): cnt[k] += v
    o["count"] = dict(cnt)
    return {"vendor": name or os.path.basename(vdir), "warnings": warn, "pairs": [], "ir": o}
