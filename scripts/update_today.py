#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""地方競馬ライブビューアー 日次データ更新スクリプト（Python標準ライブラリのみ）

やること（毎日 07:30 / 10:30 / 14:35 JST の GitHub Actions から実行）:
  1. 地方競馬全国協会（keiba.go.jp）の月別レース情報CSV（ZIP）を取得し、
     当日（JST）に開催される全場・全レースの発走時刻・レース名・距離・頭数を抜き出す。
  2. 地方競馬 全15場の公式YouTubeチャンネル辞書（TRACKS）を使い、
     当日開催している場ごとに公式チャンネルの /streams ページ（必要なら /live で補完）から
     当日のライブ配信動画ID・タイトル・状態（live / upcoming / none）を検出する。
     サブ配信（大井のウマきゅん、園田の HUK CAMPUS LIVE 等）は sub_streams に入れる。
  3. data/today.json と data/updated_at を書き出す。

設計方針:
  - 標準ライブラリのみ（urllib / zipfile / json / csv）。外部パッケージ不要。
  - どこか1場の取得が失敗しても全体は落とさない。
      ・その場は前回の today.json（同じ日付）の結果を引き継ぐ
      ・それも無ければ status="none" として公式ライブリンクだけ残す
  - scripts/manual_streams.json（任意）に手動指定があれば最優先で採用する（緊急時の逃げ道）。

使い方:
    python3 scripts/update_today.py                 # 今日（JST）のぶんを更新
    python3 scripts/update_today.py --date 2026-12-29
    python3 scripts/update_today.py --verbose
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SITE_DIR = os.path.dirname(SCRIPT_DIR)          # keiba/nar-live-site/
DATA_DIR = os.path.join(SITE_DIR, "data")
TODAY_JSON = os.path.join(DATA_DIR, "today.json")
UPDATED_AT = os.path.join(DATA_DIR, "updated_at")
MANUAL_JSON = os.path.join(SCRIPT_DIR, "manual_streams.json")
BANEI_SCRIPT = os.environ.get("BANEI_BL3_SCRIPT") or os.path.normpath(
    os.path.join(SITE_DIR, "..", "banei_l3", "generate_banei_bl3.py"))

OFFICIAL_LIVE_URL = "https://www.keiba.go.jp/live/"
RACE_CSV_URL = (
    "https://www.keiba.go.jp/KeibaWeb/DataDownload/RaceDataDownload"
    "?type=monthly&k_year={year}&k_month={month}"
)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
YT_HEADERS = {
    "User-Agent": UA,
    "Accept-Language": "ja-JP,ja;q=0.9,en;q=0.5",
    "Cookie": "SOCS=CAI; CONSENT=YES+; PREF=hl=ja&gl=JP",
}
PLAIN_HEADERS = {"User-Agent": UA, "Accept": "*/*"}

# ---------------------------------------------------------------------------
# 地方競馬 全15場の公式YouTubeチャンネル辞書
#   (表示名, slug(CSS用), channel_id, channel_name, 競馬場CSVの表記ゆれ)
#   盛岡/水沢は岩手競馬、園田/姫路は兵庫県競馬組合(HUK)の同一チャンネル。
# ---------------------------------------------------------------------------
TRACK_DEFS = [
    ("帯広", "obihiro", "UCyjlxPcoYAbpwlr5wjUA_5g", "ばんえい十勝 【公式】", ["帯広ば", "帯広"]),
    ("門別", "monbetsu", "UC6tQosgNJOmZUGmtkSvI6zA", "【公式】ホッカイドウ競馬チャンネル", ["門別"]),
    ("盛岡", "morioka", "UCVMhQ20_Y0vseUV7doOotwg", "岩手競馬", ["盛岡"]),
    ("水沢", "mizusawa", "UCVMhQ20_Y0vseUV7doOotwg", "岩手競馬", ["水沢"]),
    ("浦和", "urawa", "UCdtB0m4BIjadiqV3C0Vi9SQ", "浦和競馬【公式】", ["浦和"]),
    ("船橋", "funabashi", "UCfnIcvhLkVVCTd86yemmGnQ", "船橋競馬場", ["船橋"]),
    ("大井", "oi", "UCPSZn8iMXln9o89SpmeJ6wg", "TCK 東京シティ競馬【公式】", ["大井"]),
    ("川崎", "kawasaki", "UCF7v-dGy_jQ_7bOi7oab2PA", "【公式】川崎競馬", ["川崎"]),
    ("金沢", "kanazawa", "UCMRX5ABMJWPR6aWlyZYeKog", "金沢競馬 【公式チャンネル】", ["金沢"]),
    ("笠松", "kasamatsu", "UCmPuLUWCwfAW99ezdCj6ayQ", "笠松けいばレース映像配信チャンネル", ["笠松"]),
    ("名古屋", "nagoya", "UCuAGB0_QDb68etl8v-JcSzA", "金シャチけいば情報", ["名古屋"]),
    ("園田", "sonoda", "UCo3pBlg2U4Bu-n7UefYI45g", "兵庫アーバン競馬(HUK)園田競馬場•姫路競馬場", ["園田"]),
    ("姫路", "himeji", "UCo3pBlg2U4Bu-n7UefYI45g", "兵庫アーバン競馬(HUK)園田競馬場•姫路競馬場", ["姫路"]),
    ("高知", "kochi", "UCwGgMN7UlYobxOzIpknGo-A", "高知けいば", ["高知"]),
    ("佐賀", "saga", "UCzsYglP_Q86IKATJ0cU-XDw", "sagakeiba official", ["佐賀"]),
]
TRACK_BY_NAME = {d[0]: d for d in TRACK_DEFS}
CSV_TRACK_MAP = {}
for _name, _slug, _cid, _cname, _aliases in TRACK_DEFS:
    for _a in _aliases:
        CSV_TRACK_MAP[_a] = _name
