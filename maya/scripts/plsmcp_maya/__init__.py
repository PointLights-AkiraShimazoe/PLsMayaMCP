# -*- coding: utf-8 -*-
"""PLsMayaMCP - Maya側エントリポイント。

使い方(Maya Script Editor / userSetup.py):
    import plsmcp_maya
    plsmcp_maya.start()            # 127.0.0.1:7890 で待受
    plsmcp_maya.install_menu()     # メニュー追加(任意)

commandPort だけ開けてある場合は、MCPサーバ側の maya_bootstrap がこの start() を
自動で呼ぶ(モジュールのインストール不要で起動できる経路)。
"""
import glob
import os

from . import registry
from . import handlers  # noqa: F401  (import でコマンド登録)
from . import outputs
from .listener import Listener, PROTOCOL_VERSION

__version__ = "0.3.11"
PORT_RANGE = (7890, 7899)       # ポート未指定の時はここから空きを探す（複数 Maya）

_listener = None
_safe_session_prev = {}


def _load_plugins():
    """plugins/ 配下の .py を読み込む(スタジオ固有コマンドを追加する場所)。

    PatrickPalmer/MayaMCP の「ファイルを置くだけでツールが増える」方式。
    追加したコマンドは maya_list_commands に現れ、maya_call から呼べる。
    """
    loaded, failed = [], {}
    plug_dir = os.path.join(os.path.dirname(__file__), "plugins")
    extra = [p for p in os.environ.get("PLSMCP_PLUGIN_DIRS", "").split(";") if p.strip()]
    for d in [plug_dir] + extra:
        for path in sorted(glob.glob(os.path.join(d, "*.py"))):
            name = os.path.splitext(os.path.basename(path))[0]
            if name.startswith("_"):
                continue
            try:
                import importlib.util
                spec = importlib.util.spec_from_file_location("plsmcp_plugin_" + name, path)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                loaded.append(name)
            except Exception as e:
                failed[name] = str(e)
    return {"loaded": loaded, "failed": failed}


def _safe_session(enable=True):
    """MCP 作業中に人手の介在を要求する要素を減らす(dcc-mcp-maya の safe session)。

    - 自動保存を止める(長い自動保存が MCP 呼び出しのタイムアウト原因になるため)
    - Undo を有効化しておく(巻き戻しが機能する前提条件)
    """
    from maya import cmds
    global _safe_session_prev
    if enable:
        try:
            _safe_session_prev = {
                "autosave": cmds.autoSave(q=True, enable=True),
                "undo": cmds.undoInfo(q=True, state=True),
            }
            cmds.autoSave(enable=False)
            if not _safe_session_prev["undo"]:
                cmds.undoInfo(state=True)
        except Exception:
            _safe_session_prev = {}
    elif _safe_session_prev:
        try:
            cmds.autoSave(enable=_safe_session_prev.get("autosave", True))
        except Exception:
            pass
        _safe_session_prev = {}
    return dict(_safe_session_prev)


def _free_port(host="127.0.0.1"):
    import socket
    for p in range(PORT_RANGE[0], PORT_RANGE[1] + 1):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind((host, p))
            return p
        except OSError:
            continue
        finally:
            s.close()
    raise RuntimeError("空きポートがありません（{}〜{}）".format(*PORT_RANGE))


def _write_session_file(port):
    u"""maya_launch の専用 Maya：実際に待ち受けたポートと pid をサーバーへ知らせる（0.3.2）。"""
    path = os.environ.get("PLSMCP_SESSION_FILE")
    if not path:
        return
    import json
    try:
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"port": int(port), "pid": os.getpid(), "time": __import__("time").time()}, f)
        os.replace(tmp, path)
    except Exception as e:
        print("[PLsMayaMCP] session ファイルを書けません:", e)


