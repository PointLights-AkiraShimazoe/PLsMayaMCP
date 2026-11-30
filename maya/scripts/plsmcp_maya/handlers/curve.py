# -*- coding: utf-8 -*-
"""curve: NURBSカーブの作成と検査(GG_MayaMCP の curve ファミリ相当)。

リグのコントローラ作成に直結するため、Maya 側では必須の粒度。
"""
from maya import cmds

from ..registry import command
from ..errors import InvalidParams
from ..util import require_node, vec3

_SHAPES = {
    "circle": [(1, 0, 0)],  # circle コマンドで生成
    "square": [(-1, 0, -1), (-1, 0, 1), (1, 0, 1), (1, 0, -1), (-1, 0, -1)],
    "cube": [(-1, 1, 1), (-1, 1, -1), (1, 1, -1), (1, 1, 1), (-1, 1, 1), (-1, -1, 1), (-1, -1, -1),
             (-1, 1, -1), (-1, -1, -1), (1, -1, -1), (1, 1, -1), (1, -1, -1), (1, -1, 1), (1, 1, 1),
             (1, -1, 1), (-1, -1, 1)],
    "diamond": [(0, 1, 0), (1, 0, 0), (0, 0, 1), (0, 1, 0), (-1, 0, 0), (0, 0, -1), (0, 1, 0),
                (0, 0, 1), (-1, 0, 0), (0, -1, 0), (1, 0, 0), (0, 0, -1), (0, -1, 0), (0, 0, 1)],
    "arrow": [(0, 0, 2), (1, 0, 0.5), (0.5, 0, 0.5), (0.5, 0, -2), (-0.5, 0, -2), (-0.5, 0, 0.5),
              (-1, 0, 0.5), (0, 0, 2)],
}


@command(mutating=True)
def curve_create(shape="circle", name=None, degree=1, scale=1.0, normal=None, points=None,
                 translate=None):
    """リグ用コントローラ等の NURBS カーブを作る。
    shape: circle / square / cube / diamond / arrow / custom(points 指定)"""
    if shape == "circle":
        node = cmds.circle(name=name or "ctrl1", normal=vec3(normal) if normal else (0, 1, 0),
                           radius=scale, constructionHistory=False)[0]
    else:
        pts = points if shape == "custom" else _SHAPES.get(shape)
        if not pts:
            raise InvalidParams("未知の shape: {}".format(shape),
                                hint="circle/square/cube/diamond/arrow/custom(points必須)")
        pts = [[c * scale for c in p] for p in pts]
        node = cmds.curve(name=name or "ctrl1", degree=degree, point=pts)
    if translate:
        cmds.xform(node, translation=vec3(translate), worldSpace=True)
    return {"curve": cmds.ls(node, long=True)[0],
            "shape": cmds.listRelatives(node, shapes=True, fullPath=True)[0]}


@command()
def curve_info(curve):
    """カーブのスパン・次数・CV座標・長さ。"""
    n = require_node(curve)
    shp = n if cmds.objectType(n, isAType="nurbsCurve") else \
        (cmds.listRelatives(n, shapes=True, fullPath=True, type="nurbsCurve") or [None])[0]
    if not shp:
        raise InvalidParams("NURBSカーブではありません: {}".format(curve))
    cvs = cmds.getAttr(shp + ".cv[*]")
    return {"curve": shp, "degree": cmds.getAttr(shp + ".degree"),
            "spans": cmds.getAttr(shp + ".spans"), "form": cmds.getAttr(shp + ".form"),
            "length": cmds.arclen(shp), "cv_count": len(cvs), "cvs": cvs[:200]}
