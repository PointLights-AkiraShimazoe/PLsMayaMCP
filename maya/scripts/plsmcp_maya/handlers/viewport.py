# -*- coding: utf-8 -*-
"""viewport: ビューポートキャプチャ(視覚フィードバック)・フレーミング・表示モード。"""
import os
import tempfile
import time

from maya import cmds

from ..registry import command
from ..errors import MCPError, InvalidParams
from ..util import require_nodes, require_node


def _model_panel():
    p = cmds.getPanel(withFocus=True)
    if p and cmds.getPanel(typeOf=p) == "modelPanel":
        return p
    vis = [x for x in (cmds.getPanel(visiblePanels=True) or []) if cmds.getPanel(typeOf=x) == "modelPanel"]
    if not vis:
        raise MCPError("可視の modelPanel がありません", hint="Mayaでビューポートを表示してください(バッチモード不可)")
    return vis[0]


@command()
def viewport_capture(width=960, height=540, camera=None, frame=None, display=None):
    """現在のビューポートを PNG にして返す。AIが結果を『見て』判断するための主要フィードバック手段。
    display: None / wireframe / smooth / textured"""
    if cmds.about(batch=True):
        raise MCPError("バッチモードではキャプチャできません")
    panel = _model_panel()
    prev_cam = cmds.modelPanel(panel, q=True, camera=True)
    prev_disp = cmds.modelEditor(panel, q=True, displayAppearance=True)
    prev_tex = cmds.modelEditor(panel, q=True, displayTextures=True)
    path = os.path.join(tempfile.gettempdir(), "plsmcp_capture_{}.png".format(int(time.time() * 1000)))
    try:
        cmds.setFocus(panel)
        if camera:
            cmds.modelPanel(panel, edit=True, camera=require_node(camera))
        if display == "wireframe":
            cmds.modelEditor(panel, edit=True, displayAppearance="wireframe")
        elif display in ("smooth", "textured"):
            cmds.modelEditor(panel, edit=True, displayAppearance="smoothShaded", displayTextures=display == "textured")
        f = frame if frame is not None else cmds.currentTime(q=True)
        cmds.playblast(frame=[f], format="image", compression="png", completeFilename=path, viewer=False,
                       showOrnaments=False, percent=100, widthHeight=(int(width), int(height)),
                       forceOverwrite=True, offScreen=True, clearCache=True)
    finally:
        cmds.modelPanel(panel, edit=True, camera=prev_cam)
        cmds.modelEditor(panel, edit=True, displayAppearance=prev_disp, displayTextures=prev_tex)
    if not os.path.exists(path):
        raise MCPError("キャプチャに失敗しました", hint="ビューポートが表示されているか確認")
    return {"path": path, "camera": camera or prev_cam, "width": width, "height": height}


@command()
def viewport_frame(nodes=None, camera=None, all_objects=False):
    kw = {}
    if camera:
        kw["camera"] = require_node(camera)
    if nodes:
        cmds.viewFit(*require_nodes(nodes), **kw)
    elif all_objects:
        cmds.viewFit(allObjects=True, **kw)
    else:
        raise InvalidParams("nodes か all_objects=true を指定してください")
    return {"framed": nodes or "all"}


@command(mutating=True)
def camera_look_at(camera, target, distance=None, position=None):
    """カメラを position に置き target を向ける(aimConstraint を一時使用して削除)。"""
    cam = require_node(camera)
    if cmds.objectType(cam, isAType="shape"):
        cam = cmds.listRelatives(cam, parent=True, fullPath=True)[0]
    tgt = require_node(target)
    center = cmds.objectCenter(tgt, gl=True)
    if position is not None:
        cmds.xform(cam, translation=position, worldSpace=True)
    elif distance is not None:
        cur = cmds.xform(cam, q=True, translation=True, worldSpace=True)
        d = [c - t for c, t in zip(cur, center)]
        ln = max(sum(x * x for x in d) ** 0.5, 1e-6)
        cmds.xform(cam, translation=[t + x / ln * distance for t, x in zip(center, d)], worldSpace=True)
    loc = cmds.spaceLocator()[0]
    cmds.xform(loc, translation=center, worldSpace=True)
    con = cmds.aimConstraint(loc, cam, aimVector=(0, 0, -1), upVector=(0, 1, 0), worldUpType="scene")
    cmds.delete(con, loc)
    return {"camera": cam, "target_center": center,
            "translate": cmds.xform(cam, q=True, translation=True, worldSpace=True)}
