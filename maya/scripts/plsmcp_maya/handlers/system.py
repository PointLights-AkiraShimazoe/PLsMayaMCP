# -*- coding: utf-8 -*-
"""system: 環境情報・コマンドヘルプ(ハルシネーション対策の一次情報源)。"""
from maya import cmds

from .. import outputs
from ..registry import command, invoke, COMMANDS
from ..errors import InvalidParams


@command()
def maya_info():
    """Maya環境の要約。AIは最初にこれを読んで単位・軸・fpsを把握する。"""
    try:
        renderer = cmds.getAttr("defaultRenderGlobals.currentRenderer")
    except Exception:
        renderer = None
    return {
        "version": cmds.about(version=True),
        "api_version": cmds.about(apiVersion=True),
        "batch": cmds.about(batch=True),
        "scene": cmds.file(q=True, sceneName=True) or "(untitled)",
        "modified": cmds.file(q=True, modified=True),
        "units": {
            "linear": cmds.currentUnit(q=True, linear=True),
            "angle": cmds.currentUnit(q=True, angle=True),
            "time": cmds.currentUnit(q=True, time=True),
        },
        "up_axis": cmds.upAxis(q=True, axis=True),
        "renderer": renderer,
        "plugins_loaded": sorted(cmds.pluginInfo(q=True, listPlugins=True) or []),
        "official_mcp": _official_mcp(),
    }


def _official_mcp():
    """Autodesk の公式 Maya MCP Server（2027.3 以降）がこの Maya で開いているか（0.3.9）。"""
    try:
        from ..dedicated import official_mcp_state
        return official_mcp_state()
    except Exception as e:
        return {"error": str(e)}


@command()
def maya_command_help(command_name):
    """maya.cmds コマンドのフラグ一覧を返す。存在しないコマンドを使う前に確認する。"""
    if not hasattr(cmds, command_name):
        raise InvalidParams(
            "maya.cmds に {} は存在しません".format(command_name),
            hint="プラグインコマンドならプラグインのロードが必要です(maya_info の plugins_loaded 参照)",
        )
    text = cmds.help(command_name) or ""
    return {"command": command_name, "help": text[:6000], "truncated": len(text) > 6000}


@command()
def maya_node_type_info(node_type, attr_limit=300):
    """ノードタイプの継承と属性名一覧。createNode 前の確認用。"""
    import maya.api.OpenMaya as om
    if node_type not in (cmds.allNodeTypes() or []):
        raise InvalidParams("未知のノードタイプ: {}".format(node_type),
                            hint="プラグイン由来ならロード状態を確認してください")
    inherited = cmds.nodeType(node_type, isTypeName=True, inherited=True) or []
    attrs = []
    try:
        arr = om.MNodeClass(node_type).getAttributes()
        for i in range(len(arr)):
            attrs.append(om.MFnAttribute(arr[i]).name)
    except Exception:
        pass
    return {"node_type": node_type, "inherits": inherited,
            "attributes": attrs[:attr_limit], "attr_total": len(attrs)}


@command(mutating=False)
def maya_load_plugin(plugin):
    """プラグインをロード(fbxmaya, objExport, AbcImport, mayaUsdPlugin, mtoa 等)。"""
    if not cmds.pluginInfo(plugin, q=True, loaded=True):
        cmds.loadPlugin(plugin, quiet=True)
    return {"plugin": plugin, "loaded": bool(cmds.pluginInfo(plugin, q=True, loaded=True))}


# --------------------------------------------------------------------------- 動的コマンド
@command(thread="any")
def maya_list_commands(pattern=None, limit=300):
    """このリスナーが持つ全コマンド(プラグイン追加分を含む)の一覧。maya_call で呼べる。"""
    import fnmatch
    names = sorted(COMMANDS)
    if pattern:
        names = [n for n in names if fnmatch.fnmatch(n, pattern)]
    items = [{"name": n, "summary": COMMANDS[n].doc, "mutating": COMMANDS[n].mutating,
              "params": COMMANDS[n].params()} for n in names[:limit]]
    return {"commands": items, "total": len(names)}


@command(mutating=False)
def maya_call(command_name, params=None):
    """MCPツールとして公開されていないコマンド(plugins/ 追加分など)を呼ぶ。
    引数検査・Undoチャンク・巻き戻しは通常ツールと同じ扱いになる。"""
    if command_name == "maya_call":
        raise InvalidParams("maya_call の再帰呼び出しはできません")
    return {"command": command_name, "result": invoke(command_name, params or {}, _depth=1)}


@command(thread="any")
def maya_search_commands(keyword, limit=40):
    """maya.cmds のコマンド名を部分一致で検索する。使うコマンドの当たりをつけてから
    maya_command_help で詳細を見る(推測でコマンド名を作らないため)。"""
    from maya import cmds as _c
    kw = keyword.lower()
    hits = sorted(n for n in dir(_c) if not n.startswith("_") and kw in n.lower())
    return {"keyword": keyword, "matches": hits[:limit], "total": len(hits)}


@command(thread="any")
def maya_recent_output(limit=50, kinds=None):
    """Mayaのスクリプトエディタ出力(warning/error含む)の直近ログ。
    kinds 例: ["error","warning"]。ユーザーの手作業や他ツールが出したエラーもここで読める。"""
    return {"output": outputs.recent(limit, kinds)}


@command(mutating=False)
def maya_safe_session(enable=True):
    """MCP作業中の自動保存を止め、Undoを有効化する(タイムアウトと巻き戻し不能の予防)。"""
    import plsmcp_maya
    return {"previous": plsmcp_maya._safe_session(enable), "enabled": bool(enable)}


@command(thread="any")
def maya_reload_plugins():
    """plugins/ フォルダを読み直す(コマンドを追加した直後に呼ぶ)。"""
    import plsmcp_maya
    res = plsmcp_maya.reload_plugins()
    res["commands"] = len(COMMANDS)
    return res
