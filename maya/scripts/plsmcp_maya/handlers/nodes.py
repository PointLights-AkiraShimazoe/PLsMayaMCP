# -*- coding: utf-8 -*-
"""nodes: 作成・削除・複製・リネーム・親子付け・トランスフォーム・選択。"""
from maya import cmds

from ..registry import command
from ..errors import InvalidParams
from ..util import require_node, require_nodes, vec3

_PRIMS = {
    "cube": cmds.polyCube, "sphere": cmds.polySphere, "cylinder": cmds.polyCylinder,
    "plane": cmds.polyPlane, "cone": cmds.polyCone, "torus": cmds.polyTorus,
    "pipe": cmds.polyPipe, "prism": cmds.polyPrism,
}
_LIGHTS = ("directionalLight", "pointLight", "spotLight", "areaLight", "ambientLight", "volumeLight")


def _apply_xform(node, translate=None, rotate=None, scale=None, space="world", relative=False):
    ws = space == "world"
    if translate is not None:
        cmds.xform(node, translation=vec3(translate, "translate"), worldSpace=ws, objectSpace=not ws, relative=relative)
    if rotate is not None:
        cmds.xform(node, rotation=vec3(rotate, "rotate"), worldSpace=ws, objectSpace=not ws, relative=relative)
    if scale is not None:
        cmds.xform(node, scale=vec3(scale, "scale"), relative=relative)


@command(mutating=True)
def node_create(kind, name=None, parent=None, translate=None, rotate=None, scale=None, options=None):
    """kind: cube/sphere/cylinder/plane/cone/torus/pipe/prism/locator/joint/camera/group/
    nurbsCircle/各種Light/aiSkyDomeLight/aiAreaLight/任意のノードタイプ。options は作成コマンドへ渡す。"""
    options = dict(options or {})
    shape = None
    if kind in _PRIMS:
        res = _PRIMS[kind](name=name or "p{}1".format(kind.capitalize()), constructionHistory=True, **options)
        node = res[0]
        shape = (cmds.listRelatives(node, shapes=True) or [None])[0]
    elif kind == "locator":
        node = cmds.spaceLocator(name=name or "locator1", **options)[0]
    elif kind == "joint":
        cmds.select(clear=True)
        node = cmds.joint(name=name or "joint1", **options)
    elif kind == "camera":
        node, shape = cmds.camera(**options)
        if name:
            node = cmds.rename(node, name)
    elif kind == "group":
        node = cmds.group(empty=True, name=name or "group1")
    elif kind == "nurbsCircle":
        node = cmds.circle(name=name or "nurbsCircle1", normal=(0, 1, 0), **options)[0]
    elif kind in _LIGHTS:
        shape = getattr(cmds, kind)(**options)
        node = cmds.listRelatives(shape, parent=True)[0]
        if name:
            node = cmds.rename(node, name)
    elif kind in (cmds.allNodeTypes() or []):
        if kind.startswith("ai") and not cmds.pluginInfo("mtoa", q=True, loaded=True):
            raise InvalidParams("Arnold(mtoa) が未ロードです", hint="maya_load_plugin で mtoa をロード")
        kw = {"name": name} if name else {}
        if kind.startswith("ai") and "Light" in kind:
            node = cmds.shadingNode(kind, asLight=True, **kw)
        else:
            node = cmds.createNode(kind, **kw)
        if cmds.objectType(node, isAType="shape"):
            shape = node
            node = cmds.listRelatives(node, parent=True)[0]
    else:
        raise InvalidParams("未知の kind: {}".format(kind),
                            hint="primitive: {} / locator, joint, camera, group, nurbsCircle, {} / または実在ノードタイプ".format(
                                list(_PRIMS), list(_LIGHTS)))
    if parent:
        node = cmds.parent(node, require_node(parent))[0]
    if cmds.objectType(node, isAType="transform"):
        _apply_xform(node, translate, rotate, scale)
    full = cmds.ls(node, long=True)[0]
    return {"node": full, "shape": shape, "type": cmds.nodeType(full)}