# 同一チャンネルを共有する場（盛岡/水沢、園田/姫路）
SIBLING_TRACKS = {}
for _name, _slug, _cid, _cname, _aliases in TRACK_DEFS:
    SIBLING_TRACKS[_name] = [n for n, s, c, cn, a in TRACK_DEFS if c == _cid and n != _name]

WEEKDAY_JP = ["月", "火", "水", "木", "金", "土", "日"]

# 本番配信かサブ配信（トーク番組等）かを見分けるキーワードスコア
MAIN_POSITIVE = [
    ("全レース", 4), ("パドック", 3), ("レースライブ", 3), ("競馬場ライブ", 3),
    ("けいばライブ配信", 4), ("ライブ配信", 3), ("けいば中継", 4), ("競馬中継", 4),
    ("live中継", 4), ("ライブ中継", 4), ("競馬公式live", 2), ("競馬live", 2),
    ("中継", 1), ("live", 1),
]
SUB_NEGATIVE = [
    ("ウマきゅん", -5), ("campus", -5), ("トワイライトーク", -5), ("予想live", -5),
    ("予想", -3), ("ヨルノヲケイバ", -5), ("なまちゃき", -5), ("ハッピーライブ", -5),
    ("かなハピ", -5), ("リベンジャーズ", -5), ("トーク", -3), ("ステージ", -2),
    ("解説会", -3), ("振り返り", -3),
]


def log(msg, verbose=True):
    if verbose:
        print(msg, flush=True)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
def http_get(url, headers=None, timeout=30, retries=2, backoff=2.0, verbose=True):
    """GETして (bytes, 最終URL) を返す。失敗時はリトライ後例外。"""
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers or PLAIN_HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as res:
                body = res.read()
                return body, res.geturl()
        except Exception as e:  # noqa: BLE001
            last = e
            if attempt < retries:
                wait = backoff * (attempt + 1)
                log(f"  ! GET失敗 {e} → {wait:.0f}秒後に再試行: {url[:90]}", verbose)
                time.sleep(wait)
    raise last


def fetch_text(url, headers=None, timeout=30, retries=2, verbose=True):
    body, final_url = http_get(url, headers=headers, timeout=timeout, retries=retries, verbose=verbose)
    return body.decode("utf-8", errors="replace"), final_url


# ---------------------------------------------------------------------------
# レース情報（keiba.go.jp 月別CSV ZIP）
# ---------------------------------------------------------------------------
def _parse_hhmm(raw):
    s = (raw or "").strip()
    if not s:
        return None
    if ":" in s:
        h, m = s.split(":", 1)
        h, m = int(h), int(m)
    else:
        s = s.zfill(4)
        h, m = int(s[:2]), int(s[2:4])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return None
    return f"{h:02d}:{m:02d}"


def _dist_label(surface, course_type, dist):
    """例: ダート/1200 → ダ1200m、帯広(直線) → 直200m"""
    d = (dist or "").strip()
    if d.isdigit():
        d = f"{int(d)}m"
    s = (surface or "").strip()
    if course_type == "直" or (not s and course_type == "直"):
        return f"直{d}"
    if s.startswith("ダ"):
        return f"ダ{d}"
    if s.startswith("芝"):
        return f"芝{d}"
    if s.startswith("障"):
        return f"障{d}"
    return f"{s}{d}" if s else d


