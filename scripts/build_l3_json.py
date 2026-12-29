#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""L3指数出馬表 CSV → data/l3/{date}.json 変換スクリプト（Python標準ライブラリのみ）

やること:
  1. keiba/nar_l3/{date}_{場}_*L3指数出馬表.csv を読み、スマホ用出馬表ビューアが
     表示しやすい形の JSON（data/l3/{date}.json）に変換する。
      ・馬番・馬名・騎手・斤量・性齢・枠・人気/単勝オッズ・総合指数・素点・補正・
        Best3・追走指数・L3指数・偏差値（Best3指数を全体分布で偏差値化）・調子・脚質・
        直近走・根拠・補正タグ・適性バッジ
      ・3指数トップ（総合トップ / 追走トップ / L3トップ）の印 top_idx / top_follow / top_l3
        （PDF版と同じく、実測値のある馬だけが対象。JRA仮評価・指数なしは除外。同値タイは全員に印）
      ・予想隊列（ハナ・好位・中団・後方）と想定ペース
        （nar_l3/formation.py の判定ロジックをそのまま移植。CSVの脚質・4角位置率・追走指数から判定）
  2. data/today.json に L3 の存在フラグ（tracks[t].has_l3 / races[].has_l3 / l3 メタ）を付ける。
     index.html はフラグがある行だけ「L3 出馬表」ボタンを出し、タップ時に初めて
     data/l3/{date}.json を読み込む（軽量設計）。

使い方:
    python3 scripts/build_l3_json.py                 # 今日（JST）のぶんを変換
    python3 scripts/build_l3_json.py --date 2026-12-29
    python3 scripts/build_l3_json.py --date 2026-12-29 --l3-dir ../../../nar_l3 --keep-today
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import math
import os
import re
import shutil
import sys
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SITE_DIR = os.path.dirname(SCRIPT_DIR)                 # .../keiba/nar-live-site
DATA_DIR = os.path.join(SITE_DIR, "data")
L3_OUT_DIR = os.path.join(DATA_DIR, "l3")
TODAY_JSON = os.path.join(DATA_DIR, "today.json")
DEFAULT_L3_DIR = os.path.join(os.path.dirname(SITE_DIR), "nar_l3")   # .../keiba/nar_l3

RED_TOP = "#A00000"

# today.json に slug がない場合の場所→slug（update_today.py の TRACK_DEFS と同じもの）
SLUG_FALLBACK = {
    "帯広": "obihiro", "門別": "monbetsu", "盛岡": "morioka", "水沢": "mizusawa",
    "浦和": "urawa", "船橋": "funabashi", "大井": "oi", "川崎": "kawasaki",
    "金沢": "kanazawa", "笠松": "kasamatsu", "名古屋": "nagoya", "園田": "sonoda",
    "姫路": "himeji", "高知": "kochi", "佐賀": "saga",
}

# ---------------------------------------------------------------------------
# その日のデータ鮮度メモ（CSV・まとめファイルから抜き出した事実）
#   freshness … 指数の基にした確定結果がどこまでか
#   built     … 出馬表CSVの作成時刻
#   race_notes … レース別の軽い注記（"場:レース番号" キー）
# ---------------------------------------------------------------------------
DAY_META = {
    "2026-12-29": {
        "tracks": {
            "大井": {"freshness": "12/27確定分まで反映（12/28の結果は未反映）", "built": "2026-12-28 23:41"},
            "高知": {"freshness": "12/27確定分まで反映（12/28の結果は未反映）", "built": "2026-12-28 23:42"},
            "水沢": {"freshness": "12/28確定分まで反映", "built": "2026-12-29 10:41"},
            "園田": {"freshness": "12/28確定分まで反映", "built": "2026-12-29 11:04"},
            "笠松": {"freshness": "12/28確定分まで反映", "built": "2026-12-29 13:25"},
        },
        "race_notes": {
            "大井:9": "第72回 東京大賞典GI（JpnI・15:40発走）。中央所属のメルカントゥール・フォーエバーヤングは地方走歴がないためJRA仮評価。前日発売の単勝は⑤フォーエバーヤング1.6倍→⑧アウトレンジ4.5倍→⑪ディクテオン5.9倍（20:51時点）。",
        },
    },
}

