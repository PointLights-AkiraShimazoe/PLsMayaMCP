# -*- coding: utf-8 -*-
"""Mayaプロセス内で動く TCP リスナー。

通信仕様(PLsMayaMCP wire protocol v1):
    フレーム = 4byte big-endian 長 + UTF-8 JSON
    要求  {"id": int, "method": str, "params": {...}, "deadline": epoch秒|null, "token": str|null}
    応答  {"id": int, "ok": bool, "result": ... | "error": {...}, "elapsed_ms": int}

使用権（0.3.0。複数の担当が同時に Maya を使うため）:
    要求の "lease" に使用権の札（session_claim が返す）を付ける。
    この Maya に有効な使用権があり、札が違う／無い要求は SessionBusy で断る（maya_ping と使用権の操作は除く）。
    札を付けた要求は、使用権が切れていたり別の札に替わっていたら LeaseLost で断る（気づかず他人の Maya を触らない）。
    有効な要求のたびに期限を延ばす。期限切れ・解放で誰でも取れる。人の手作業は妨げない（リスナー経由だけの約束）。

スレッド設計:
    - accept / recv は別スレッド(Mayaを止めない)
    - maya.cmds は必ず executeInMainThreadWithResult でメインスレッドへ回す
    - "maya_ping" だけはメインスレッドを経由せず即答する
      → Maya が重い処理で固まっていても「生きているが busy」を返せる(ハング検知)
"""
import json
import os
import secrets
import socket
import struct
import threading
import time

import maya.utils

from . import registry

PROTOCOL_VERSION = 1           # 使用権の "lease" は任意フィールド（旧サーバとも互換）
MAX_FRAME = 64 * 1024 * 1024

_state = {"busy_method": None, "busy_since": None}

LEASE_TTL = 30 * 60.0          # 何もしないまま使用権を保つ秒数（既定 30 分）
_LEASE_FREE = ("maya_ping", "session_claim", "session_release", "session_status")


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("closed")
        buf += chunk
    return buf


def _send(sock, obj):
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    sock.sendall(struct.pack(">I", len(data)) + data)


def _main_thread_call(listener, method, params, deadline):
    if listener._stopped:
        return {"ok": False, "error": {"type": "Stopped", "message": "リスナーは停止しました"}}
    _state["busy_method"] = method
    _state["busy_since"] = time.time()
    try:
        try:
            from . import indicator
            indicator.show_activity()
        except Exception:
            pass  # UI の有無や再構築はコマンド実行に影響させない
        return registry.dispatch(method, params, deadline)
    finally:
        _state["busy_method"] = None
        _state["busy_since"] = None



def token_id(token):
    u"""札そのものは出さずに照合できる短い指紋（0.3.1。session とこの Maya の札が一致するかの確認用）。"""
    import hashlib
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()[:12] if token else None