def fetch_races(day: date, verbose=True):
    """keiba.go.jp の月別CSVから当日の全レースを取得。

    戻り値: {track_name: [race_dict, ...]}  race_dict は発走時刻順
    """
    url = RACE_CSV_URL.format(year=day.year, month=day.month)
    log(f"[races] {url}", verbose)
    data, _ = http_get(url, headers=PLAIN_HEADERS, timeout=120, retries=2, verbose=verbose)
    if data[:2] != b"PK":
        raise ValueError(f"月別CSVがZIPではありません（{len(data)} bytes）")
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = zf.namelist()
    target = f"{day.year}{day.month:02d}_racelist.csv"
    csv_name = next((n for n in names if n.endswith(target)), None) or next(
        (n for n in names if n.endswith("_racelist.csv")), None
    )
    if not csv_name:
        raise ValueError(f"racelist.csv がZIP内に見つかりません: {names}")
    raw = zf.read(csv_name).decode("utf-8-sig", errors="replace")
    dkey = day.strftime("%Y%m%d")
    by_track = {}
    for row in csv.DictReader(io.StringIO(raw)):
        if (row.get("競走年月日") or "").strip() != dkey:
            continue
        traw = (row.get("競馬場") or "").strip()
        track = CSV_TRACK_MAP.get(traw, traw)
        hhmm = _parse_hhmm(row.get("発走時刻"))
        try:
            rno = int(str(row.get("レース番号") or "0").strip())
        except ValueError:
            continue
        if hhmm is None or rno <= 0:
            continue
        h, m = hhmm.split(":")
        mins = int(h) * 60 + int(m)
        heads_raw = (row.get("頭数") or "").strip()
        try:
            heads = int(heads_raw) if heads_raw else None
        except ValueError:
            heads = None
        race = {
            "id": f"{track}_{rno}",
            "track": track,
            "r": rno,
            "time": hhmm,
            "mins": mins,
            "name": (row.get("レース名") or "").strip(),
            "dist": _dist_label(row.get("芝ダート区分"), (row.get("回り") or "").strip(), row.get("距離")),
            "surface": (row.get("芝ダート区分") or "").strip(),
            "heads": heads,
            "kind": (row.get("競走種類名称") or "").strip(),
        }
        by_track.setdefault(track, []).append(race)
    for t in by_track:
        by_track[t].sort(key=lambda r: (r["mins"], r["r"]))
    return by_track


# ---------------------------------------------------------------------------
# YouTube: ページ解析
# ---------------------------------------------------------------------------
def extract_json_assignment(html, marker):
    """`var ytInitialData = {...};` のような JS 代入から JSON をバランス走査で取り出す。"""
    i = html.find(marker)
    while i >= 0:
        j = html.find("{", i)
        if j < 0:
            return None
        depth = 0
        in_str = False
        esc = False
        for k in range(j, len(html)):
            c = html[k]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            else:
                if c == '"':
                    in_str = True
                elif c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(html[j:k + 1])
                        except Exception:  # noqa: BLE001
                            break
        i = html.find(marker, i + len(marker))
    return None


def _walk_nodes(obj):
    stack = [obj]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            yield o
            stack.extend(o.values())
        elif isinstance(o, list):
            stack.extend(o)


def _classify_meta(meta_text, badge_text=""):
    """YouTubeのメタ文字列から状態を判定。
    視聴中 → live / 待機中・公開予定 → upcoming / 配信済み・〜前 → past"""
    if "視聴中" in meta_text:
        return "live"
    if "待機中" in meta_text or "公開予定" in meta_text or "配信予定" in badge_text:
        return "upcoming"
    if "配信済み" in meta_text or "前" in meta_text:
        return "past"
    if badge_text == "ライブ":
        return "live"
    return "unknown"


def parse_stream_list(html):
    """チャンネルの /streams ページから配信一覧を取り出す。

    戻り値: [ {video_id, title, status, meta, viewers} ... ]（出現順・重複除去）
    """
    data = extract_json_assignment(html, "ytInitialData")
    if not isinstance(data, dict):
        return []
    out = []
    seen = set()
    for node in _walk_nodes(data):
        lock = None
        vr = node.get("videoRenderer")
        lock = node.get("lockupViewModel")
        if lock is not None:
            vid = lock.get("contentId")
            md = (lock.get("metadata") or {}).get("lockupMetadataViewModel") or {}
            title = ((md.get("title") or {}).get("content") or "").strip()
            rows = (((md.get("metadata") or {}).get("contentMetadataViewModel") or {})
                    .get("metadataRows") or [])
            parts = []
            for row in rows:
                for part in row.get("metadataParts") or []:
                    txt = ((part.get("text") or {}).get("content") or "").strip()
                    if txt:
                        parts.append(txt)
            meta = " | ".join(parts)
            badge_text = ""
            # サムネイル左下のバッジ（ライブ / 配信予定）
            for ov in (((lock.get("contentImage") or {}).get("thumbnailViewModel") or {})
                       .get("overlays") or []):
                for b in ((ov.get("thumbnailBottomOverlayViewModel") or {}).get("badges") or []):
                    bt = ((b.get("thumbnailBadgeViewModel") or {}).get("text") or "").strip()
                    if bt and bt not in ("再生中",):
                        badge_text = bt
                        break
        elif vr is not None:
            vid = vr.get("videoId")
            title = "".join(r.get("text", "") for r in ((vr.get("title") or {}).get("runs") or []))
            meta = ((vr.get("publishedTimeText") or {}).get("simpleText") or "")
            badge_text = ""
        else:
            continue
        if not vid or len(vid) != 11 or vid in seen:
            continue
        seen.add(vid)
        status = _classify_meta(meta, badge_text)
        viewers = None
        m = re.search(r"([\d,\.万]+)\s*人が視聴中", meta)
        if m:
            viewers = m.group(1)
        out.append({
            "video_id": vid,
            "title": title,
            "status": status,
            "meta": meta,
            "viewers": viewers,
        })
    return out