ZONES = ("ハナ", "好位", "中団", "後方")
ZONE_SUB = ("逃げ", "先行", "差し", "追込")
KEMEI = ("メイショウ", "レインボー", "アドマイヤ", "サンライズ", "マイネル",
         "エイシン", "トーセン", "シンボリ", "キタサン", "ウイン", "ダイワ",
         "タガノ", "サトノ", "ロード", "ニシノ")
PACE_ORDER = ("スロー", "スロー〜平均", "平均", "平均〜やや速め", "やや速め", "やや速め〜ハイ")


def short_name(name, maxlen=9):
    nm = (name or "").strip()
    if len(nm) <= maxlen:
        return nm
    for pre in KEMEI:
        if nm.startswith(pre) and len(nm) - len(pre) >= 3:
            nm = nm[len(pre):]
            break
    if len(nm) <= maxlen:
        return nm
    return nm[:maxlen] + "…"


# ---------------------------------------------------------------------------
# 予想隊列（nar_l3/formation.py の判定ロジックを移植・引数はCSV列）
# ---------------------------------------------------------------------------
def _assign(z, has_escape_style):
    sl, sc, p = z["style"], z["style_score"], z["pos"]
    if sl == "逃":
        zid = 0
    elif sl == "先":
        zid = 1
    elif sl == "差":
        zid = 2
    elif sl == "追":
        zid = 3
    elif p is not None:
        zid = 1 if p >= 0.70 else (2 if p >= 0.45 else 3)
    else:
        return None
    promoted = False
    if p is not None:
        if zid == 0 and p < 0.55:
            zid = 1
        elif zid == 1 and p < 0.45:
            zid = 2
        elif zid == 2 and p >= 0.82:
            zid = 1
        elif zid == 2 and p < 0.38:
            zid = 3
        elif zid == 3 and p >= 0.55:
            zid = 2
    if not has_escape_style and zid == 1:
        f = z["follow"]
        if sc is not None and sc <= 0.22:
            zid, promoted = 0, True
        elif p is not None and p >= 0.90 and f is not None and f >= 60.0:
            zid, promoted = 0, True
    return zid, promoted


def _sort_key(it):
    f, p = it.get("follow"), it.get("pos")
    return (-(f if f is not None else -999.0),
            -(p if p is not None else -999.0),
            it["num"] if it["num"] is not None else 99)


def estimate_pace(zones, real_escape_n):
    hana = zones[0]["horses"]
    kou = zones[1]["horses"]
    n_h = len(hana)
    n_f = n_h + len(kou)
    score = 0
    if real_escape_n == 0:
        score -= 1
    if n_h == 0:
        score -= 1
    elif n_h == 1:
        pass
    elif n_h == 2:
        score += 1
    else:
        score += 2
    if n_f >= 6:
        score += 1
    elif n_f <= 3:
        score -= 1
    ff = [x["follow"] for x in hana + kou if x.get("follow") is not None]
    hi = sum(1 for v in ff if v >= 60.0)
    if hi >= 2:
        score += 1
    if ff and max(ff) >= 64.0:
        score += 1
    if ff and max(ff) < 52.0:
        score -= 1
    if not ff and score > 0:
        score = 0
    if score >= 5:
        label, key = "ハイ", "fast"
    else:
        idx = max(0, min(len(PACE_ORDER) - 1, score + 2))
        label = PACE_ORDER[idx]
        key = "slow" if idx <= 1 else ("fast" if idx >= 4 else "mid")
    return {"label": label, "key": key, "score": score}


