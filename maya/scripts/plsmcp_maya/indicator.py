# -*- coding: utf-8 -*-
"""Maya のステータスラインに PLs のプラグを表示する。"""
import os
import time

REFRESH_MS = 400
BUTTON = "PLsMCP_statusIcon"
_state = {"timer": None, "kind": None, "tip": None}


def classify(st, now=None):
    """status() の dict → (種類, ツールチップ)。"""
    now = time.time() if now is None else now
    if not st or not st.get("running"):
        return "off", u"PLsMayaMCP: 停止"
    port = st.get("port")
    head = u"PLsMayaMCP ポート {}{}".format(port, u"（専用）" if st.get("dedicated") else u"")
    lc = st.get("last_call")
    last = u""
    if lc:
        ago = int(max(0, now - float(lc[0])))
        last = u"\n最後の操作: {}（{} 秒前）".format(lc[1], ago)
    lease = st.get("lease")
    if lease:
        mins = max(0, int(lease.get("remaining_seconds", 0)) // 60)
        return "busy", u"{}\n使用中: {}（残り {} 分）{}".format(head, lease.get("label") or u"名札なし", mins, last)
    if st.get("active_calls", 0):
        return "busy", u"{}\n使用中（名札なし）{}".format(head, last)
    return "idle", u"{}\n空き{}".format(head, last)


def _qt():
    try:
        from PySide6 import QtCore, QtGui
    except ImportError:
        from PySide2 import QtCore, QtGui
    return QtCore, QtGui


def icon_path(kind):
    return os.path.join(os.path.dirname(__file__), "icons", "plug_" + kind + ".png")


def toggle(*_):
    import plsmcp_maya as pm
    if pm.status()["running"]:
        stop_listener()
    else:
        pm.start(safe_session=False)


def stop_listener(*_):
    from maya import cmds
    import plsmcp_maya as pm
    # 空き状態の判定と待受停止をまとめ、クリック直前に入った仕事も保護する。
    if pm.stop(if_idle=True):
        return
    kind, detail = classify(pm.status())
    if kind == "off":
        return
    answer = cmds.confirmDialog(title="PLsMayaMCP", message=detail + "\nリスナーを停止しますか？",
                                button=["停止", "取消"], defaultButton="取消",
                                cancelButton="取消", dismissString="取消")
    if answer == "停止":
        pm.stop()


def _status_parent():
    """ステータスラインの中で、ボタンを足せる flowLayout を探す。"""
    from maya import cmds, mel
    try:
        form = mel.eval("$plsmcp_tmp = $gStatusLineForm")
    except Exception:
        return None
    stack = [form]
    while stack:
        lay = stack.pop()
        try:
            kids = cmds.layout(lay, q=True, childArray=True) or []
        except Exception:
            continue
        full = cmds.layout(lay, q=True, fullPathName=True)
        if cmds.objectTypeUI(lay) == "flowLayout":
            return full
        stack.extend(full + "|" + k for k in kids if cmds.layout(full + "|" + k, exists=True))
    return None


def install():
    """状態アイコンを出す（GUI の Maya だけ。既にあれば更新だけ）。"""
    from maya import cmds
    if cmds.about(batch=True):
        return False
    if not cmds.iconTextButton(BUTTON, exists=True):
        parent = _status_parent()
        if not parent:
            return False
        cmds.iconTextButton(BUTTON, parent=parent, style="iconOnly", width=28, height=28,
                            image=icon_path("off"), annotation=u"PLsMayaMCP")
        _state["kind"] = _state["tip"] = None
        cmds.popupMenu(parent=BUTTON, postMenuCommand=_build_menu, button=3)
    cmds.iconTextButton(BUTTON, e=True, command=toggle)
    refresh()
    _start_timer()
    return True


def _build_menu(menu, *_):
    from maya import cmds
    import plsmcp_maya as pm
    cmds.popupMenu(menu, e=True, deleteAllItems=True)
    st = pm.status()
    cmds.menuItem(parent=menu, label=u"起動", enable=not st["running"], command=lambda *_: pm.start(safe_session=False))
    cmds.menuItem(parent=menu, label=u"停止", enable=st["running"], command=stop_listener)
    cmds.menuItem(parent=menu, divider=True)
    cmds.menuItem(parent=menu, label=u"使用権を解放", enable=bool(st.get("lease")), command=_release_confirm)


def _release_confirm(*_):
    from maya import cmds
    import plsmcp_maya as pm
    lease = pm.status().get("lease") or {}
    ans = cmds.confirmDialog(title=u"PLsMayaMCP",
                             message=u"「{}」の使用権を解放しますか？\n作業中の担当は操作できなくなります".format(
                                 lease.get("label", "")),
                             button=[u"解放", u"取消"], defaultButton=u"取消", cancelButton=u"取消")
    if ans == u"解放":
        pm.release_lease()
        refresh()


def refresh():
    """状態を読み直してアイコンとツールチップを更新する（変化した時だけ書く）。"""
    from maya import cmds
    import plsmcp_maya as pm
    if not cmds.iconTextButton(BUTTON, exists=True):
        return None
    kind, tip = classify(pm.status())
    if kind != _state["kind"]:
        cmds.iconTextButton(BUTTON, e=True, image=icon_path(kind))
    tip += "\nクリックで" + ("起動" if kind == "off" else "停止")
    if tip != _state["tip"]:
        cmds.iconTextButton(BUTTON, e=True, annotation=tip)
    _state["kind"], _state["tip"] = kind, tip
    return kind


def show_activity():
    """長い Maya 操作でイベントループが止まる前に、ボタンだけを描き直す。"""
    if _state["timer"] is None or _state["kind"] == "busy":
        return
    if refresh() != "busy":
        return
    from maya import OpenMayaUI
    try:
        from PySide6.QtWidgets import QWidget
        from shiboken6 import wrapInstance
    except ImportError:
        from PySide2.QtWidgets import QWidget
        from shiboken2 import wrapInstance
    control = OpenMayaUI.MQtUtil.findControl(BUTTON)
    if control:
        wrapInstance(int(control), QWidget).repaint()


def _start_timer():
    if _state["timer"] is not None:
        return
    QtCore, _QtGui = _qt()
    t = QtCore.QTimer()
    t.setInterval(REFRESH_MS)

    def tick():
        try:
            if refresh() is None:
                t.stop(); _state["timer"] = None
        except Exception:
            pass
    t.timeout.connect(tick)
    t.start()
    _state["timer"] = t