def parse_player_response(html):
    """watch / live ページの ytInitialPlayerResponse から動画情報を抜く。"""
    p = extract_json_assignment(html, "ytInitialPlayerResponse")
    if not isinstance(p, dict):
        return None
    vd = p.get("videoDetails") or {}
    ps = p.get("playabilityStatus") or {}
    info = {
        "video_id": vd.get("videoId"),
        "title": vd.get("title"),
        "status": ps.get("status"),
        "reason": ps.get("reason"),
        "is_live": vd.get("isLive"),
        "is_live_content": vd.get("isLiveContent"),
        "is_upcoming": vd.get("isUpcoming"),
        "scheduled_start": None,
        "start_iso": None,
    }
    # 配信予定（オフラインスレート）から開始時刻（unix秒）を取る
    ls = (((ps.get("liveStreamability") or {}).get("liveStreamabilityRenderer") or {})
          .get("offlineSlate") or {}).get("liveStreamOfflineSlateRenderer") or {}
    st = ls.get("scheduledStartTime")
    if st:
        try:
            info["scheduled_start"] = int(st)
        except ValueError:
            pass
    lbd = ((p.get("microformat") or {}).get("playerMicroformatRenderer") or {}).get("liveBroadcastDetails") or {}
    if lbd.get("startTimestamp"):
        info["start_iso"] = lbd.get("startTimestamp")
        if info["scheduled_start"] is None:
            try:
                dt = datetime.fromisoformat(lbd["startTimestamp"].replace("Z", "+00:00"))
                info["scheduled_start"] = int(dt.timestamp())
            except ValueError:
                pass
    if lbd.get("isLiveNow") is True:
        info["live_now"] = True
    return info


def ts_to_jst_hhmm(ts):
    return datetime.fromtimestamp(ts, JST).strftime("%H:%M")


def ts_to_jst_date(ts):
    return datetime.fromtimestamp(ts, JST).date()


# ---------------------------------------------------------------------------
# 日付マッチ
# ---------------------------------------------------------------------------
def norm(text):
    return unicodedata.normalize("NFKC", text or "")


def title_matches_date(title, day: date):
    """動画タイトルにその日付が含まれるか。
    対応表記: 2026/12/29, 2026年12月29日, 12月29日, 12/29, 2026.12.29, R8.12.29, R08/12/29 など
    4桁年つきの日付がある場合は年まで一致を要求する。
    """
    t = norm(title)
    found_other_year_date = False
    for m in re.finditer(r"(?<!\d)(\d{4})[./年\-](\d{1,2})[./月\-](\d{1,2})(?:日)?(?!\d)", t):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if (y, mo, d) == (day.year, day.month, day.day):
            return True
        found_other_year_date = True
    era = day.year - 2018  # 令和
    for m in re.finditer(r"(?<![A-Za-z0-9])R(?:0?(\d{1,2}))[./\-](\d{1,2})[./\-](\d{1,2})(?!\d)", t):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if (y, mo, d) == (era, day.month, day.day):
            return True
        found_other_year_date = True
    if found_other_year_date:
        return False
    for m in re.finditer(r"(?<!\d)(\d{1,2})[./月](\d{1,2})(?:日)?(?!\d)", t):
        mo, d = int(m.group(1)), int(m.group(2))
        if (mo, d) == (day.month, day.day):
            return True
    return False


# ---------------------------------------------------------------------------
# YouTube: チャンネルごとの当日配信検出
# ---------------------------------------------------------------------------
def fetch_channel_streams(channel_id, verbose=True):
    """チャンネルの /streams ページを取得して配信一覧を返す。"""
    url = f"https://www.youtube.com/channel/{channel_id}/streams?hl=ja&gl=JP"
    html, _ = fetch_text(url, headers=YT_HEADERS, timeout=35, retries=2, verbose=verbose)
    return parse_stream_list(html)


def fetch_live_redirect(channel_id, verbose=True):
    """/live を取得。ライブ中でなく「次の配信予定」があるチャンネルは watch?v=... に解決される。
    戻り値: (video_id or None, player_info or None)"""
    url = f"https://www.youtube.com/channel/{channel_id}/live?hl=ja&gl=JP"
    html, final_url = fetch_text(url, headers=YT_HEADERS, timeout=35, retries=1, verbose=verbose)
    vid = None
    m = re.search(r"[?&]v=([\w-]{11})", final_url or "")
    if m:
        vid = m.group(1)
    info = parse_player_response(html)
    if not vid and info and info.get("video_id"):
        vid = info["video_id"]
    if not vid:
        m2 = re.search(r'<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([\w-]{11})"', html)
        if m2:
            vid = m2.group(1)
    return vid, info