def start(port=None, allow_exec=None, token=None, safe_session=True):
    """リスナー起動。既に起動済みなら何もしない。
    port も PLSMCP_PORT も無い時は 7890〜7899 の空きを使う（0.3.0。2 台目以降の Maya でも起動できる）。"""
    global _listener
    if _listener and _listener.running:
        return _listener
    port = port or os.environ.get("PLSMCP_PORT")
    auto = not port
    port = int(port) if port else _free_port()
    token = token or os.environ.get("PLSMCP_TOKEN") or None
    if allow_exec is None:
        # 0.3.4: 任意コード実行は全ての Maya（人の Maya・専用 Maya とも）で既定で許可する（2026-11-13 方針）。
        #   止めたい時だけ Maya 起動環境に PLSMCP_EXEC=0。
        #   旧 PLSMCP_ALLOW_EXEC / PLSMCP_DEDICATED_ALLOW_EXEC は setup スクリプトが既定値 0 を書いていたため参照しない。
        allow_exec = os.environ.get("PLSMCP_EXEC", "1").strip().lower() not in ("0", "false", "no", "off")
    registry.SETTINGS["allow_exec"] = bool(allow_exec)
    registry.SETTINGS["debug"] = os.environ.get("PLSMCP_DEBUG", "0") == "1"
    registry.SETTINGS["script_dirs"] = [
        p for p in os.environ.get("PLSMCP_SCRIPT_DIRS", "").split(";") if p.strip()
    ] or [os.path.join(os.path.expanduser("~"), "plsmcp_scripts")]
    plugins = _load_plugins()
    outputs.install()
    if safe_session:
        _safe_session(True)
    dedicated = os.environ.get("PLSMCP_DEDICATED", "0") == "1"
    if dedicated:
        try:                            # 0.3.6: 安全確認で止まらない（確認→拒否）・専用の導入先を信頼
            from . import dedicated as _ded
            om = _ded.apply_safety().get("official_mcp") or {}
            if om.get("closed") or om.get("close_error"):
                print("[PLsMayaMCP] 専用 Maya で開いていた公式の Maya MCP Server を閉じました:", om)
        except Exception as e:
            print("[PLsMayaMCP] 専用 Maya の安全確認の設定に失敗:", e)
        try:                            # 0.3.6: module_paths の検証版を人の導入版より先に import させる
            pm = _ded.prefer_modules()
            if pm["conflicts"]:
                print("[PLsMayaMCP] 人の導入版から読み込み済みだったものを外しました（次の import で検証版）:",
                      ", ".join(c["package"] for c in pm["conflicts"]))
        except Exception as e:
            print("[PLsMayaMCP] module_paths の読み込み順の調整に失敗:", e)
    movable =dedicated and os.environ.get("PLSMCP_PORT_MOVE", "0") == "1"
    if auto:
        candidates = [p for p in range(PORT_RANGE[0], PORT_RANGE[1] + 1) if p >= port]
    elif movable:
        # 0.3.2: 専用 Maya は指定ポートを取れなければ範囲内の別の空きへ移り、実際のポートを session ファイルで知らせる
        lo, hi = (int(x) for x in os.environ.get("PLSMCP_PORT_RANGE", "{}-{}".format(*PORT_RANGE)).split("-"))
        candidates = [port] + [p for p in range(lo, hi + 1) if p != port]
    else:
        candidates = [port]
    last = None
    for p in candidates:
        lst = Listener(port=p, token=token)
        try:
            lst.start()
            _listener, port = lst, p
            break
        except OSError as e:            # 取り合いに負けた（自動の時だけ次の空きへ）
            last = e
    else:
        if dedicated:
            # 専用 Maya（空シーン）がポートを取れなかった＝札と待受がずれる。残すと誰も使えないので自分で閉じる（0.3.1）
            print("[PLsMayaMCP] 専用 Maya がポート {} を取れませんでした。この Maya を閉じます: {}".format(port, last))
            try:
                import maya.utils
                from maya import cmds
                maya.utils.executeDeferred(lambda: cmds.quit(force=True))
            except Exception:
                pass
        raise last or RuntimeError("リスナーを起動できません")
    _write_session_file(port)
    try:
        from . import indicator
        indicator.install()             # 状態アイコン（GUI の時だけ。失敗しても待受は続ける）
    except Exception as e:
        print("[PLsMayaMCP] 状態アイコンを出せません:", e)
    print("[PLsMayaMCP] listening on 127.0.0.1:{} (commands={}, allow_exec={}, plugins={})".format(
        port, len(registry.COMMANDS), registry.SETTINGS["allow_exec"], plugins["loaded"]))
    return _listener


def stop(if_idle=False):
    global _listener
    if _listener:
        if not _listener.stop(if_idle=if_idle):
            return False
        print("[PLsMayaMCP] stopped")
    _listener = None
    try:
        from . import indicator
        indicator.refresh()             # 停止の表示へ
    except Exception:
        pass
    outputs.uninstall()
    _safe_session(False)
    return True


def release_lease():
    """この Maya の使用権を手で解放する（担当が解放し忘れた時。Maya の Script Editor から）。"""
    if _listener:
        return _listener.release(force=True)


def status():
    return {
        "running": bool(_listener and _listener.running),
        "port": _listener.port if _listener else None,
        "lease": _listener.lease_info() if _listener else None,
        "dedicated": bool(_listener and _listener.dedicated),
        "last_call": (list(_listener.last_call) if (_listener and _listener.last_call) else None),
        "active_calls": _listener.active_calls if _listener else 0,
        "clients": _listener.clients if _listener else 0,
        "allow_exec": registry.SETTINGS["allow_exec"],
        "commands": sorted(registry.COMMANDS),
        "version": __version__,
        "protocol": PROTOCOL_VERSION,
    }


def set_allow_exec(value):
    registry.SETTINGS["allow_exec"] = bool(value)


def reload_plugins():
    return _load_plugins()


def install_menu():
    from . import ui
    ui.install_menu()
