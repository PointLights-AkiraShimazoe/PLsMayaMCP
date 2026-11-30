# -*- coding: utf-8 -*-
"""リスナーの状態アイコン（0.3.0）。Maya のステータスラインの右端に小さな丸を出す。

  灰  … 停止（リスナーが動いていない）
  緑  … 待受中・空き
  黄  … 使用中（使用権なしの呼び出しが直近 RECENT 秒以内にあった＝名札なし）
  橙  … 使用中（使用権あり。名札＝担当のスレッド名）
マウスを載せると、ポート・名札・残り時間・最後の操作をツールチップで出す。右クリックで 起動 / 停止 / 使用権の解放。

classify() は Maya に依存しない（試験できる）。描画は Qt、配置は maya.cmds の iconTextButton。
"""
import os
import tempfile
import time

RECENT = 60.0                       # 名札なしの呼び出しを「使用中」とみなす秒数
REFRESH_MS = 2000
BUTTON = "PLsMCP_statusIcon"
COLORS = {"off": (110, 112, 120), "idle": (70, 190, 110), "recent": (235, 200, 60), "leased": (245, 140, 50)}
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
        return "leased", u"{}\n使用中: {}（残り {} 分）{}".format(head, lease.get("label") or u"名札なし", mins, last)
    if lc and now - float(lc[0]) <= RECENT:
        return "recent", u"{}\n使用中（名札なし）{}".format(head, last)
    return "idle", u"{}\n空き{}".format(head, last)


def _qt():
    try:
        from PySide6 import QtCore, QtGui
    except ImportError:
        from PySide2 import QtCore, QtGui
    return QtCore, QtGui


def icon_path(kind, size=20):
    """状態ごとの丸アイコン（PNG）を一度だけ作る。戻り: パス。"""
    d = os.path.join(tempfile.gettempdir(), "plsmcp_icons")
    p = os.path.join(d, "status_{}_{}.png".format(kind, size))
    if os.path.isfile(p):
        return p
    if not os.path.isdir(d):
        os.makedirs(d)
    QtCore, QtGui = _qt()
    img = QtGui.QImage(size, size, QtGui.QImage.Format_ARGB32)
    img.fill(QtCore.Qt.transparent)
    pa = QtGui.QPainter(img)
    pa.setRenderHint(QtGui.QPainter.Antialiasing)
    r, g, b = COLORS[kind]
    pa.setPen(QtGui.QPen(QtGui.QColor(20, 20, 24), 1.5))
    pa.setBrush(QtGui.QColor(r, g, b))
    m = size * 0.2
    pa.drawEllipse(QtCore.QRectF(m, m, size - 2 * m, size - 2 * m))
    pa.end()
    img.save(p)
    return p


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
        cmds.iconTextButton(BUTTON, parent=parent, style="iconOnly", width=22, height=22,
                            image=icon_path("off"), annotation=u"PLsMayaMCP")
        cmds.popupMenu(parent=BUTTON, postMenuCommand=_build_menu, button=3)
    refresh()
    _start_timer()
    return True


def _build_menu(menu, *_):
    from maya import cmds
    import plsmcp_maya as pm
    cmds.popupMenu(menu, e=True, deleteAllItems=True)
    st = pm.status()
    cmds.menuItem(parent=menu, label=u"起動", enable=not st["running"], command=lambda *_: pm.start())
    cmds.menuItem(parent=menu, label=u"停止", enable=st["running"], command=lambda *_: pm.stop())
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
    if tip != _state["tip"]:
        cmds.iconTextButton(BUTTON, e=True, annotation=tip)
    _state["kind"], _state["tip"] = kind, tip
    return kind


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