def fetch_video_start(video_id, verbose=True):
    """配信予定の動画の watch ページから開始時刻（scheduledStartTime）を取る。
    取得できない（bot判定等）ときは None。"""
    url = f"https://www.youtube.com/watch?v={video_id}&hl=ja&gl=JP"
    try:
        html, _ = fetch_text(url, headers=YT_HEADERS, timeout=30, retries=1, verbose=verbose)
    except Exception as e:  # noqa: BLE001
        log(f"  ! watch取得失敗 {video_id}: {e}", verbose)
        return None
    info = parse_player_response(html)
    if not info:
        return None
    if info.get("status") == "LOGIN_REQUIRED":
        return None
    return info


def score_stream(title):
    t = norm(title).lower()
    score = 0
    for kw, pt in MAIN_POSITIVE:
        if kw.lower() in t:
            score += pt
    for kw, pt in SUB_NEGATIVE:
        if kw.lower() in t:
            score += pt
    return score


def sub_label(title):
    """サブ配信チップ用の短いラベルを作る（元のタイトルの表記を残す）。"""
    t = (title or "").strip()
    m = re.search(r"「([^」]{1,24})」", t)
    if m:
        return "サブ: " + m.group(1).strip()
    base = re.split(r"[～〜~（(【\[]| - |｜", t)[0].strip()
    if not base:
        base = t
    return "サブ: " + base[:20]


def is_racing_video_for_track(title, track_name):
    """盛岡/水沢・園田/姫路のように同一チャンネルを共有する場の振り分け。"""
    t = norm(title)
    if track_name in t:
        return True
    for sib in SIBLING_TRACKS.get(track_name, []):
        if sib in t:
            return False
    return True  # 場名を含まないタイトル（例: 「岩手競馬LIVE」）は当日開催している場に割り当て


def detect_streams_for_channel(channel_id, tracks_racing, day: date, verbose=True):
    """1チャンネル分の当日配信候補を検出。

    戻り値: [ {video_id, title, status, start_time, start_ts} ... ]
    """
    speed = 0.8
    candidates = []
    live_now_is_today = (day == datetime.now(JST).date())
    try:
        entries = fetch_channel_streams(channel_id, verbose=verbose)
    except Exception as e:  # noqa: BLE001
        log(f"  ! /streams 取得失敗: {e}", verbose)
        entries = []
    log(f"  /streams 取得: {len(entries)}件", verbose)

    today_entries = []
    for e in entries:
        hit = title_matches_date(e["title"], day)
        # いまライブ中（視聴中）の配信は、タイトルに日付が無くても今日の配信
        # （ただし対象日が今日（JST）の場合のみ。--date で別日を調べるときは使わない）
        if hit or (live_now_is_today and e["status"] == "live"):
            today_entries.append(e)

    if not today_entries:
        # /streams 上位30件に無い場合（名古屋など将来の予約が大量にあるチャンネル）は /live で補完
        time.sleep(speed)
        try:
            vid, info = fetch_live_redirect(channel_id, verbose=verbose)
        except Exception as e:  # noqa: BLE001
            log(f"  ! /live 取得失敗: {e}", verbose)
            vid, info = None, None
        if vid:
            title = (info or {}).get("title") or ""
            ok = title_matches_date(title, day)
            sched = (info or {}).get("scheduled_start")
            if sched and ts_to_jst_date(sched) == day:
                ok = True
            if (info or {}).get("live_now") and live_now_is_today:
                ok = True
            if ok and not any(c["video_id"] == vid for c in today_entries):
                st = "upcoming"
                if (info or {}).get("live_now"):
                    st = "live"
                today_entries.append({
                    "video_id": vid,
                    "title": title,
                    "status": st,
                    "meta": "",
                    "viewers": None,
                    "_scheduled_start": sched,
                })
                log(f"  /live から採用: {vid} {title[:50]}", verbose)

    # 配信予定のものは開始時刻を watch ページで確認（取れなければ null）
    for e in today_entries:
        e["start_ts"] = e.get("_scheduled_start")
        e["start_time"] = None
        if e["status"] == "upcoming" and not e["start_ts"]:
            time.sleep(speed)
            info = fetch_video_start(e["video_id"], verbose=verbose)
            if info:
                if info.get("scheduled_start"):
                    e["start_ts"] = info["scheduled_start"]
                if info.get("title") and not e.get("title"):
                    e["title"] = info["title"]
        if e["status"] == "upcoming" and e["start_ts"]:
            d_jst = ts_to_jst_date(e["start_ts"])
            if d_jst != day:
                log(f"  - 日付不一致のため除外: {e['title'][:40]} ({d_jst})", verbose)
                continue
            e["start_time"] = ts_to_jst_hhmm(e["start_ts"])
        candidates.append(e)
    return candidates


