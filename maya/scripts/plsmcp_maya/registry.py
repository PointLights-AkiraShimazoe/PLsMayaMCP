# -*- coding: utf-8 -*-
"""コマンド登録とディスパッチ。

- @command でハンドラ登録。mutating=True のものは Undo チャンクで包み、
  失敗時は部分変更を1手で巻き戻す(アトミック化)。
- thread="any" のコマンドは maya.cmds に触れないため、Maya がビジーでも受信スレッドで即答する
  (dcc-mcp-maya のスレッドアフィニティ宣言に相当)。
- 未知の引数は「受け付ける引数一覧」付きで拒否する(AIの引数ハルシネーション対策)。
- 例外のトレースバックは既定で返さない(GG_MayaMCP の方針)。PLSMCP_DEBUG=1 で全文。
"""
import inspect
import time
import traceback

from maya import cmds

from .errors import MCPError, InvalidParams, Expired, Forbidden

COMMANDS = {}

# 実行時設定(listener から書き換え)
SETTINGS = {
    "allow_exec": False,      # script_exec_* を許可するか
    "atomic_rollback": True,  # 失敗時に Undo チャンクを巻き戻すか
    "debug": False,           # トレースバック全文を返すか
    "script_dirs": [],        # script_run_approved / script_write_module の対象ディレクトリ
}


class _Cmd(object):
    def __init__(self, fn, mutating, needs_exec, thread):
        self.fn = fn
        self.mutating = mutating
        self.needs_exec = needs_exec
        self.thread = thread
        self.sig = inspect.signature(fn)
        self.doc = (fn.__doc__ or "").strip().splitlines()[0] if fn.__doc__ else ""

    def params(self):
        out = []
        for p in self.sig.parameters.values():
            out.append({"name": p.name,
                        "required": p.default is inspect.Parameter.empty,
                        "default": None if p.default is inspect.Parameter.empty else p.default})
        return out


def command(name=None, mutating=False, needs_exec=False, thread="main"):
    """thread: "main"(maya.cmds を使う=既定) / "any"(純Python。ビジーでも応答)"""
    def deco(fn):
        COMMANDS[name or fn.__name__] = _Cmd(fn, mutating, needs_exec, thread)
        return fn
    return deco


def _check_params(name, cmd, params):
    accepted = [p for p in cmd.sig.parameters]
    unknown = [k for k in params if k not in accepted]
    if unknown:
        raise InvalidParams(
            "{} に未知の引数: {}".format(name, unknown),
            hint="受け付ける引数: {}".format(accepted),
        )
    missing = [
        p.name for p in cmd.sig.parameters.values()
        if p.default is inspect.Parameter.empty and p.name not in params
    ]
    if missing:
        raise InvalidParams(
            "{} の必須引数が不足: {}".format(name, missing),
            hint="受け付ける引数: {}".format(accepted),
        )


def _run_mutating(name, cmd, params):
    """Undo チャンクで包んで実行。失敗時は巻き戻しを試み、結果を例外に記録して再送出する。"""
    chunk = "MCP_{}".format(name)
    cmds.undoInfo(openChunk=True, chunkName=chunk)
    try:
        result = cmd.fn(**params)
    except Exception as e:
        cmds.undoInfo(closeChunk=True)
        rolled = False
        if SETTINGS["atomic_rollback"]:
            # 空チャンクのときに「ユーザーの直前操作」を誤って Undo しないよう、
            # 先頭が自分のチャンクであることを確認してから巻き戻す。
            try:
                if cmds.undoInfo(q=True, undoName=True) == chunk:
                    cmds.undo()
                    rolled = True
            except Exception:
                pass
        e.plsmcp_rolled_back = rolled
        raise
    cmds.undoInfo(closeChunk=True)
    return result


def invoke(method, params, _depth=0):
    """引数検査・権限確認・Undo チャンクまで含めた単発実行。maya_call からも使う。"""
    if _depth > 2:
        raise InvalidParams("maya_call の入れ子が深すぎます")
    cmd = COMMANDS.get(method)
    if cmd is None:
        raise InvalidParams(
            "未知のコマンド: {}".format(method),
            hint="maya_list_commands で一覧を取得できます",
        )
    if cmd.needs_exec and not SETTINGS["allow_exec"]:
        raise Forbidden(
            "任意コード実行はMaya側で無効化されています",
            hint="Mayaメニュー PLs MCP > Allow Script Exec を有効にするか、script_run_approved を使ってください",
        )
    params = params or {}
    _check_params(method, cmd, params)
    if cmd.mutating:
        return _run_mutating(method, cmd, params)
    return cmd.fn(**params)


def dispatch(method, params, deadline=None):
    """メインスレッド(または thread="any" なら受信スレッド)で呼ばれる。戻り値は JSON 化前の dict。"""
    from .util import to_jsonable

    started = time.time()
    try:
        if deadline and started > deadline:
            raise Expired(
                "MCPサーバ側で既にタイムアウトしたリクエストのため破棄しました: {}".format(method),
                hint="Mayaが重い処理中だった可能性があります。maya_ping で状態を確認してから再実行してください",
            )
        result = invoke(method, params)
        return {
            "ok": True,
            "result": to_jsonable(result),
            "elapsed_ms": int((time.time() - started) * 1000),
        }
    except MCPError as e:
        return {
            "ok": False,
            "error": {"type": type(e).__name__, "message": e.message, "hint": e.hint,
                      "data": to_jsonable(e.data),
                      "rolled_back": getattr(e, "plsmcp_rolled_back", False)},
        }
    except Exception as e:  # Maya の RuntimeError など
        err = {
            "type": type(e).__name__,
            "message": str(e).strip() or type(e).__name__,
            "hint": "Mayaコマンドがエラーを返しました。引数・対象ノード・現在のモードを確認してください",
            "rolled_back": getattr(e, "plsmcp_rolled_back", False),
        }
        if SETTINGS["debug"]:
            err["trace"] = traceback.format_exc().strip()
        else:
            # 生のトレースバックは既定で返さない。発生位置だけ1行添える。
            tb = traceback.extract_tb(e.__traceback__)
            if tb:
                err["where"] = "{}:{} in {}".format(
                    tb[-1].filename.replace("\\", "/").split("/")[-1], tb[-1].lineno, tb[-1].name)
        return {"ok": False, "error": err}