@command(mutating=True)
def node_delete(nodes):
    targets = require_nodes(nodes)
    cmds.delete(targets)
    return {"deleted": targets}


@command(mutating=True)
def node_duplicate(node, name=None, instance=False, upstream_graph=False, count=1):
    src = require_node(node)
    out = []
    for i in range(max(1, int(count))):
        kw = {"returnRootsOnly": True}
        if instance:
            res = cmds.instance(src)
        else:
            res = cmds.duplicate(src, upstreamNodes=upstream_graph, **kw)
        n = res[0]
        if name:
            n = cmds.rename(n, name if count == 1 else "{}{}".format(name, i + 1))
        out.append(cmds.ls(n, long=True)[0])
    return {"created": out}


@command(mutating=True)
def node_rename(node, new_name):
    n = cmds.rename(require_node(node), new_name)
    return {"node": cmds.ls(n, long=True)[0]}


@command(mutating=True)
def node_parent(nodes, parent=None, keep_world_transform=True):
    targets = require_nodes(nodes)
    if parent:
        res = cmds.parent(targets, require_node(parent), relative=not keep_world_transform)
    else:
        res = cmds.parent(targets, world=True, relative=not keep_world_transform)
    return {"nodes": cmds.ls(res, long=True)}


@command()
def node_get_transform(node, space="world"):
    n = require_node(node)
    ws = space == "world"
    return {
        "node": n,
        "translate": cmds.xform(n, q=True, translation=True, worldSpace=ws),
        "rotate": cmds.xform(n, q=True, rotation=True, worldSpace=ws),
        "scale": cmds.xform(n, q=True, scale=True, relative=True),
        "rotate_order": cmds.getAttr(n + ".rotateOrder"),
        "pivot": cmds.xform(n, q=True, rotatePivot=True, worldSpace=True),
        "matrix": cmds.xform(n, q=True, matrix=True, worldSpace=ws),
    }


@command(mutating=True)
def node_set_transform(node, translate=None, rotate=None, scale=None, space="world", relative=False):
    n = require_node(node)
    _apply_xform(n, translate, rotate, scale, space, relative)
    return node_get_transform(n, space)


@command(mutating=True)
def node_freeze_transform(nodes, translate=True, rotate=True, scale=True):
    targets = require_nodes(nodes)
    cmds.makeIdentity(targets, apply=True, translate=translate, rotate=rotate, scale=scale, normal=0)
    return {"nodes": targets}


@command(mutating=True)
def node_center_pivot(nodes):
    targets = require_nodes(nodes)
    cmds.xform(targets, centerPivots=True)
    return {"nodes": targets}


@command()
def node_info(node):
    n = require_node(node)
    info = {
        "node": n, "type": cmds.nodeType(n),
        "inherits": cmds.nodeType(n, inherited=True),
        "parent": (cmds.listRelatives(n, parent=True, fullPath=True) or [None])[0],
        "children": (cmds.listRelatives(n, children=True, fullPath=True) or [])[:100],
        "shapes": cmds.listRelatives(n, shapes=True, fullPath=True) or [],
        "history": (cmds.listHistory(n, pruneDagObjects=True) or [])[:50],
        "user_attrs": cmds.listAttr(n, userDefined=True) or [],
        "locked": cmds.lockNode(n, q=True, lock=True)[0],
        "referenced": cmds.referenceQuery(n, isNodeReferenced=True),
    }
    if cmds.objectType(n, isAType="dagNode"):
        info["bbox"] = cmds.exactWorldBoundingBox(n)
    return info


# --------------------------------------------------------------------------- selection
@command()
def selection_get(long_names=False, include_components=True):
    sel = cmds.ls(selection=True, long=long_names, flatten=False) or []
    if not include_components:
        sel = [s for s in sel if "." not in s]
    return {"selection": sel[:1000], "count": len(sel)}


@command()
def selection_set(items=None, add=False, clear=False):
    """items はノード名またはコンポーネント(pCube1.f[0:3] 等)。"""
    if clear or not items:
        cmds.select(clear=True)
    else:
        cmds.select(items, add=add, replace=not add)
    return {"selection": cmds.ls(selection=True)[:1000]}
