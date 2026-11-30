# -*- coding: utf-8 -*-
"""Maya のスクリプトエディタ出力(警告・エラー含む)をリングバッファに取り込む。

AI は Maya の画面を見られないため、「ユーザーが手で操作して出たエラー」や
「別ツールが吐いた警告」を読む手段が必要になる(chadrik/maya-mcp-server の
出力ストリーム resource に相当)。
"""
import collections
import time

_BUF = collections.deque(maxlen=500)
_CALLBACK_ID = None

_KINDS = {}


def _kind(message_type):
    return _KINDS.get(message_type, "info")


def _on_output(message, message_type, _client_data):
    text = (message or "").rstrip()
    if not text:
        return
    _BUF.append({"t": round(time.time(), 3), "kind": _kind(message_type), "text": text[:2000]})


def install():
    """出力コールバックを登録。Maya API が使えない環境では黙ってスキップ。"""
    global _CALLBACK_ID
    if _CALLBACK_ID is not None:
        return False
    try:
        import maya.api.OpenMaya as om
        _KINDS.update({
            om.MCommandMessage.kDisplay: "display", om.MCommandMessage.kInfo: "info",
            om.MCommandMessage.kWarning: "warning", om.MCommandMessage.kError: "error",
            om.MCommandMessage.kResult: "result", om.MCommandMessage.kStackTrace: "trace",
        })
        _CALLBACK_ID = om.MCommandMessage.addCommandOutputCallback(_on_output)
        return True
    except Exception:
        return False


def uninstall():
    global _CALLBACK_ID
    if _CALLBACK_ID is None:
        return
    try:
        import maya.api.OpenMaya as om
        om.MMessage.removeCallback(_CALLBACK_ID)
    except Exception:
        pass
    _CALLBACK_ID = None


def recent(limit=50, kinds=None):
    items = list(_BUF)
    if kinds:
        items = [x for x in items if x["kind"] in kinds]
    return items[-int(limit):]


def clear():
    _BUF.clear()