def build_summary(zones, has_escape, pace, unknown):
    parts = []
    hana = zones[0]["horses"]
    kou = zones[1]["horses"]
    front = hana + kou

    def fs(x):
        return ("追%.1f" % x["follow"]) if x.get("follow") is not None else "追—"

    if hana:
        lab = "逃げ候補" if has_escape else "ハナ想定"
        tops = hana[:2]
        seg = "／".join("%s（%s）" % (x["name"], fs(x)) for x in tops)
        if len(hana) > 2:
            seg += " ほか%d頭" % (len(hana) - 2)
        parts.append("%s %s" % (lab, seg))
    else:
        parts.append("逃げ手不在")
    if len(hana) >= 2:
        parts.append("ハナ争い%d頭" % len(hana))
    n_in = sum(1 for x in front if 1 <= (x.get("waku") or 0) <= 4)
    n_out = sum(1 for x in front if not (1 <= (x.get("waku") or 0) <= 4))
    parts.append("先行勢%d頭（内%d・外%d）" % (len(front), n_in, n_out))
    ff = [x["follow"] for x in front if x.get("follow") is not None]
    if n_out >= 2 and ff:
        fo = [x["follow"] for x in front if not (1 <= (x.get("waku") or 0) <= 4) and x.get("follow") is not None]
        fi = [x["follow"] for x in front if 1 <= (x.get("waku") or 0) <= 4 and x.get("follow") is not None]
        if fo and (not fi or max(fo) >= max(fi)):
            parts.append("外枠先行に要注意")
    if unknown:
        parts.append("不明%d頭" % len(unknown))
    return " ｜ ".join(parts)


def build_formation(zrows, top_follow_nums):
    has_escape = any(z["style"] == "逃" for z in zrows)
    real_escape_n = sum(1 for z in zrows if z["style"] == "逃")
    zones = [{"key": i, "label": ZONES[i], "sub": ZONE_SUB[i], "horses": []} for i in range(4)]
    unknown = []
    for z in zrows:
        r = _assign(z, has_escape)
        it = {
            "num": z["num"], "waku": z["waku"], "name": z["name"], "short": short_name(z["name"]),
            "follow": z["follow"], "pos": z["pos"], "style": z["style"],
            "top_follow": z["num"] in top_follow_nums,
        }
        if r is None:
            unknown.append(it)
            continue
        zid, promoted = r
        it["promoted"] = promoted
        it["zone"] = zid
        zones[zid]["horses"].append(it)

    if not zones[0]["horses"] and zones[1]["horses"]:
        best = sorted(zones[1]["horses"], key=_sort_key)[0]
        zones[1]["horses"].remove(best)
        best["promoted"] = True
        best["zone"] = 0
        zones[0]["horses"].append(best)

    for zn in zones:
        zn["horses"].sort(key=_sort_key)
    unknown.sort(key=lambda x: (x["num"] if x["num"] is not None else 99))

    pace = estimate_pace(zones, real_escape_n)
    summary = build_summary(zones, has_escape, pace, unknown)

    # 表示に不要な内部値は落とす
    for zn in zones:
        for it in zn["horses"]:
            it.pop("pos", None)
            it.pop("style", None)
    for it in unknown:
        it.pop("pos", None)
        it.pop("style", None)
    return {"summary": summary, "has_escape": has_escape, "zones": zones, "unknown": unknown, "pace": pace}


# ---------------------------------------------------------------------------
def fnum(v):
    """空文字・None・NaN は None、それ以外は float。"""
    if v is None:
        return None
    s = str(v).strip()
    if s == "" or s in ("—", "-"):
        return None
    try:
        x = float(s)
    except ValueError:
        return None
    if math.isnan(x):
        return None
    return x


def inum(v):
    x = fnum(v)
    return int(x) if x is not None else None


def fmt_time(raw):
    s = str(raw or "").strip()
    if re.fullmatch(r"\d{3,4}", s):
        s = s.zfill(4)
        return s[:2] + ":" + s[2:]
    return s


def dist_label(surface, dist):
    s = (surface or "").strip()
    d = (dist or "").strip()
    if not d:
        return ""
    if s == "ダート" or s == "ダ":
        return "ダ" + d + "m"
    if s.startswith("芝"):
        return "芝" + d + "m"
    if s.startswith("サンド"):
        return "沙" + d + "m"
    if s.startswith("直") or "ばんえい" in s:
        return s if "m" in s else s + d + "m"
    return s + d + "m"


def parse_recent(text):
    out = []
    t = (text or "").strip()
    if not t or t == "—":
        return out
    for seg in t.split("→"):
        seg = seg.strip()
        if seg:
            out.append(seg)
    return out


