# -*- coding: utf-8 -*-
"""ui_dock: Maya のパネル（workspaceControl）のドッキングを MCP から操作・観察する（2026-11-13）。

専用 Maya はプリファレンスの写しで起動するため、パネルの配置は人の環境次第になる。
検証で «このパネルを、このタブ群に入れた状態» を作るためのコマンド。

- ui_dock          : control を target のタブ群へ入れる（where="tab"）か、target の上下左右へドック
- ui_control_info  : パネルの幅・高さ・表示・フローティング・同じタブ群の兄弟

いずれも allow_exec 不要。maya_call から session 付きで呼ぶ。
"""
from maya import cmds, mel

from plsmcp_maya.registry import command
from plsmcp_maya.errors import InvalidParams

# 標準パネルの «開くコマンド»（未作成のパネルを先に作るため）
_OPENERS = {
    "ToolSettings": "toolPropertyWindow",
    "AttributeEditor": "openAEWindow",
    "ChannelBoxLayerEditor": "",
    "Outliner": "OutlinerWindow",
}


def _ensure(control):
    if cmds.workspaceControl(control, q=True, exists=True):
        return True
    op = _OPENERS.get(control)
    if op:
        try:
            mel.eval(op)
        except Exception:
            pass
    return cmds.workspaceControl(control, q=True, exists=True)


def _tab_siblings(control):
    try:
        import maya.OpenMayaUI as omui
        try:
            from shiboken6 import wrapInstance
            from PySide6 import QtWidgets
        except ImportError:
            from shiboken2 import wrapInstance
            from PySide2 import QtWidgets
        p = omui.MQtUtil.findControl(control)
        if not p:
            return None
        w = wrapInstance(int(p), QtWidgets.QWidget)
        while w is not None and not isinstance(w, QtWidgets.QTabWidget):
            w = w.parentWidget()
        if w is None:
            return []
        return [w.widget(i).objectName() for i in range(w.count())]
    except Exception as e:
        return "ERR %s" % e


@command()
def ui_control_info(controls=None):
    """パネルの状態。controls 省略時は右側の標準パネル。"""
    names = controls or ["ChannelBoxLayerEditor", "AttributeEditor", "ToolSettings"]
    out = {}
    for n in names:
        if not cmds.workspaceControl(n, q=True, exists=True):
            out[n] = None
            continue
        d = {}
        for f in ("width", "height", "floating", "visible", "collapse"):
            try:
                d[f] = cmds.workspaceControl(n, q=True, **{f: True})
            except Exception as e:
                d[f] = "ERR %s" % e
        d["tab_group"] = _tab_siblings(n)
        out[n] = d
    return out


@command(mutating=True)
def ui_dock(control, target, where="tab"):
    """control を target へドックする。where = tab / left / right / top / bottom。"""
    where = str(where).lower()
    if where not in ("tab", "left", "right", "top", "bottom"):
        raise InvalidParams("where は tab / left / right / top / bottom のどれか")
    if not _ensure(control):
        raise InvalidParams("パネルがありません: %s" % control)
    if not cmds.workspaceControl(target, q=True, exists=True):
        raise InvalidParams("ドック先のパネルがありません: %s" % target)
    if where == "tab":
        cmds.workspaceControl(control, e=True, tabToControl=[target, -1])
    else:
        cmds.workspaceControl(control, e=True, dockToControl=[target, where])
    cmds.workspaceControl(control, e=True, visible=True)
    return ui_control_info([control, target])
