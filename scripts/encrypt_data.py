#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合言葉ロック用の暗号化ビルドスクリプト（AES-256-GCM / PBKDF2-SHA256 100,000回）

環境変数 NAR_LIVE_PASSCODE の合言葉から鍵を導出し、data/today.json・
data/l3/*.json・data/l3/pdf/*.pdf を暗号化して data/today.enc.json・
data/l3/*.enc.json・data/l3/pdf/*.pdf.enc を作る。
あわせて data/auth.json（暗号化有効フラグ・KDFパラメータ・ファイル一覧）を書き出す。
index.html は data/auth.json が有効なときだけ合言葉ゲートを出し、ブラウザ内で
Web Crypto API（PBKDF2→AES-GCM）で復号する。

使い方:
    NAR_LIVE_PASSCODE=... python3 scripts/encrypt_data.py            # 暗号化（平文は削除）
    NAR_LIVE_PASSCODE=... python3 scripts/encrypt_data.py --keep-plain   # 平文を残す（テスト用）
    NAR_LIVE_PASSCODE=... python3 scripts/encrypt_data.py --decrypt  # 平文に戻す（enc・auth削除）
    python3 scripts/encrypt_data.py --status                         # 現在の状態を表示

ファイル形式:
    data/auth.json        {"schema":1,"enabled":true,"v":1,"alg":"AES-256-GCM","kdf":"PBKDF2-SHA256",
                           "iterations":100000,"salt":"<b64 16byte>","files":[{"key":"today","path":"today.enc.json"},
                           {"key":"l3:2026-12-29","path":"l3/2026-12-29.enc.json"}],"updated_at":"..."}
    data/today.enc.json   {"v":1,"alg":"AES-256-GCM","iv":"<b64 12byte>","ct":"<b64 暗号文+16byteタグ>"}
    data/l3/2026-12-29.enc.json  同上
    data/l3/pdf/2026-12-29_oi.pdf.enc   PDFバイナリを同じエンベロープ形式（iv+ct の base64）で暗号化
    ※ AAD（追加認証データ）に data/ からの相対パス（"today.enc.json" 等）を使う。
       別ファイルへのすり替えを防ぐため、ブラウザ側も同じパスを AAD に使う。
"""
from __future__ import annotations

import argparse
import base64
import glob
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SITE_DIR = os.path.dirname(SCRIPT_DIR)
ITERATIONS = 100000
SALT_LEN = 16
IV_LEN = 12
ENV_NAME = "NAR_LIVE_PASSCODE"


def b64e(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def b64d(s: str) -> bytes:
    return base64.b64decode(s.encode("ascii"))


def derive_key(passcode: str, salt: bytes, iterations: int = ITERATIONS) -> bytes:
    """PBKDF2-HMAC-SHA256 で 32byte（AES-256）鍵を導出。"""
    return hashlib.pbkdf2_hmac("sha256", passcode.encode("utf-8"), salt, iterations, dklen=32)


def _aesgcm():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        return AESGCM
    except Exception as e:  # noqa: BLE001
        raise SystemExit(
            "! cryptography パッケージが必要です（pip install cryptography）: " + str(e)
        )


def list_plaintext_files(data_dir: str):
    """暗号化対象の平文ファイル（data/today.json, data/l3/*.json, data/l3/pdf/*.pdf）。"""
    out = []
    today = os.path.join(data_dir, "today.json")
    if os.path.isfile(today):
        out.append(("today", "today.json", os.path.join(data_dir, "today.json")))
    for p in sorted(glob.glob(os.path.join(data_dir, "l3", "*.json"))):
        if p.endswith(".enc.json"):
            continue
        name = os.path.basename(p)
        if not name.endswith(".json"):
            continue
        date = name[:-5]
        out.append((f"l3:{date}", f"l3/{name}", p))
    for p in sorted(glob.glob(os.path.join(data_dir, "l3", "pdf", "*.pdf"))):
        name = os.path.basename(p)
        if not name.endswith(".pdf"):
            continue
        stem = name[:-4]   # 例: 2026-12-29_oi
        out.append((f"pdf:{stem}", f"l3/pdf/{name}", p))
    return out


def rel_enc_for(rel_plain: str) -> str:
    """平文の相対パス → 暗号文の相対パス（JSON は .enc.json、PDF は .pdf.enc）。"""
    if rel_plain.endswith(".pdf"):
        return rel_plain + ".enc"
    return rel_plain[:-5] + ".enc.json"


def rel_plain_for(rel_enc: str) -> str:
    """暗号文の相対パス → 平文の相対パス。"""
    if rel_enc.endswith(".pdf.enc"):
        return rel_enc[:-4]
    if rel_enc.endswith(".enc.json"):
        return rel_enc[:-len(".enc.json")] + ".json"
    raise ValueError("未対応の暗号文パス: " + rel_enc)


def enc_path_for(data_dir: str, rel_plain: str) -> str:
    return os.path.join(data_dir, rel_enc_for(rel_plain))


def read_auth(data_dir: str):
    p = os.path.join(data_dir, "auth.json")
    if not os.path.isfile(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return d if d.get("enabled") else None
    except Exception:  # noqa: BLE001
        return None


def encrypt(site_dir: str, passcode: str, keep_plain: bool = False, verbose: bool = True) -> int:
    AESGCM = _aesgcm()
    data_dir = os.path.join(site_dir, "data")
    if not passcode:
        print(f"! 環境変数 {ENV_NAME} に合言葉を設定してください", file=sys.stderr)
        return 2
    if len(passcode) < 4:
        print("! 合言葉が短すぎます（4文字以上を推奨）", file=sys.stderr)
        return 2
    plain = list_plaintext_files(data_dir)
    if not plain:
        print("! 暗号化する平文ファイル（data/today.json, data/l3/*.json）がありません。"
              " すでに暗号化済みの場合は --decrypt で戻してから実行してください。", file=sys.stderr)
        return 1

    salt = os.urandom(SALT_LEN)
    key = derive_key(passcode, salt, ITERATIONS)
    aes = AESGCM(key)
    now = datetime.now(JST).isoformat(timespec="seconds")

    files_meta = []
    written = []
    for keyname, rel_plain, abs_plain in plain:
        with open(abs_plain, "rb") as f:
            pt = f.read()
        rel_enc = rel_enc_for(rel_plain)
        iv = os.urandom(IV_LEN)
        ct = aes.encrypt(iv, pt, rel_enc.encode("utf-8"))   # AAD = 相対パス
        env = {"v": 1, "alg": "AES-256-GCM", "iv": b64e(iv), "ct": b64e(ct)}
        abs_enc = os.path.join(data_dir, rel_enc)
        os.makedirs(os.path.dirname(abs_enc), exist_ok=True)
        with open(abs_enc, "w", encoding="utf-8") as f:
            json.dump(env, f, ensure_ascii=False)
            f.write("\n")
        # 復号できることを自己確認してから次へ
        chk = AESGCM(key).decrypt(iv, ct, rel_enc.encode("utf-8"))
        if chk != pt:
            print(f"! 検証失敗: {rel_enc}", file=sys.stderr)
            return 1
        files_meta.append({"key": keyname, "path": rel_enc})
        written.append((rel_plain, rel_enc, len(pt), os.path.getsize(abs_enc)))
        if verbose:
            print(f"  暗号化: data/{rel_plain} → data/{rel_enc} ({len(pt):,} → {os.path.getsize(abs_enc):,} bytes)")

    auth = {
        "schema": 1,
        "enabled": True,
        "v": 1,
        "alg": "AES-256-GCM",
        "kdf": "PBKDF2-SHA256",
        "iterations": ITERATIONS,
        "salt": b64e(salt),
        "files": files_meta,
        "updated_at": now,
    }
    with open(os.path.join(data_dir, "auth.json"), "w", encoding="utf-8") as f:
        json.dump(auth, f, ensure_ascii=False, indent=1)
        f.write("\n")

    if not keep_plain:
        for _, rel_plain, abs_plain in plain:
            try:
                os.remove(abs_plain)
            except OSError:
                pass
    print(f"=== 暗号化完了: {len(files_meta)}ファイル / AES-256-GCM / PBKDF2-SHA256 {ITERATIONS:,}回 ===")
    print(f"  data/auth.json 作成（enabled=true）")
    print("  平文ファイル: " + ("残しています（--keep-plain）" if keep_plain else "削除しました"))
    if not keep_plain:
        print("  ※ data/l3/ に他の平文JSON・PDFがある場合は別途削除してください（対象は today.json・l3/*.json・l3/pdf/*.pdf）")
    return 0


def decrypt(site_dir: str, passcode: str, verbose: bool = True) -> int:
    AESGCM = _aesgcm()
    data_dir = os.path.join(site_dir, "data")
    auth = read_auth(data_dir)
    if not auth:
        print("! data/auth.json がない（または enabled=false）ため、復号するものがありません", file=sys.stderr)
        return 1
    if not passcode:
        print(f"! 環境変数 {ENV_NAME} に合言葉を設定してください", file=sys.stderr)
        return 2
    salt = b64d(auth["salt"])
    iterations = int(auth.get("iterations") or ITERATIONS)
    key = derive_key(passcode, salt, iterations)
    aes = AESGCM(key)
    ok = 0
    for ent in auth.get("files") or []:
        rel_enc = ent["path"]
        abs_enc = os.path.join(data_dir, rel_enc)
        if not os.path.isfile(abs_enc):
            print(f"! 暗号文がありません: data/{rel_enc}", file=sys.stderr)
            return 1
        with open(abs_enc, encoding="utf-8") as f:
            env = json.load(f)
        try:
            pt = aes.decrypt(b64d(env["iv"]), b64d(env["ct"]), rel_enc.encode("utf-8"))
        except Exception:  # noqa: BLE001
            print("! 復号に失敗しました（合言葉が違います）", file=sys.stderr)
            return 1
        rel_plain = rel_plain_for(rel_enc)
        abs_plain = os.path.join(data_dir, rel_plain)
        with open(abs_plain, "wb") as f:
            f.write(pt)
        ok += 1
        if verbose:
            print(f"  復号: data/{rel_enc} → data/{rel_plain} ({len(pt):,} bytes)")
    # 暗号文を片付け、auth.json は enabled=false（平文公開）に書き換える
    for ent in auth.get("files") or []:
        try:
            os.remove(os.path.join(data_dir, ent["path"]))
        except OSError:
            pass
    now = datetime.now(JST).isoformat(timespec="seconds")
    with open(os.path.join(data_dir, "auth.json"), "w", encoding="utf-8") as f:
        json.dump({"schema": 1, "enabled": False, "updated_at": now}, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(f"=== 復号完了: {ok}ファイル・平文に戻しました（encファイルは削除、auth.json は enabled=false） ===")
    return 0


def status(site_dir: str) -> int:
    data_dir = os.path.join(site_dir, "data")
    auth = read_auth(data_dir)
    today_plain = os.path.isfile(os.path.join(data_dir, "today.json"))
    l3_plain = [os.path.basename(p) for p in sorted(glob.glob(os.path.join(data_dir, "l3", "*.json"))) if not p.endswith(".enc.json")]
    encs = sorted(os.path.basename(p) for p in glob.glob(os.path.join(data_dir, "**", "*.enc.json"), recursive=True))
    pdf_plain = sorted(os.path.basename(p) for p in glob.glob(os.path.join(data_dir, "l3", "pdf", "*.pdf")))
    pdf_encs = sorted(os.path.basename(p) for p in glob.glob(os.path.join(data_dir, "l3", "pdf", "*.pdf.enc")))
    if auth:
        print(f"状態: 合言葉ロック有効（{len(auth.get('files') or [])}ファイル, PBKDF2 {auth.get('iterations'):,}回, AES-256-GCM）")
        for ent in auth.get("files") or []:
            print(f"  - {ent['key']}: data/{ent['path']}")
    else:
        print("状態: 平文公開（auth.json なし または enabled=false）")
    print(f"平文 today.json: {'あり' if today_plain else 'なし'} / 平文 l3: {len(l3_plain)}件 / encファイル: {len(encs)}件")
    print(f"平文 PDF: {len(pdf_plain)}件 / 暗号化PDF: {len(pdf_encs)}件")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="合言葉ロック（AES-256-GCM）暗号化ビルド")
    ap.add_argument("--site-dir", default=DEFAULT_SITE_DIR, help="nar-live-site のディレクトリ")
    ap.add_argument("--keep-plain", action="store_true", help="暗号化後も平文ファイルを残す（テスト用）")
    ap.add_argument("--decrypt", action="store_true", help="平文に戻す（enc・auth.jsonを削除）")
    ap.add_argument("--status", action="store_true", help="現在の状態を表示")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    if args.status:
        return status(args.site_dir)
    passcode = os.environ.get(ENV_NAME, "")
    if args.decrypt:
        return decrypt(args.site_dir, passcode, verbose=not args.quiet)
    return encrypt(args.site_dir, passcode, keep_plain=args.keep_plain, verbose=not args.quiet)


if __name__ == "__main__":
    sys.exit(main())
