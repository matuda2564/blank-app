# -*- coding: utf-8 -*-
"""納期回答: このパソコンの Outlook(従来版)に届いているメールから、仕入先の回答らしいものを探す。

- 読むのは、このパソコンの Outlook が すでに受信しているメールだけ。外へは送らない。パスワードも使わない。
- メールの本文は保存しない(その場で読んで、画面に出すだけ)。覚えるのは『差出人 → 仕入先』と『片づけたメールの目印』だけ(_mail.json)。
- メールから勝手に回答を入れない。『このメールは、この注文の、この日付では?』という案を出し、人が押して決める。
"""
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile

import nr_match as M

# ---- Outlook から読む(Windows だけ。PowerShell 経由 = 追加の部品が要らない) ----
_PS = r'''
$ErrorActionPreference = 'Stop'
$days = [int]$env:NRMAIL_DAYS
$out = $env:NRMAIL_OUT
$utf8 = New-Object Text.UTF8Encoding($false)
try {
  $ol = New-Object -ComObject Outlook.Application
  $ns = $ol.GetNamespace('MAPI')
  $cut = (Get-Date).AddDays(-$days)
  $res = New-Object System.Collections.ArrayList
  function Walk($f, $depth) {
    try {
      $items = $f.Items
      $items.Sort('[ReceivedTime]', $true)
      $n = 0
      foreach ($m in $items) {
        $n++
        if ($n -gt 4000) { break }
        try {
          if ($m.Class -ne 43) { continue }
          if ($m.ReceivedTime -lt $cut) { break }
          $addr = $m.SenderEmailAddress
          if ($m.SenderEmailType -eq 'EX') { try { $addr = $m.Sender.GetExchangeUser().PrimarySmtpAddress } catch {} }
          $att = @()
          foreach ($a in $m.Attachments) { $att += [string]$a.FileName }
          $b = [string]$m.Body
          if ($b.Length -gt 6000) { $b = $b.Substring(0, 6000) }
          $cv = ''; try { $cv = [string]$m.ConversationID } catch {}
          [void]$res.Add(@{ id = [string]$m.EntryID; conv = $cv; at = $m.ReceivedTime.ToString('yyyy-MM-dd HH:mm'); from = [string]$m.SenderName; addr = [string]$addr; subject = [string]$m.Subject; body = $b; att = $att; folder = [string]$f.Name })
        } catch {}
      }
    } catch {}
    if ($depth -lt 3) { foreach ($s in $f.Folders) { Walk $s ($depth + 1) } }
  }
  Walk $ns.GetDefaultFolder(6) 0
  $json = ConvertTo-Json -InputObject @{ ok = $true; mails = @($res) } -Depth 5 -Compress
  [IO.File]::WriteAllText($out, $json, $utf8)
} catch {
  $e = $_.Exception
  $json = ConvertTo-Json -InputObject @{ ok = $false; error = [string]$e.Message; hr = ('{0:X8}' -f $e.HResult); kind = [string]$e.GetType().FullName } -Compress
  [IO.File]::WriteAllText($out, $json, $utf8)
}
'''


def _why(msg, hr=""):
    # よくある原因を、ふつうの言葉にする(分からないものは、そのまま見せる = 直す手がかりにする)
    t = (msg or "") + " " + (hr or "")
    if "80040154" in t or "REGDB_E_CLASSNOTREG" in t or "クラスが登録されていません" in t: return "このパソコンで、従来版の Outlook が見つかりませんでした(新しい Outlook だけでは、読めません)"
    if "80080005" in t or "CO_E_SERVER_EXEC_FAILURE" in t: return "Outlook を呼び出せませんでした。Outlook を『管理者として実行』で開いていると、読めません。Outlook をふつうに開き直してから、もう一度 押してください"
    if "800706BA" in t or "800706BE" in t: return "Outlook が応答しませんでした。Outlook を開いた状態で、もう一度 押してください"
    if "80004005" in t or "80004004" in t: return "Outlook に、読み取りを断られました(会社の設定か、ウイルス対策ソフトが止めている可能性があります)"
    return ""