def count_pdf_pages(path):
    """PDFのページ数を数える。pypdf があれば優先、なければ簡易正規表現で代替。"""
    try:
        from pypdf import PdfReader  # type: ignore
        return len(PdfReader(path).pages)
    except Exception:  # noqa: BLE001
        pass
    try:
        with open(path, "rb") as f:
            b = f.read()
        n = len(re.findall(rb"/Type\s*/Page\b(?!s)", b))
        return n or None
    except Exception:  # noqa: BLE001
        return None


def find_track_pdf(l3_dir, date_str, track):
    """その日・その場の L3指数出馬表PDF（例: 2026-12-29_大井_全12R_L3指数出馬表.pdf）を探す。"""
    pats = [f"{date_str}_{track}_*L3指数出馬表.pdf", f"{date_str}_{track}_L3指数出馬表.pdf"]
    cands = []
    for pat in pats:
        cands.extend(glob.glob(os.path.join(l3_dir, pat)))
    cands = sorted(set(cands))
    if not cands:
        return None
    rev = [c for c in cands if "改訂版" in os.path.basename(c)]
    pool = rev or cands
    return max(pool, key=os.path.getmtime)


def load_best3_dist(l3_dir):
    p = os.path.join(l3_dir, "best3_dist.json")
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("sd"):
            return {"mean": float(d["mean"]), "sd": float(d["sd"]), "n": d.get("n")}
    except Exception as e:  # noqa: BLE001
        print(f"  ! best3_dist.json を読めませんでした（偏差値は省略）: {e}", file=sys.stderr)
    return None


def hensachi(best3, dist):
    if best3 is None or not dist or not dist.get("sd"):
        return None
    v = 50.0 + 10.0 * (best3 - dist["mean"]) / dist["sd"]
    return round(v, 1)


def parse_md_built(l3_dir, date_str, track):
    """出馬表.md の『作成: YYYY-MM-DD HH:MM』を作成本体の時刻として拾う（DAY_METAが無い日の保険）。"""
    for pat in (f"{date_str}_{track}_*L3指数出馬表.md", f"{date_str}_{track}_L3指数出馬表.md"):
        for p in glob.glob(os.path.join(l3_dir, pat)):
            try:
                with open(p, encoding="utf-8") as f:
                    for _ in range(12):
                        line = f.readline()
                        m = re.search(r"作成:\s*(\d{4}-\d{2}-\d{2}\s+\d{1,2}:\d{2})", line)
                        if m:
                            return m.group(1)
            except Exception:  # noqa: BLE001
                pass
    return ""


