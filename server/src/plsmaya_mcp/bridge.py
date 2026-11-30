# -*- coding: utf-8 -*-
"""Maya リスナーとの TCP ブリッジ(同期クライアント)。

- 持続接続 + 自動再接続(1回)
- リスナー未起動なら Maya の commandPort から起動を注入(PatrickPalmer/MayaMCP の無インストール方式)
- 複数 Maya の同時接続(ポート走査でセッション探索。chadrik/maya-mcp-server 相当)
- タイムアウト時は別接続で maya_ping を打ち、「Mayaが落ちた」のか「重い処理中」なのかを判別して返す
- deadline を送り、Maya 側で期限切れリクエストを実行させない(遅延実行事故の防止)
"""
import itertools
import json
import socket
import struct
import threading
import time

from . import config


class MayaError(Exception):
    def __init__(self, err):
        self.err = err or {}
        super().__init__(self.format())

    def format(self):
        e = self.err
        lines = ["[{}] {}".format(e.get("type", "Error"), e.get("message", ""))]
        if e.get("hint"):
            lines.append("hint: {}".format(e["hint"]))
        if e.get("data"):
            lines.append("data: {}".format(json.dumps(e["data"], ensure_ascii=False)[:1500]))
        if e.get("trace"):
            lines.append("trace:\n{}".format(e["trace"]))
        if e.get("rolled_back"):
            lines.append("※ この操作による部分的な変更は Undo で巻き戻し済み")
        return "\n".join(lines)


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Maya との接続が切れました")
        buf += chunk
    return buf


BOOTSTRAP_TEMPLATE = (
    'python("import sys; p=r\'{scripts}\';'
    ' sys.path.append(p) if p not in sys.path else None;'
    ' import plsmcp_maya; plsmcp_maya.start(port={port})");'
)