def fetch(days=14, timeout=300):
    """Outlook の受信トレイ(下のフォルダーも)から、直近 days 日のメールを読む → ([mail], エラーの文)"""
    if not sys.platform.startswith("win"): return [], "Outlook を読めるのは、Windows のパソコンだけです"
    fd, out = tempfile.mkstemp(suffix=".json"); os.close(fd)
    env = dict(os.environ, NRMAIL_DAYS=str(max(1, min(60, int(days)))), NRMAIL_OUT=out)
    try:
        # スクリプトは、引数として そのまま渡す(標準入力から流すと、複数行の命令が実行されないことがある = build 80 までの不具合)
        p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PS], env=env, capture_output=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        raw = open(out, "rb").read().decode("utf-8", "replace").strip()
        if raw:
            j = json.loads(raw)
            if isinstance(j, dict) and j.get("ok"):
                mails = j.get("mails") or []
                if isinstance(mails, dict): mails = [mails]
                return [m for m in mails if isinstance(m, dict)], ""
            if isinstance(j, dict):
                det = f"{j.get('error') or ''} [{j.get('hr') or ''}]".strip()
                return [], (_why(j.get("error"), j.get("hr")) or "Outlook から読めませんでした") + "(くわしく: " + det[:300] + ")"
        err = ((p.stderr or b"").decode("cp932", "replace").strip() or (p.stdout or b"").decode("cp932", "replace").strip())
        first = " / ".join(l.strip() for l in err.splitlines()[:3] if l.strip())[:300]
        return [], (_why(err) or "Outlook から読めませんでした") + f"(くわしく: 終了の番号 {p.returncode}" + (" / " + first if first else " / 何も返ってきませんでした") + ")"
    except FileNotFoundError: return [], "このパソコンで、PowerShell が見つかりませんでした"
    except subprocess.TimeoutExpired: return [], "Outlook の読み込みに、時間がかかりすぎました(日数を短くして、もう一度。Outlook に確認の窓が出ていないかも、見てください)"
    except Exception as e: return [], f"Outlook から読めませんでした(くわしく: {type(e).__name__}: {str(e)[:200]})"
    finally:
        try: os.remove(out)
        except Exception: pass


# ---- メールを、注文に結ぶ(ここから下は、Outlook が無くても動く = 試験できる) ----
_QUOTE = re.compile(r"^\s*(-{3,}\s*Original Message|-{3,}\s*元のメッセージ|差出人\s*[:：]|送信者\s*[:：]|From\s*[:：]|_{10,}|On .{5,80} wrote:|.{0,60}(wrote|書きました)\s*[:：]?\s*$)", re.I)
_ANSW = ("納期", "完了", "予定", "出荷", "納入", "納品", "作業日", "施工", "お届け", "入荷", "回答", "着工", "発送", "可能")
_NOT = ("希望", "ご注文日", "注文日", "発行日", "見積日", "有効期限", "送信日時", "作成日")


def _norm(s):
    return re.sub(r"[\s\-‐ー－_/.,()・:：「」『』【】\[\]<>様殿]", "", M.nf(s)).upper()


def own_text(body):
    """本文のうち、相手が今回 書いた部分だけ(引用された前のメールは除く)"""
    out = []
    for ln in (body or "").replace("\r", "").split("\n"):
        if _QUOTE.search(ln): break
        if ln.lstrip().startswith(">"): continue
        out.append(ln)
    return "\n".join(out)


def mail_dates(text, at):
    """本文から、回答の日付の候補 → [(ISO, 表記, その行)]。『納期・完了・予定』などの言葉と同じ行(か、すぐ前の行)にある日付だけ"""
    try: base = datetime.date.fromisoformat((at or "")[:10])
    except Exception: base = datetime.date.today()
    lines = [l.strip() for l in text.split("\n")]; out = []; seen = set()
    for i, ln in enumerate(lines):
        if not ln: continue
        ctx = ln + " " + (lines[i - 1] if i else "")
        for iso, disp, pos, full, end in M._doc_dates(ln, base.year):
            near = ln[max(0, pos - 12): end + 10]
            if any(w in near for w in _NOT): continue
            if not any(w in ctx for w in _ANSW): continue
            try: d = datetime.date.fromisoformat(iso)
            except Exception: continue
            if not full and (base - d).days > 60: d = d.replace(year=d.year + 1)        # 12月のメールに『1/12』→ 翌年
            if (base - d).days > 3 or (d - base).days > 400: continue                 # 過ぎた日付・遠すぎる日付は、回答ではない
            iso = d.isoformat()
            if iso in seen: continue
            seen.add(iso); out.append((iso, f"{d.year}/{d.month}/{d.day}", ln[:160]))
    return out