def build(date_str, l3_dir, site_dir, keep_today=False):
    data_dir = os.path.join(site_dir, "data")
    l3_out_dir = os.path.join(data_dir, "l3")
    today_path = os.path.join(data_dir, "today.json")
    os.makedirs(l3_out_dir, exist_ok=True)

    files = sorted(glob.glob(os.path.join(l3_dir, f"{date_str}_*L3指数出馬表.csv")))
    if not files:
        print(f"! {date_str} のL3指数出馬表CSVが見つかりません（{l3_dir}）", file=sys.stderr)
        return 1

    dist = load_best3_dist(l3_dir)
    meta = DAY_META.get(date_str, {})
    meta_tracks = meta.get("tracks", {})
    race_notes = meta.get("race_notes", {})

    # ---- PDF同梱用（暗号化前の平文PDFを置く場所。前日以前の古いPDFは掃除する） ----
    pdf_out_dir = os.path.join(l3_out_dir, "pdf")
    os.makedirs(pdf_out_dir, exist_ok=True)
    for p in glob.glob(os.path.join(pdf_out_dir, "*")):
        bn = os.path.basename(p)
        if not bn.startswith(date_str + "_") and os.path.isfile(p):
            try:
                os.remove(p)
            except OSError:
                pass

    # ---- CSV読み込み（場ごとにレース番号でまとめる） ----
    by_track = {}
    used_files = []
    dups = 0
    for p in files:
        fn = os.path.basename(p)
        with open(p, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        if not rows:
            continue
        used = False
        for r in rows:
            track = (r.get("track") or "").strip()
            rn = inum(r.get("race"))
            if not track or rn is None:
                continue
            tr = by_track.setdefault(track, {"races": {}, "file": fn})
            slot = tr["races"].setdefault(rn, {"file": fn, "rows": []})
            if slot["file"] != fn:
                # 別ファイルにも同じ (場, レース) があった（例: ファイナル等の別CSV）→ 先に読んだ方を優先
                dups += 1
                continue
            slot["rows"].append(r)
            used = True
        if used:
            used_files.append(fn)
    if dups:
        print(f"  ! 重複した (場, レース) 行が {dups} 件ありました（先に読んだファイルを優先）", file=sys.stderr)

    tracks_out = {}
    today = None
    if os.path.isfile(today_path):
        try:
            with open(today_path, encoding="utf-8") as f:
                today = json.load(f)
        except Exception:  # noqa: BLE001
            today = None

    total_races = 0
    total_horses = 0
    for track, tr in by_track.items():
        slug = ""
        if today and track in (today.get("tracks") or {}):
            slug = today["tracks"][track].get("slug") or ""
        track_meta = meta_tracks.get(track, {})
        built = track_meta.get("built") or parse_md_built(l3_dir, date_str, track)
        freshness = track_meta.get("freshness") or "CSV作成時点の確定結果まで反映"

        # ---- PDF出馬表のメタ情報（あれば平文PDFを data/l3/pdf/{date}_{slug}.pdf に置く） ----
        slug_eff = slug or SLUG_FALLBACK.get(track, "")
        pdf_src = find_track_pdf(l3_dir, date_str, track)
        pdf_meta = None
        if pdf_src and slug_eff:
            with open(pdf_src, "rb") as f:
                head = f.read(5)
            if head == b"%PDF-":
                dst_plain = os.path.join(pdf_out_dir, f"{date_str}_{slug_eff}.pdf")
                shutil.copyfile(pdf_src, dst_plain)
                pdf_meta = {
                    "filename": os.path.basename(pdf_src),
                    "path": f"l3/pdf/{date_str}_{slug_eff}.pdf.enc",
                    "key": f"pdf:{date_str}_{slug_eff}",
                    "size": os.path.getsize(pdf_src),
                    "pages": count_pdf_pages(pdf_src),
                }
            else:
                print(f"  ! {os.path.basename(pdf_src)} はPDFヘッダーではないため除外しました", file=sys.stderr)
        races_out = {}
        for rn in sorted(tr["races"].keys()):
            rows = tr["races"][rn]["rows"]
            first = rows[0]
            horses = []
            for r in rows:
                idx = fnum(r.get("idx"))
                adj = fnum(r.get("adj"))
                prov = str(r.get("idx_prov") or "").strip() not in ("", "0")
                best3 = fnum(r.get("best3"))
                follow = fnum(r.get("idx_follow"))
                l3v = fnum(r.get("idx_l3"))
                rec = {
                    "num": inum(r.get("num")),
                    "waku": inum(r.get("waku")),
                    "name": (r.get("name") or "").strip(),
                    "sex": (r.get("sex") or "").strip(),
                    "age": inum(r.get("age")),
                    "kg": fnum(r.get("kg")),
                    "jockey": (r.get("jockey") or "").strip(),
                    "jockey_chg": (r.get("jockey_chg") or "").strip(),
                    "pop": inum(r.get("pop")),
                    "idx": round(idx, 1) if idx is not None else None,
                    "prov": prov,
                    "adj": round(adj, 1) if adj is not None else None,
                    "tag": (r.get("tag") or "").strip(),
                    "best3": round(best3, 1) if best3 is not None else None,
                    "follow": round(follow, 1) if follow is not None else None,
                    "l3": round(l3v, 1) if l3v is not None else None,
                    "rank": (r.get("rank") or "").strip(),
                    "track_idx": round(fnum(r.get("track_idx")), 1) if fnum(r.get("track_idx")) is not None else None,
                    "basis": (r.get("basis") or "").strip(),
                    "n_same": inum(r.get("n_same")),
                    "n_all": inum(r.get("n_all")),
                    "pos_label": (r.get("pos_label") or "").strip(),
                    "pos_rate": fnum(r.get("pos_rate")),
                    "form_label": (r.get("form_label") or "").strip(),
                    "form_score": fnum(r.get("form_score")),
                    "style": (r.get("style") or "").strip(),
                    "style_score": fnum(r.get("style_score")),
                    "recent": parse_recent(r.get("recent")),
                    "track_record": (r.get("track_record") or "").strip(),
                    "dist_record": (r.get("dist_record") or "").strip(),
                    "apt_badges": [b for b in (r.get("apt_badges") or "").split() if b],
                    "apt_note": (r.get("apt_note") or "").strip(),
                    "hensachi": hensachi(best3, dist),
                    "top_idx": False, "top_follow": False, "top_l3": False,
                }
                horses.append(rec)

            # ---- 3指数トップ（実測値あり＝JRA仮・指数なしを除外。同値タイは全員） ----
            elig = [h for h in horses if not h["prov"] and h["idx"] is not None]

            def mark(flag, key):
                vals = [(round(h[key], 1), h) for h in elig if h.get(key) is not None]
                if not vals:
                    return
                top = max(v for v, _ in vals)
                for v, h in vals:
                    if abs(v - top) < 1e-9:
                        h[flag] = True

            mark("top_idx", "idx")
            mark("top_follow", "follow")
            mark("top_l3", "l3")

            top3 = [{"num": h["num"], "name": h["name"], "idx": h["idx"], "rank": h["rank"], "prov": h["prov"]}
                    for h in sorted([x for x in horses if x["idx"] is not None], key=lambda x: -x["idx"])[:3]]
            no_idx = [h["name"] for h in horses if h["idx"] is None]

            # ---- 予想隊列・想定ペース ----
            zrows = [{
                "num": h["num"], "waku": h["waku"], "name": h["name"],
                "style": h["style"] or None, "style_score": h["style_score"],
                "pos": h["pos_rate"], "follow": h["follow"],
            } for h in horses]
            top_follow_nums = {h["num"] for h in horses if h["top_follow"]}
            fm = build_formation(zrows, top_follow_nums)

            races_out[str(rn)] = {
                "r": rn,
                "name": (first.get("race_name") or "").strip(),
                "time": fmt_time(first.get("time")),
                "dist": dist_label(first.get("surface"), first.get("dist")),
                "surface": (first.get("surface") or "").strip(),
                "cls": (first.get("cls") or "").strip(),
                "heads": len(horses),
                "top3": top3,
                "no_idx": no_idx,
                "pace": fm["pace"],
                "formation": {"summary": fm["summary"], "has_escape": fm["has_escape"],
                              "zones": fm["zones"], "unknown": fm["unknown"]},
                "note": race_notes.get(f"{track}:{rn}"),
                "horses": horses,
            }
            total_races += 1
            total_horses += len(horses)

        tracks_out[track] = {
            "name": track, "slug": slug,
            "freshness": freshness, "built": built,
            "source_file": tr["file"],
            "races": races_out,
        }
        if pdf_meta:
            tracks_out[track]["pdf"] = pdf_meta

    now = datetime.now(JST)
    l3 = {
        "schema": 1,
        "kind": "nar-l3-shudoba",
        "date": date_str,
        "date_label": f"{int(date_str[5:7])}/{int(date_str[8:10])}",
        "generated_at": now.isoformat(timespec="seconds"),
        "red_top_color": RED_TOP,
        "source": "keiba/nar_l3/" + " , ".join(used_files),
        "best3_dist": dist,
        "legend": {
            "idx": "総合指数：馬場差・斤量を補正した走破タイム偏差値に、休み明け・騎手乗り替わり・枠・コース適性の微補正を加えた値（50が平均、60以上でA）",
            "adj": "補正：総合指数に加えた点（素点＝補正前の値）",
            "follow": "追走指数：レース前半の速さ7割＋4角位置3割。高いほど前につけられる",
            "l3": "L3指数：馬場差・斤量・ペース補正後の後3Fの偏差値（上がりの速さ）。Best3欄の右の小数字",
            "best3": "Best3：直近6走の指数上位3走の平均",
            "hensachi": "偏差値：Best3指数を全馬の分布で偏差値化した表示用の値（平均50・SD10）",
            "form": "調子：絶好調／好調／普通／不調／絶不調（近走の指数と着順から判定）",
            "style": "脚質：逃・先・差・追（コーナー通過位置の平均から判定）",
            "formation": "予想隊列：脚質・4角位置率・追走指数から推定した並び（展開を保証するものではありません）",
            "pace": "想定ペース：逃げ・先行の頭数と追走指数から判定",
            "top": "赤トップ #A00000：総合指数1位＝指数の大数字／追走1位＝「追」バッジ／L3 1位＝L3の小数字",
        },
        "tracks": tracks_out,
    }

    out_path = os.path.join(l3_out_dir, f"{date_str}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(l3, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")

    # ---- today.json にフラグを付ける ----
    marked = 0
    if today is not None:
        if today.get("date") != date_str:
            print(f"  ! today.json の日付（{today.get('date')}）が {date_str} と違うため、フラグは付けません", file=sys.stderr)
        elif not keep_today:
            track_info = {}
            for tname, tdata in tracks_out.items():
                tr = (today.get("tracks") or {}).get(tname)
                if not tr:
                    print(f"  ! today.json に {tname} がありません（フラグを付けませんでした）", file=sys.stderr)
                    continue
                races = sorted(int(k) for k in tdata["races"].keys())
                tr["has_l3"] = True
                tr["l3_races"] = races
                rs = set(races)
                for race in tr.get("races") or []:
                    if race.get("r") in rs:
                        race["has_l3"] = True
                        marked += 1
                    else:
                        race.pop("has_l3", None)
                if tdata.get("pdf"):
                    tr["has_pdf"] = True
                    tr["pdf"] = tdata["pdf"]
                else:
                    tr.pop("has_pdf", None)
                    tr.pop("pdf", None)
                track_info[tname] = {
                    "has_l3": True, "races": len(races), "l3_races": races,
                    "freshness": tdata["freshness"], "built": tdata["built"],
                    "has_pdf": bool(tdata.get("pdf")), "pdf": tdata.get("pdf"),
                }
            today["l3"] = {
                "has_l3": True,
                "date": date_str,
                "file": f"l3/{date_str}.json",
                "generated_at": l3["generated_at"],
                "tracks": track_info,
            }
            with open(today_path, "w", encoding="utf-8") as f:
                json.dump(today, f, ensure_ascii=False, indent=1)
                f.write("\n")

    # ---- サマリー ----
    print(f"=== L3指数出馬表 JSON 変換 {date_str} ===")
    for tname, tdata in tracks_out.items():
        pm = tdata.get("pdf")
        pinfo = (f" | PDF: {pm['filename']} ({pm['size']:,}B, {pm['pages']}p)" if pm else " | PDF: なし")
        print(f"  {tname}: {len(tdata['races'])}R / {sum(len(r['horses']) for r in tdata['races'].values())}頭"
              f" | 鮮度: {tdata['freshness']} | 作成: {tdata['built']}" + pinfo)
    print(f"合計 {len(tracks_out)}場 {total_races}R {total_horses}頭")
    print(f"書き出し: {out_path} ({os.path.getsize(out_path):,} bytes)")
    if today is not None and not keep_today:
        print(f"today.json に has_l3 を付与: {marked} レース")
    # 予想隊列のチェック例（先頭場の最初のレース）
    for tname, tdata in tracks_out.items():
        r0 = tdata["races"][min(tdata["races"].keys(), key=int)]
        print(f"  [隊列例] {tname}{r0['r']}R 想定ペース:{r0['pace']['label']} / {r0['formation']['summary']}")
        break
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="L3指数出馬表 CSV → data/l3/{date}.json 変換")
    ap.add_argument("--date", help="対象日 YYYY-MM-DD（省略時は今日・JST）")
    ap.add_argument("--l3-dir", default=DEFAULT_L3_DIR, help="L3指数出馬表CSVのあるディレクトリ")
    ap.add_argument("--site-dir", default=SITE_DIR, help="nar-live-site のディレクトリ")
    ap.add_argument("--keep-today", action="store_true", help="today.json を書き換えない（JSONだけ作る）")
    args = ap.parse_args(argv)
    date_str = args.date or datetime.now(JST).strftime("%Y-%m-%d")
    return build(date_str, args.l3_dir, args.site_dir, keep_today=args.keep_today)


if __name__ == "__main__":
    sys.exit(main())
