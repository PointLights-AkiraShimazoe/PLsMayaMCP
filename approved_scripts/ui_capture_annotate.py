# -*- coding: utf-8 -*-
"""Maya のツールウィンドウをタブごとに撮影し、操作できる部品に番号を描き込む（ドキュメント用）。

main(window, out_dir, prefix, width=None, tabs=None, expand_frames=True, outline=True)
  window        : cmds.window の名前
  out_dir       : PNG / JSON の保存先
  prefix        : ファイル名の頭（例 "bdnUI"）→ <prefix>_tab<N>.png / .json
  width         : ウィンドウ幅（論理px）。None なら現在の幅
  tabs          : 撮るタブの番号リスト（1 始まり）。None なら全タブ。タブが無い窓は 1 枚
  expand_frames : 折り畳みフレームを全部開いてから撮る
  outline       : 番号を振った部品を赤枠で囲む

番号の対象: QPushButton / QCheckBox / QRadioButton / QComboBox（表示中のもの）。
並び順: 上から下、同じ行は左から右。各番号の部品名・種類・表示文字・位置を JSON に出す。
ウィンドウは中身が全部入る高さまで一時的に伸ばして撮り、終わったら元の大きさに戻す。
"""
import json
import os

import maya.cmds as cmds
import maya.OpenMayaUI as omui

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from shiboken6 import wrapInstance
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets
    from shiboken2 import wrapInstance


TARGET_TYPES = (QtWidgets.QPushButton, QtWidgets.QCheckBox, QtWidgets.QRadioButton, QtWidgets.QComboBox)


def _qt(name, kind="window"):
    finder = {"window": omui.MQtUtil.findWindow, "layout": omui.MQtUtil.findLayout,
              "control": omui.MQtUtil.findControl}[kind]
    ptr = finder(name)
    return wrapInstance(int(ptr), QtWidgets.QWidget) if ptr else None


def _pump(n=6):
    app = QtWidgets.QApplication.instance()
    for _ in range(n):
        app.processEvents()
    cmds.refresh(force=True)


def _top_tab(window):
    tabs = [t for t in (cmds.lsUI(type="tabLayout", long=True) or []) if t.startswith(window + "|")]
    return min(tabs, key=lambda t: t.count("|")) if tabs else None


def _expand(window):
    for fl in cmds.lsUI(type="frameLayout", long=True) or []:
        if not fl.startswith(window + "|"):
            continue
        try:
            if cmds.frameLayout(fl, q=True, collapsable=True) and cmds.frameLayout(fl, q=True, collapse=True):
                cmds.frameLayout(fl, e=True, collapse=False)
        except Exception:
            pass


def _needed_height(win):
    """スクロール無しで中身が全部見える窓の高さ。"""
    extra = 0
    for sa in win.findChildren(QtWidgets.QScrollArea):
        if not sa.isVisibleTo(win) or not sa.widget():
            continue
        inner = sa.widget()
        need = max(inner.sizeHint().height(), inner.minimumSizeHint().height(), inner.height())
        extra = max(extra, need - sa.viewport().height())
    return win.height() + max(0, extra) + 4


def _label(w):
    if isinstance(w, QtWidgets.QComboBox):
        return w.currentText()
    try:
        return w.text()
    except Exception:
        return ""


def _collect(win):
    items = []
    for w in win.findChildren(QtWidgets.QWidget):
        if not isinstance(w, TARGET_TYPES):
            continue
        if not w.isVisibleTo(win) or w.width() < 6 or w.height() < 6:
            continue
        # タブバーの中のボタン等は除外
        p = w.parentWidget()
        skip = False
        while p is not None and p is not win:
            if isinstance(p, QtWidgets.QTabBar) or not p.isVisibleTo(win):
                skip = True
                break
            p = p.parentWidget()
        if skip:
            continue
        pos = w.mapTo(win, QtCore.QPoint(0, 0))
        items.append({"widget": w, "x": pos.x(), "y": pos.y(), "w": w.width(), "h": w.height()})
    items.sort(key=lambda it: (round((it["y"] + it["h"] / 2.0) / 10.0), it["x"]))
    out = []
    for i, it in enumerate(items, 1):
        w = it.pop("widget")
        it.update(n=i, name=w.objectName(), type=type(w).__name__, text=_label(w),
                  checked=(w.isChecked() if isinstance(w, (QtWidgets.QCheckBox, QtWidgets.QRadioButton)) else None),
                  enabled=w.isEnabled())
        out.append(it)
    return out


def _annotate(pix, items, outline):
    painter = QtGui.QPainter(pix)
    painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
    red = QtGui.QColor(229, 57, 53)
    font = QtGui.QFont("Arial", 8)
    font.setBold(True)
    painter.setFont(font)
    if outline:
        pen = QtGui.QPen(red)
        pen.setWidthF(1.5)
        painter.setPen(pen)
        painter.setBrush(QtCore.Qt.NoBrush)
        for it in items:
            painter.drawRect(QtCore.QRectF(it["x"] + 0.5, it["y"] + 0.5, it["w"] - 1, it["h"] - 1))
    r = 9.0
    for it in items:
        cx = max(r + 1, it["x"] + 2)
        cy = max(r + 1, it["y"] + 2)
        painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255), 1.2))
        painter.setBrush(red)
        painter.drawEllipse(QtCore.QPointF(cx, cy), r, r)
        painter.setPen(QtGui.QColor(255, 255, 255))
        painter.drawText(QtCore.QRectF(cx - r, cy - r, r * 2, r * 2), QtCore.Qt.AlignCenter, str(it["n"]))
    painter.end()
    return pix


def main(window, out_dir, prefix, width=None, tabs=None, expand_frames=True, outline=True):
    if not cmds.window(window, exists=True):
        raise RuntimeError("ウィンドウがありません: {}".format(window))
    win = _qt(window)
    if win is None:
        raise RuntimeError("Qt ウィジェットが取れません: {}".format(window))
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)

    orig = win.size()
    tab = _top_tab(window)
    children = cmds.tabLayout(tab, q=True, childArray=True) if tab else [None]
    labels = cmds.tabLayout(tab, q=True, tabLabel=True) if tab else [""]
    indices = tabs or list(range(1, len(children) + 1))
    results = []
    try:
        for idx in indices:
            if tab:
                cmds.tabLayout(tab, e=True, selectTabIndex=idx)
            _pump()
            if expand_frames:
                _expand(window)
                _pump()
            w = int(width) if width else win.width()
            win.resize(w, orig.height())
            _pump()
            win.resize(w, _needed_height(win))
            _pump(10)
            pix = win.grab()
            items = _collect(win)
            pix = _annotate(pix, items, outline)
            base = os.path.join(out_dir, "{}_tab{}".format(prefix, idx))
            pix.save(base + ".png", "PNG")
            raw = win.grab()
            raw.save(base + "_raw.png", "PNG")
            meta = {"window": window, "tab_index": idx, "tab_label": labels[idx - 1] if tab else "",
                    "size": [win.width(), win.height()], "items": items}
            with open(base + ".json", "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False, indent=1)
            results.append({"png": base + ".png", "tab": meta["tab_label"], "count": len(items),
                            "size": meta["size"]})
    finally:
        win.resize(orig)
        _pump()
    return {"shots": results}