class Listener(object):
    def __init__(self, host="127.0.0.1", port=7890, token=None):
        if host not in ("127.0.0.1", "localhost", "::1") and not os.environ.get("PLSMCP_ALLOW_REMOTE"):
            raise ValueError("localhost 以外へのバインドは PLSMCP_ALLOW_REMOTE=1 が必要です")
        self.host = host
        self.port = int(port)
        self.token = token
        self._sock = None
        self._thread = None
        self._running = False
        self.active_calls = 0
        self._stopped = False
        self._connections = set()
        self.dedicated = os.environ.get("PLSMCP_DEDICATED", "0") == "1"   # maya_launch で起動した専用 Maya
        self.label = os.environ.get("PLSMCP_LABEL") or ""
        self._lease = None              # {"token", "label", "since", "expires", "ttl"}
        tok = os.environ.get("PLSMCP_LEASE_TOKEN")
        movable = os.environ.get("PLSMCP_PORT_MOVE", "0") == "1"    # 0.3.2: 取り合いに負けたら別ポートへ移る起動
        if tok and self.dedicated and (movable or tok.startswith("L{}-".format(self.port))):
            # maya_launch が起動時に渡した使用権（起動を待たずに session を返すため）
            ttl = float(os.environ.get("PLSMCP_LEASE_TTL") or LEASE_TTL)
            now = time.time()
            self._lease = {"token": tok, "label": self.label or "dedicated", "since": now,
                           "expires": now + ttl, "ttl": ttl}
        self.last_call = None           # (時刻, メソッド, 使用権の名札 or None)。状態アイコン用
        self._lease_lock = threading.Lock()

    # ------------------------------------------------------------------ 使用権
    def lease_info(self, now=None):
        now = time.time() if now is None else now
        with self._lease_lock:
            L = self._lease
            if L and L["expires"] <= now:
                self._lease = L = None
            if not L:
                return None
            return {"label": L["label"], "since": L["since"], "remaining_seconds": int(L["expires"] - now),
                    "token_id": token_id(L["token"])}

    def _lease_check(self, method, token):
        u"""戻り: None（通す）か error dict。有効な札なら期限を延ばす。"""
        if method in _LEASE_FREE:
            return None
        now = time.time()
        with self._lease_lock:
            L = self._lease
            if L and L["expires"] <= now:
                self._lease = L = None
            if L:
                if token == L["token"]:
                    L["expires"] = now + L["ttl"]
                    return None
                return {"type": "SessionBusy",
                        "message": "この Maya（ポート {}）は「{}」が使用中です（残り {} 秒）".format(
                            self.port, L["label"], int(L["expires"] - now)),
                        "hint": "maya_launch で自分専用の Maya を起動するか、maya_sessions で空いている Maya を探して "
                                "maya_claim してください。人に確認せずに force で奪わないこと"}
            if token:
                return {"type": "LeaseLost",
                        "message": "使用権が切れているか解放されています（ポート {}）".format(self.port),
                        "hint": "maya_claim で取り直してください。取り直す前に scene_info で状態を確かめること"}
        return None

    def claim(self, label, ttl=None, force=False, token=None):
        now = time.time()
        ttl = float(ttl or LEASE_TTL)
        with self._lease_lock:
            if self._stopped:
                return {"ok": False, "error": {"type": "Stopped", "message": "リスナーは停止しました"}}
            L = self._lease
            if L and L["expires"] <= now:
                L = None
            if L and token and token == L["token"]:          # 自分の札の延長
                L["expires"] = now + ttl; L["ttl"] = ttl
                return {"ok": True, "result": {"lease": L["token"], "port": self.port, "renewed": True}}
            if L and not force:
                return {"ok": False, "error": {
                    "type": "SessionBusy",
                    "message": "「{}」が使用中です（残り {} 秒）".format(L["label"], int(L["expires"] - now)),
                    "hint": "別の Maya を使うか、使用中の担当に解放してもらってください"}}
            prev = L["label"] if L else None
            tok = "L{}-{}".format(self.port, secrets.token_hex(8))
            self._lease = {"token": tok, "label": str(label or "unnamed")[:80], "since": now,
                           "expires": now + ttl, "ttl": ttl}
        print("[PLsMayaMCP] 使用権: 「{}」が取得しました{}".format(label, "（{} から奪取）".format(prev) if prev else ""))
        return {"ok": True, "result": {"lease": tok, "port": self.port, "renewed": False, "taken_from": prev}}

    def _quit_dedicated(self, token, discard_unsaved):
        u"""maya_launch で起動した専用 Maya だけを閉じる（使用権の持ち主から）。"""
        if not self.dedicated:
            return {"ok": False, "error": {"type": "NotDedicated",
                                           "message": "この Maya は専用 Maya ではないので閉じられません（人が使う Maya）"}}
        if not token or not self._lease or token != self._lease["token"]:
            return {"ok": False, "error": {"type": "LeaseLost", "message": "使用権を持っていないので閉じられません"}}

        def _modified():
            from maya import cmds
            return bool(cmds.file(q=True, modified=True))
        if maya.utils.executeInMainThreadWithResult(_modified) and not discard_unsaved:
            return {"ok": False, "error": {"type": "UnsavedChanges", "message": "未保存の変更があります",
                                           "hint": "保存するか discard_unsaved=true で閉じる"}}

        def _quit():
            from maya import cmds
            cmds.quit(force=True)
        maya.utils.executeDeferred(_quit)
        return {"ok": True, "result": {"quitting": True, "port": self.port}}

    def release(self, token=None, force=False):
        with self._lease_lock:
            L = self._lease
            if not L:
                return {"ok": True, "result": {"released": False, "reason": "使用権はありません"}}
            if not force and token != L["token"]:
                return {"ok": False, "error": {"type": "SessionBusy",
                                               "message": "札が違うため解放できません（使用中: {}）".format(L["label"])}}
            self._lease = None
        print("[PLsMayaMCP] 使用権: 「{}」を解放しました".format(L["label"]))
        return {"ok": True, "result": {"released": True, "label": L["label"]}}

    # ------------------------------------------------------------------ lifecycle
    @property
    def clients(self):
        with self._lease_lock:
            return len(self._connections)

    def start(self):
        if self._running:
            return
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name == "nt":
            # Windows の SO_REUSEADDR は同じポートの二重 bind を許してしまう（2 台目の Maya が乗っ取る）。
            # 排他にして、使用中なら bind を失敗させる（0.3.0）
            s.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR), 1)
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((self.host, self.port))
        except OSError:
            s.close()
            raise
        s.listen(4)
        s.settimeout(1.0)
        self._sock = s
        self._stopped = False
        self._running = True
        self._thread = threading.Thread(target=self._accept_loop, name="PLsMayaMCP-accept")
        self._thread.daemon = True
        self._thread.start()

    def stop(self, if_idle=False):
        with self._lease_lock:
            leased = self._lease and self._lease["expires"] > time.time()
            if if_idle and (leased or self.active_calls):
                return False
            self._stopped = True
            self._running = False
            connections = tuple(self._connections)
        for conn in connections:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        try:
            if self._sock:
                self._sock.close()
        finally:
            self._sock = None
        return True

    @property
    def running(self):
        return self._running

    # ------------------------------------------------------------------ loops
    def _accept_loop(self):
        sock = self._sock
        while self._running and sock is not None:
            try:
                conn, _addr = sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            t = threading.Thread(target=self._client_loop, args=(conn,), name="PLsMayaMCP-client")
            t.daemon = True
            t.start()

    def _client_loop(self, conn):
        with self._lease_lock:
            if self._stopped:
                conn.close()
                return
            self._connections.add(conn)
        conn.settimeout(None)
        try:
            while self._running:
                try:
                    (length,) = struct.unpack(">I", _recv_exact(conn, 4))
                    if length > MAX_FRAME:
                        raise ValueError("frame too large")
                    req = json.loads(_recv_exact(conn, length).decode("utf-8"))
                except (ConnectionError, OSError, ValueError):
                    break
                if not self._running:
                    break
                try:
                    _send(conn, self._handle(req))
                except OSError:
                    break
        finally:
            with self._lease_lock:
                self._connections.discard(conn)
            try:
                conn.close()
            except Exception:
                pass

    def _handle(self, req):
        rid = req.get("id")
        if self.token and req.get("token") != self.token:
            return {"id": rid, "ok": False,
                    "error": {"type": "Unauthorized", "message": "token 不一致",
                              "hint": "PLSMCP_TOKEN を Maya とサーバで揃えてください"}}
        method = req.get("method", "")
        params = req.get("params") or {}
        if method == "maya_ping":
            since = _state["busy_since"]
            return {"id": rid, "ok": True, "result": {
                "alive": True,
                "protocol": PROTOCOL_VERSION,
                "busy": _state["busy_method"] is not None,
                "busy_method": _state["busy_method"],
                "busy_seconds": round(time.time() - since, 2) if since else 0,
                "allow_exec": registry.SETTINGS["allow_exec"],
                "commands": len(registry.COMMANDS),
                "pid": os.getpid(),
                "port": self.port,
                "dedicated": self.dedicated,
                "label": self.label,
                "lease": self.lease_info(),
            }}
        if method == "session_claim":
            res = self.claim(params.get("label"), params.get("ttl"), bool(params.get("force")), req.get("lease"))
            res["id"] = rid
            return res
        if method == "session_release":
            res = self.release(req.get("lease"), bool(params.get("force")))
            res["id"] = rid
            return res
        if method == "session_status":
            return {"id": rid, "ok": True, "result": {"port": self.port, "lease": self.lease_info(),
                                                       "dedicated": self.dedicated, "label": self.label}}
        err = self._lease_check(method, req.get("lease"))
        if err:
            return {"id": rid, "ok": False, "error": err}
        info = self.lease_info()
        self.last_call = (time.time(), method, info["label"] if info else None)
        with self._lease_lock:
            if self._stopped:
                return {"id": rid, "ok": False, "error": {"type": "Stopped", "message": "リスナーは停止しました"}}
            self.active_calls += 1
        try:
            return self._dispatch_request(req, method, params, rid)
        finally:
            with self._lease_lock:
                self.active_calls -= 1

    def _dispatch_request(self, req, method, params, rid):
        if method == "session_quit_dedicated":
            res = self._quit_dedicated(req.get("lease"), bool(params.get("discard_unsaved")))
            res["id"] = rid
            return res
        cmd = registry.COMMANDS.get(method)
        try:
            if cmd is not None and cmd.thread == "any":
                # maya.cmds に触れないコマンドは受信スレッドで即答(Mayaがビジーでも応答する)
                res = registry.dispatch(method, params, req.get("deadline"))
            else:
                res = maya.utils.executeInMainThreadWithResult(
                    _main_thread_call, self, method, params, req.get("deadline"))
        except Exception as e:  # executeInMainThread 自体の失敗
            res = {"ok": False, "error": {"type": type(e).__name__, "message": str(e)}}
        res["id"] = rid
        return res