def build_track_record(name, slug, channel_id, channel_name, races, candidates, day, verbose=True):
    """1場分のレコード（streams + races）を組み立てる。"""
    rec = {
        "name": name,
        "slug": slug,
        "racing": bool(races),
        "channel_id": channel_id,
        "channel_name": channel_name,
        "channel_url": f"https://www.youtube.com/channel/{channel_id}",
        "streams_url": f"https://www.youtube.com/channel/{channel_id}/streams",
        "live_url": f"https://www.youtube.com/channel/{channel_id}/live",
        "official_live_url": OFFICIAL_LIVE_URL,
        "video_id": None,
        "title": None,
        "status": "none",
        "ended": False,
        "start_time": None,
        "viewers": None,
        "sub_streams": [],
        "races": races,
    }
    if not races:
        return rec

    mine = [c for c in candidates if is_racing_video_for_track(c["title"], name)]
    # 兄弟場が同じ日に両方開催されている場合に備える（通常は同時開催なし）
    if not mine and SIBLING_TRACKS.get(name):
        mine = list(candidates)

    if mine:
        # メイン映像: スコア最大（同点なら live > upcoming、開始が早い順）
        def sort_key(c):
            st_rank = {"live": 0, "upcoming": 1, "past": 2}.get(c["status"], 3)
            return (-score_stream(c["title"]), st_rank, c.get("start_ts") or 0)

        mine_sorted = sorted(mine, key=sort_key)
        # メインらしい配信がまだ無くサブ（トーク番組等）だけのときは main=None のまま sub_streams に残す
        if score_stream(mine_sorted[0]["title"]) >= 0:
            main = mine_sorted[0]
            subs = mine_sorted[1:]
        else:
            main = None
            subs = mine_sorted

        if main is not None:
            rec["video_id"] = main["video_id"]
            rec["title"] = main["title"]
            rec["viewers"] = main.get("viewers")
            rec["start_time"] = main.get("start_time")
            if main["status"] == "past":
                rec["status"] = "none"
                rec["ended"] = True
            elif main["status"] in ("live", "upcoming"):
                rec["status"] = main["status"]
            else:
                rec["status"] = "none"

        for s in subs:
            st = s["status"]
            sub = {
                "label": sub_label(s["title"]),
                "video_id": s["video_id"],
                "title": s["title"],
                "status": st if st in ("live", "upcoming") else "none",
                "ended": st == "past",
                "start_time": s.get("start_time"),
            }
            rec["sub_streams"].append(sub)
    return rec


# ---------------------------------------------------------------------------
# 手動オーバーライド（任意）
# ---------------------------------------------------------------------------
def load_manual(date_str):
    if not os.path.isfile(MANUAL_JSON):
        return {}
    try:
        with open(MANUAL_JSON, encoding="utf-8") as f:
            obj = json.load(f)
    except Exception as e:  # noqa: BLE001
        print(f"! manual_streams.json を読めませんでした: {e}", flush=True)
        return {}
    if isinstance(obj, dict) and isinstance(obj.get(date_str), dict):
        return obj[date_str]
    return {}


def apply_manual(track_rec, override):
    """manual_streams.json の1場分の指定をレコードに上書きする。"""
    if not isinstance(override, dict):
        return track_rec
    if "video_id" in override:
        track_rec["video_id"] = override.get("video_id")
        track_rec["title"] = override.get("title") or track_rec.get("title")
        track_rec["status"] = override.get("status") or ("live" if override.get("video_id") else "none")
        track_rec["ended"] = bool(override.get("ended", False))
        track_rec["start_time"] = override.get("start_time")
    if "sub_streams" in override and isinstance(override["sub_streams"], list):
        subs = []
        for s in override["sub_streams"]:
            if isinstance(s, dict) and s.get("video_id"):
                subs.append({
                    "label": s.get("label") or sub_label(s.get("title") or ""),
                    "video_id": s["video_id"],
                    "title": s.get("title") or "",
                    "status": s.get("status") or "live",
                    "ended": bool(s.get("ended", False)),
                    "start_time": s.get("start_time"),
                })
        track_rec["sub_streams"] = subs
    return track_rec


# ---------------------------------------------------------------------------
# メイン
# ---------------------------------------------------------------------------
def carry_l3_meta(data, prev_same_day):
    """build_l3_json.py が付けた L3出馬表メタ（l3 / has_l3 / l3_races）を同じ日付の前回 today.json から引き継ぐ。"""
    l3 = prev_same_day.get("l3") if isinstance(prev_same_day, dict) else None
    if not isinstance(l3, dict):
        return False
    data["l3"] = l3
    prev_tracks = prev_same_day.get("tracks") or {}
    for t, tr in (data.get("tracks") or {}).items():
        pt = prev_tracks.get(t) or {}
        # PDF出馬表メタ（build_l3_json.py が付与）も同じ日付のあいだ引き継ぐ
        if pt.get("has_pdf") and isinstance(pt.get("pdf"), dict):
            tr["has_pdf"] = True
            tr["pdf"] = pt["pdf"]
        if not pt.get("has_l3"):
            continue
        tr["has_l3"] = True
        tr["l3_races"] = pt.get("l3_races") or []
        prev_races = {r.get("r"): r for r in (pt.get("races") or [])}
        for r in tr.get("races") or []:
            pr = prev_races.get(r.get("r"))
            if pr and pr.get("has_l3"):
                r["has_l3"] = True
    return True