_FIN = re.compile(r"(完了|終了|終わり|納品|納入|設置|取付|修理|交換|出荷|発送)\s*(を)?\s*(いた|致)?しました|終わりました|完了です|完了となりました|済み(です|ました)|完了(の)?(ご)?(報告|連絡)")


def is_fin(text):
    """『終わりました』の連絡か(『完了予定』『完了する見込み』は、終わっていない)"""
    for ln in text.split("\n"):
        if _FIN.search(ln) and not any(w in ln for w in ("予定", "見込", "でしょうか", "ますか", "したか", "?", "?", "ください", "次第", "たら")): return ln.strip()[:160]
    return ""


def thread_key(mail):
    """同じやり取り(返信の続き)を見分ける目印。Outlook の会話の番号。無ければ、差出人 + 件名(Re: などを外す)"""
    if mail.get("conv"): return "c:" + str(mail["conv"])[:120]
    sub = re.sub(r"^\s*((RE|FW|FWD|返信|転送)\s*[:：]\s*)+", "", M.nf(mail.get("subject") or ""), flags=re.I)
    return "s:" + (mail.get("addr") or "").lower() + "|" + _norm(sub)[:80]


def subj_key(mail, sup=""):
    """件名で見分ける目印(新しいメールで来ても、件名が同じなら同じ注文にするため)。仕入先(分からなければ差出人のアドレス)+ 件名(Re: などを外す)。件名が空なら、目印なし"""
    sub = _norm(re.sub(r"^\s*((RE|FW|FWD|返信|転送)\s*[:：]\s*)+", "", M.nf(mail.get("subject") or ""), flags=re.I))[:80]
    if len(sub) < 2: return ""
    return "j:" + (M.supkey(sup) if sup else (mail.get("addr") or "").lower()) + "|" + sub


def _bi(s):
    return {s[i:i + 2] for i in range(len(s) - 1)}


def guess_sup(mail, sups, senders):
    """差出人 → 仕入先。①人が教えたもの ②差出人の名前・署名に、仕入先の名前が入っている"""
    addr = (mail.get("addr") or "").lower()
    if addr and senders.get(addr): return senders[addr], "覚えた差出人"
    dom = addr.split("@")[-1] if "@" in addr else ""
    if dom and senders.get("@" + dom): return senders["@" + dom], "覚えた差出人(同じ会社のアドレス)"
    head = M.supkey(mail.get("from") or ""); tail = M.supkey(own_text(mail.get("body") or "")[-400:])
    hit = [s for s in sups if len(M.supkey(s)) >= 3 and (M.supkey(s) in head or M.supkey(s) in tail)]
    if len(hit) == 1: return hit[0], "署名の会社名"
    return "", ""


def _scan(text, orders, sup, tag=""):
    t = M.nf(text); nt = _norm(text); bt = _bi(nt); out = []; got = set()
    byno = {o["no"]: o for o in orders}

    def add(o, how):
        if o["no"] not in got: got.add(o["no"]); out.append((o, how + tag))
    for m in re.finditer(r"(?<!\d)(\d{2,3})\s*[-‐ー－]\s*(\d{7})(?!\d)", t):
        if m.group(2) in byno: add(byno[m.group(2)], "注番")
    for m in re.finditer(r"(?<!\d)(\d{7})(?!\d)", t):
        if m.group(1) in byno and (not sup or M.supkey(byno[m.group(1)]["sup"]) == M.supkey(sup)): add(byno[m.group(1)], "注番")
    for m in re.finditer(r"(?<!\d)(\d{11})(?!\d)", t):
        for o in orders:
            if m.group(1) in re.sub(r"\D", " ", o.get("cno") or "").split(): add(o, "京セラの番号")
    if sup:
        for o in orders:
            if M.supkey(o["sup"]) != M.supkey(sup): continue
            mm = _norm(o.get("memo") or ""); mk = M.mkey(o["model"])
            if len(mm) >= 5 and (mm in nt or len(_bi(mm) & bt) / max(1, len(_bi(mm))) >= 0.8): add(o, "物件名")
            elif len(mk) >= 6 and re.search(r"\d", mk) and mk in M.mkey(text): add(o, "型式")
    return out