class MayaBridge(object):
    def __init__(self, host=None, port=None, token=None):
        self.host = host or config.HOST
        self.port = port or config.PORT
        self.token = token if token is not None else config.TOKEN
        self._sock = None
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self._bootstrap_tried = False

    # -------------------------------------------------------------- session
    def use_port(self, port):
        """接続先の Maya を切り替える(複数 Maya 運用)。"""
        with self._lock:
            self._close()
            self.port = int(port)
            self._bootstrap_tried = False
        return self.port

    def scan(self, count=None):
        """PLSMCP_PORT から連番でリスナーを探し、生きている Maya を列挙する。"""
        found = []
        base = config.PORT
        for p in range(base, base + int(count or config.SESSION_SCAN) + 1):
            probe = MayaBridge(port=p, token=self.token)
            try:
                res = probe.ping(timeout=0.6).get("result", {})
                found.append({"port": p, "active": p == self.port, **res})
            except Exception:
                continue
        return found


    # -------------------------------------------------------------- bootstrap
    def bootstrap(self, commandport=None, scripts=None, wait=6.0):
        """Maya の commandPort 経由でリスナーを起動する。

        Maya 側に何もインストールしていなくても、commandPort さえ開いていれば動き出せる。
        commandPort は既定で MEL を解釈するため python("...") でくるむ。
        """
        cp = int(commandport or config.COMMANDPORT)
        scripts = (scripts or config.MAYA_SCRIPTS).replace("\\", "/")
        payload = BOOTSTRAP_TEMPLATE.format(scripts=scripts, port=self.port)
        try:
            s = socket.create_connection((self.host, cp), timeout=3.0)
        except OSError as e:
            raise MayaError({
                "type": "BootstrapFailed",
                "message": "commandPort {} に接続できません: {}".format(cp, e),
                "hint": ('Mayaで cmds.commandPort(name=":{}") を実行して開けるか、'
                         'Mayaで import plsmcp_maya; plsmcp_maya.start() を直接実行してください').format(cp),
            }) from None
        try:
            s.sendall(payload.encode("utf-8") + b"\n")
            s.settimeout(3.0)
            try:
                reply = s.recv(4096).decode("utf-8", "replace").strip()
            except socket.timeout:
                reply = ""
        finally:
            s.close()
        deadline = time.time() + wait
        while time.time() < deadline:
            try:
                st = self.ping(timeout=1.0).get("result", {})
                return {"bootstrapped": True, "port": self.port, "commandport": cp,
                        "reply": reply[:200], "listener": st}
            except Exception:
                time.sleep(0.4)
        raise MayaError({
            "type": "BootstrapFailed",
            "message": "commandPort へは送れましたが、リスナーが {} 秒以内に起動しませんでした".format(wait),
            "hint": "Mayaのスクリプトエディタに出たエラーを確認してください。返信: {}".format(reply[:200]),
        })

    def _connect(self, timeout):
        s = socket.create_connection((self.host, self.port), timeout=min(timeout, 5.0))
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return s

    def _roundtrip(self, sock, payload, timeout):
        sock.settimeout(timeout)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        sock.sendall(struct.pack(">I", len(data)) + data)
        (length,) = struct.unpack(">I", _recv_exact(sock, 4))
        return json.loads(_recv_exact(sock, length).decode("utf-8"))

    def ping(self, timeout=3.0):
        """メインスレッドを経由しない生存確認(別接続)。"""
        s = self._connect(timeout)
        try:
            return self._roundtrip(s, {"id": 0, "method": "maya_ping", "params": {}, "token": self.token}, timeout)
        finally:
            s.close()

    def call(self, method, params=None, timeout=None, lease=None):
        timeout = float(timeout or config.TIMEOUT)
        payload = {
            "id": next(self._ids),
            "method": method,
            "params": {k: v for k, v in (params or {}).items() if v is not None},
            "deadline": time.time() + timeout,
            "token": self.token,
        }
        if lease:
            payload["lease"] = lease
        with self._lock:
            for attempt in (1, 2):
                try:
                    if self._sock is None:
                        self._sock = self._connect(timeout)
                    resp = self._roundtrip(self._sock, payload, timeout)
                    break
                except socket.timeout:
                    self._close()
                    raise MayaError(self._timeout_diagnosis(method, timeout)) from None
                except (ConnectionError, OSError) as e:
                    self._close()
                    if attempt == 1 and config.AUTO_BOOTSTRAP and not self._bootstrap_tried:
                        # リスナー未起動と思われる: commandPort から起動を試みる
                        self._bootstrap_tried = True
                        try:
                            self.bootstrap()
                            continue
                        except MayaError:
                            pass
                    if attempt == 2:
                        raise MayaError({
                            "type": "ConnectionError",
                            "message": "Maya に接続できません ({}:{}): {}".format(self.host, self.port, e),
                            "hint": ("Maya でリスナーが起動していません。maya_bootstrap を呼ぶか"
                                     "(要 commandPort)、Mayaで import plsmcp_maya; plsmcp_maya.start() を実行してください"),
                        }) from None
        if not resp.get("ok"):
            raise MayaError(resp.get("error"))
        return resp.get("result")

    def _timeout_diagnosis(self, method, timeout):
        try:
            st = self.ping().get("result", {})
            if st.get("busy"):
                msg = "Maya は応答していますが処理中です({} を {} 秒実行中)".format(
                    st.get("busy_method"), st.get("busy_seconds"))
                hint = "完了を待って maya_ping で busy=false を確認後、結果を検証してから次へ進んでください"
            else:
                msg = "タイムアウト({}秒)。Maya は現在アイドルです".format(timeout)
                hint = "処理は期限切れとして破棄された可能性があります。scene_info 等で状態を確認してください"
        except Exception:
            msg = "タイムアウト({}秒)。Maya が応答しません(ハング/モーダルダイアログの可能性)".format(timeout)
            hint = "ユーザーに Maya の画面(ダイアログが出ていないか)を確認してもらってください"
        return {"type": "Timeout", "message": "{}: {}".format(method, msg), "hint": hint}

    def _close(self):
        if self._sock:
            try:
                self._sock.close()
            except Exception:
                pass
        self._sock = None


# ---------------------------------------------------------------- 使用権（0.3.0）
_BRIDGES = {}
_BRIDGES_LOCK = threading.Lock()


def lease_port(lease):
    u"""使用権の札 "L7891-xxxx" → 7891。形が違えば ValueError。"""
    s = str(lease or "")
    if not s.startswith("L") or "-" not in s:
        raise ValueError("session の形式が違います（maya_claim / maya_launch が返す値をそのまま渡す）: {}".format(s))
    return int(s[1:s.index("-")])


def bridge_for_port(port):
    u"""ポートごとの接続（持続接続を保つ）。既定の接続とは別物。"""
    with _BRIDGES_LOCK:
        b = _BRIDGES.get(int(port))
        if b is None:
            b = _BRIDGES[int(port)] = MayaBridge(port=int(port))
            b._bootstrap_tried = True        # 使用権つきの接続では commandPort からの自動起動をしない
        return b