def carry_bl3_meta(data, prev_same_day):
    """帯広B-L3（β版）のフラグ（has_bl3 / bl3_races / bl3 / banei_bl3）を同じ日付の前回 today.json から引き継ぐ。"""
    if not isinstance(prev_same_day, dict):
        return False
    carried = False
    if isinstance(prev_same_day.get("banei_bl3"), dict):
        data["banei_bl3"] = prev_same_day["banei_bl3"]
        carried = True
    prev_tracks = prev_same_day.get("tracks") or {}
    for t, tr in (data.get("tracks") or {}).items():
        pt = prev_tracks.get(t) or {}
        if not pt.get("has_bl3"):
            continue
        tr["has_bl3"] = True
        tr["bl3_beta"] = True
        tr["bl3_races"] = pt.get("bl3_races") or []
        if isinstance(pt.get("bl3"), dict):
            tr["bl3"] = pt["bl3"]
        prev_races = {r.get("r"): r for r in (pt.get("races") or [])}
        for r in tr.get("races") or []:
            pr = prev_races.get(r.get("r"))
            if pr and pr.get("has_bl3"):
                r["has_bl3"] = True
        carried = True
    return carried


def run_banei_bl3(date_str, site_dir, verbose=True):
    """帯広ば開催日に帯広B-L3（β版）を生成する。失敗しても平地の更新は止めない。"""
    import subprocess
    if not os.path.isfile(BANEI_SCRIPT):
        print(f"! 帯広B-L3生成スクリプトが見つかりません（スキップ）: {BANEI_SCRIPT}", flush=True)
        return False
    cmd = [sys.executable, BANEI_SCRIPT, "--date", date_str, "--site-dir", site_dir]
    if not verbose:
        cmd.append("--quiet")
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
    except Exception as e:  # noqa: BLE001
        print(f"! 帯広B-L3（β版）生成で例外（平地の更新は継続）: {e}", flush=True)
        return False
    if p.stdout:
        print(p.stdout.rstrip(), flush=True)
    if p.returncode != 0:
        print(f"! 帯広B-L3（β版）生成に失敗（平地の更新は継続）: rc={p.returncode} {p.stderr.strip()[:300]}", flush=True)
        return False
    return True


def build_data(day: date, verbose=True):
    now = datetime.now(JST)
    date_str = day.isoformat()

    # --- 1. レース情報 ---
    prev = None
    if os.path.isfile(TODAY_JSON):
        try:
            with open(TODAY_JSON, encoding="utf-8") as f:
                prev = json.load(f)
        except Exception:  # noqa: BLE001
            prev = None
    prev_same_day = prev if (isinstance(prev, dict) and prev.get("date") == date_str) else None

    races_by_track = {}
    try:
        races_by_track = fetch_races(day, verbose=verbose)
    except Exception as e:  # noqa: BLE001
        print(f"! レース情報の取得に失敗: {e}", flush=True)
        if prev_same_day and prev_same_day.get("tracks"):
            races_by_track = {
                t: (tv.get("races") or []) for t, tv in prev_same_day["tracks"].items() if tv.get("races")
            }
            log("  前回の today.json（同じ日付）のレース情報を引き継ぎます", verbose)

    racing_tracks = [name for name, *_ in TRACK_DEFS if races_by_track.get(name)]
    log(f"[races] {date_str}: {len(racing_tracks)}場 {sum(len(races_by_track[t]) for t in racing_tracks)}レース: "
        + " ".join(f"{t}({len(races_by_track[t])}R)" for t in racing_tracks), verbose)

    # --- 2. チャンネルごとに当日配信を検出 ---
    channel_ids_needed = []
    for name in racing_tracks:
        cid = TRACK_BY_NAME[name][2]
        if cid not in channel_ids_needed:
            channel_ids_needed.append(cid)

    channel_candidates = {}
    for cid in channel_ids_needed:
        log(f"[youtube] channel {cid} …", verbose)
        try:
            channel_candidates[cid] = detect_streams_for_channel(cid, racing_tracks, day, verbose=verbose)
        except Exception as e:  # noqa: BLE001
            print(f"! チャンネル {cid} の検出でエラー: {e}", flush=True)
            channel_candidates[cid] = []
        for c in channel_candidates[cid]:
            log(f"    -> {c['status']:8s} {c['video_id']} {c.get('start_time') or '--:--'} {c['title'][:64]}", verbose)
        time.sleep(0.8)

    # --- 3. 場ごとのレコード ---
    manual = load_manual(date_str)
    tracks = {}
    for name, slug, cid, cname, _aliases in TRACK_DEFS:
        races = races_by_track.get(name, [])
        rec = build_track_record(name, slug, cid, cname, races, channel_candidates.get(cid, []), day, verbose=verbose)

        # 取得できなかった場は前回（同じ日付）の結果を引き継ぐ
        if races and rec["status"] == "none" and not rec["video_id"] and prev_same_day:
            pv = (prev_same_day.get("tracks") or {}).get(name)
            if pv and pv.get("video_id") and pv.get("status") in ("live", "upcoming"):
                for k in ("video_id", "title", "status", "ended", "start_time", "viewers", "sub_streams"):
                    rec[k] = pv.get(k)
                rec["carried_over"] = True
                log(f"  {name}: 前回取得値を引き継ぎ（{rec['video_id']}）", verbose)

        # 手動指定を最優先で適用
        if name in manual:
            rec = apply_manual(rec, manual[name])
            rec["manual"] = True

        tracks[name] = rec

    # 開催場は第1レースの早い順
    track_order = sorted(racing_tracks, key=lambda t: races_by_track[t][0]["mins"])
    all_races = []
    for t in track_order:
        all_races.extend(tracks[t]["races"])
    all_races.sort(key=lambda r: (r["mins"], r["r"]))

    data = {
        "schema": 1,
        "date": date_str,
        "date_label": f"{day.month}/{day.day}（{WEEKDAY_JP[day.weekday()]}）",
        "weekday": WEEKDAY_JP[day.weekday()],
        "generated_at": now.isoformat(timespec="seconds"),
        "updated_at": now.strftime("%H:%M"),
        "next_update_hint": "毎日 07:30 / 10:30 / 14:35（JST）に自動更新",
        "sources": {
            "races": "地方競馬全国協会 レース情報CSV（keiba.go.jp）",
            "streams": "各場公式YouTubeチャンネル（/streams・/live）",
        },
        "track_order": track_order,
        "racing_track_count": len(track_order),
        "total_races": len(all_races),
        "tracks": tracks,
    }
    # L3出馬表メタ（あれば）を同じ日付の前回 today.json から引き継ぐ
    if prev_same_day:
        if carry_l3_meta(data, prev_same_day):
            log("  前回の today.json から L3出馬表メタ（has_l3）を引き継ぎました", verbose)
        if carry_bl3_meta(data, prev_same_day):
            log("  前回の today.json から 帯広B-L3（β版）メタを引き継ぎました", verbose)
    return data, all_races