def link(mail, orders, sup):
    """メール → 注文の候補。①こちらの注番 ②京セラの番号 ③その仕入先の注文のうち、物件名(か型式)が本文・件名・添付の名前に出ているもの。
    相手が今回 書いた部分に手がかりが無ければ、引用された前のメール(こちらが送った依頼には、注番や物件名が書いてあることが多い)も見る"""
    body = (mail.get("body") or ""); own = own_text(body)
    out = _scan(" ".join([mail.get("subject") or "", " ".join(mail.get("att") or []), own]), orders, sup)
    if not out and len(body) > len(own) + 20: out = _scan(body, orders, sup, "(引用された前のメールの中)")
    return out


_IDS = re.compile(r"\d+\s*号\s*[機炉基台]|[A-Z]{1,4}\s*-?\s*\d{1,4}\s*号?[機炉]?|\d+\s*-\s*\d+[A-Z]+")


def rank(mail, mine, dates=()):
    """言い方が違うメール向け: その仕入先の注文を、メールとの近さで並べる → [(注文, 点)]。
    点 = 物件名の文字(2文字ずつ)がメールにどれだけ出ているか + 号機・号炉などの番号が合えば加点(違う番号なら減点)+ 回答の日付が希望日に近ければ少し加点"""
    text = M.nf(" ".join([mail.get("subject") or "", " ".join(mail.get("att") or []), own_text(mail.get("body") or "")])); nt = _norm(text); bt = _bi(nt)
    tids = {_norm(x) for x in _IDS.findall(text.upper())}; out = []
    for o in mine:
        memo = M.nf(o.get("memo") or ""); mm = _norm(memo); sc = 0.0
        if len(mm) >= 3: sc = len(_bi(mm) & bt) / max(1, len(_bi(mm)))
        oids = {_norm(x) for x in _IDS.findall(memo.upper())}
        if oids and tids: sc += 0.5 if oids & tids else -0.3
        for d in dates:
            try:
                if o.get("want") and abs((datetime.date.fromisoformat(d[0]) - datetime.date.fromisoformat(o["want"])).days) <= 7: sc += 0.1; break
            except Exception: pass
        out.append((o, round(sc, 3)))
    out.sort(key=lambda x: -x[1])
    return out


def suggest(mails, orders, mem):
    """→ {"items": [回答らしいメール], "unknown": [仕入先が分からない差出人]}"""
    sups = sorted({o["sup"] for o in orders if o["sup"]}); senders = mem.get("senders") or {}; done = mem.get("done") or {}; links = mem.get("links") or {}
    byno = {o["no"]: o for o in orders}
    items, unk = [], {}
    for m in sorted(mails, key=lambda x: x.get("at") or "", reverse=True):
        mid = m.get("id") or ""
        if not mid or mid in done: continue
        sup, by = guess_sup(m, sups, senders)
        cands = link(m, orders, sup); key = thread_key(m); skey = subj_key(m, sup); lk = byno.get((links.get(key) or {}).get("no")); how = "前に結びつけた"
        if not lk and skey:                               # 返信ではなく、新しいメールで来た → 件名が同じなら、同じ注文
            lk = byno.get((links.get(skey) or {}).get("no")); how = "前に結びつけた(件名が同じ)"
        if lk: cands = [(lk, how)] + [c for c in cands if c[0]["no"] != lk["no"]]      # 人が1回 結びつけた やり取りは、次からも同じ注文
        if not sup and not lk and not any(h in ("注番", "京セラの番号") for _, h in cands):
            a = (m.get("addr") or "").lower()
            if a:
                u = unk.setdefault(a, {"addr": a, "from": m.get("from") or "", "n": 0, "last": m.get("at") or ""}); u["n"] += 1
            continue
        if not sup and cands: sup = cands[0][0]["sup"]; by = "注番"
        own = own_text(m.get("body") or ""); ds = mail_dates(own, m.get("at")); fin = is_fin(own)
        mine = [o for o in orders if sup and M.supkey(o["sup"]) == M.supkey(sup)]
        if not cands and len(mine) == 1: cands = [(mine[0], "この仕入先の注文は1件だけ")]
        rk = rank(m, mine, ds)
        if not cands and len(rk) >= 2 and rk[0][1] >= 0.45 and rk[0][1] - rk[1][1] >= 0.15: cands = [(rk[0][0], "物件名が似ている(確かめてください)")]      # 言い方が少し違うだけ → いちばん近い1件を案にする(2件が競るときは、決めない)
        mine = [o for o, _ in rk]
        if not cands and not ds and not fin: continue                 # 仕入先からのメールだが、注文にも日付にも当たらない(あいさつ・請求など)→ 出さない
        items.append({"id": mid, "at": m.get("at") or "", "from": m.get("from") or "", "addr": (m.get("addr") or "").lower(), "subject": (m.get("subject") or "")[:120], "att": [str(a)[:80] for a in (m.get("att") or [])][:6],
                      "sup": sup, "sup_by": by, "cands": [{"no": o["no"], "model": o["model"], "memo": o.get("memo") or "", "want_s": o["want_s"], "ans_s": o["ans_s"], "how": h} for o, h in cands][:8],
                      "dates": [{"ans": d[0], "ans_s": d[1], "line": d[2]} for d in ds][:4], "fin": fin, "key": key, "skey": skey, "linked": bool(lk),
                      "open": [{"no": o["no"], "model": o["model"], "memo": o.get("memo") or "", "want_s": o["want_s"]} for o in mine][:60]})
    return {"items": items, "unknown": sorted(unk.values(), key=lambda u: -u["n"])[:60], "sups": sups}


# ---- 覚え(_mail.json): 差出人 → 仕入先 / 片づけたメール ----
def mem_load(vdir):
    try:
        with open(os.path.join(vdir, "_mail.json"), encoding="utf-8") as f: m = json.load(f)
    except Exception: m = {}
    m.setdefault("senders", {}); m.setdefault("done", {}); m.setdefault("links", {})
    return m


def mem_save(vdir, m):
    lim = (datetime.date.today() - datetime.timedelta(days=90)).isoformat()
    m["done"] = {k: v for k, v in m["done"].items() if v >= lim}
    lim2 = (datetime.date.today() - datetime.timedelta(days=400)).isoformat()
    m["links"] = {k: v for k, v in m["links"].items() if (v.get("at") or "") >= lim2}
    with open(os.path.join(vdir, "_mail.json"), "w", encoding="utf-8") as f: json.dump(m, f, ensure_ascii=False)


def set_sender(vdir, addr, sup, whole=False):
    """『この差出人は、この仕入先』を覚える(sup が空なら消す)。whole=True なら、同じ会社のアドレス(@より後ろ)全部"""
    addr = (addr or "").strip().lower()
    if not addr or not os.path.isdir(vdir): return False
    m = mem_load(vdir); key = "@" + addr.split("@")[-1] if whole and "@" in addr else addr
    if sup: m["senders"][key] = sup
    else: m["senders"].pop(key, None)
    mem_save(vdir, m); return True


def set_done(vdir, mid, on=True):
    if not mid or not os.path.isdir(vdir): return False
    m = mem_load(vdir)
    if on: m["done"][mid] = datetime.date.today().isoformat()
    else: m["done"].pop(mid, None)
    mem_save(vdir, m); return True


def set_link(vdir, key, no):
    """『このやり取りは、この注文』を覚える(no が空なら消す)。変えるまで、ずっと同じ注文に結ぶ"""
    if not key or not os.path.isdir(vdir): return False
    m = mem_load(vdir)
    if no: m["links"][key] = {"no": M.nf(no), "at": datetime.date.today().isoformat()}
    else: m["links"].pop(key, None)
    mem_save(vdir, m); return True


def count(vdir, auto):
    """案どおりだったか、人が選び直したかを数える(月ごと)。『手で選ぶ回数が多いか』を、あとで判断するため"""
    if not os.path.isdir(vdir): return
    m = mem_load(vdir); ym = datetime.date.today().isoformat()[:7]
    st = m.setdefault("stats", {}).setdefault(ym, {"auto": 0, "pick": 0}); st["auto" if auto else "pick"] += 1
    m["stats"] = dict(sorted(m["stats"].items())[-12:]); mem_save(vdir, m)