def main(argv=None):
    ap = argparse.ArgumentParser(description="地方競馬ライブビューアー 日次データ更新")
    ap.add_argument("--date", help="対象日 YYYY-MM-DD（省略時は今日・JST）")
    ap.add_argument("--out-dir", help="出力先ディレクトリ（省略時は ../data）")
    ap.add_argument("--no-banei", action="store_true", help="帯広B-L3（β版）の自動生成をしない")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    verbose = not args.quiet

    if args.date:
        day = datetime.strptime(args.date, "%Y-%m-%d").date()
    else:
        day = datetime.now(JST).date()

    out_dir = args.out_dir or DATA_DIR
    os.makedirs(out_dir, exist_ok=True)
    today_path = os.path.join(out_dir, "today.json")
    updated_path = os.path.join(out_dir, "updated_at")

    data, all_races = build_data(day, verbose=verbose)

    with open(today_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    with open(updated_path, "w", encoding="utf-8") as f:
        f.write(data["generated_at"] + "\n")

    # 帯広ば開催日は帯広B-L3（β版）も自動生成（失敗しても平地の更新は止めない）
    if not args.no_banei and "帯広" in (data.get("track_order") or []):
        banei_site_dir = SITE_DIR if os.path.abspath(out_dir) == os.path.abspath(DATA_DIR) else os.path.abspath(os.path.join(out_dir, ".."))
        ok = run_banei_bl3(day.isoformat(), banei_site_dir, verbose=verbose)
        log(f"[banei_bl3] 生成{'完了' if ok else '失敗（続行）'}", verbose)

    # サマリー
    print(f"\n=== {data['date_label']} 地方競馬ライブ データ更新 {data['updated_at']} JST ===", flush=True)
    print(f"開催 {len(data['track_order'])}場 / {data['total_races']}レース", flush=True)
    for t in data["track_order"]:
        tr = data["tracks"][t]
        sub = f" サブ{len(tr['sub_streams'])}" if tr["sub_streams"] else ""
        start = f" {tr['start_time']}〜" if tr.get("start_time") else ""
        flag = " (引継)" if tr.get("carried_over") else (" (手動)" if tr.get("manual") else "")
        print(f"  {t:4s} {tr['status']:8s}{start:8s} {tr.get('video_id') or '-':14s}{sub}{flag} {tr.get('title') or ''}", flush=True)
    no_live = [t for t in ["帯広", "門別", "盛岡", "水沢", "浦和", "船橋", "大井", "川崎", "金沢", "笠松", "名古屋", "園田", "姫路", "高知", "佐賀"] if t not in data["track_order"]]
    if no_live:
        print("本日開催なし: " + "・".join(no_live), flush=True)
    print(f"書き出し: {today_path} / {updated_path}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
