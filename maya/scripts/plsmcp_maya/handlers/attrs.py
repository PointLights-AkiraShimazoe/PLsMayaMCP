# -*- coding: utf-8 -*-
"""attrs: 属性の一覧・取得・設定・追加・接続。"""
import fnmatch

from maya import cmds

from ..registry import command
from ..errors import InvalidParams
from ..util import require_node, paginate


def _plug(node, attr):
    n = require_node(node)
    if not cmds.attributeQuery(attr.split("[")[0].split(".")[0], node=n, exists=True):
        cands = [a for a in (cmds.listAttr(n) or []) if attr.lower() in a.lower()][:10]
        raise InvalidParams("属性がありません: {}.{}".format(n, attr),
                            hint="候補: {}  (attr_list で一覧取得可)".format(cands))
    return "{}.{}".format(n, attr)


@command()
def attr_list(node, keyable_only=True, user_defined=False, pattern=None, with_values=True, limit=200, offset=0):
    n = require_node(node)
    kw = {}
    if keyable_only:
        kw["keyable"] = True
    if user_defined:
        kw["userDefined"] = True
    names = cmds.listAttr(n, **kw) or []
    if pattern:
        names = [a for a in names if fnmatch.fnmatch(a, pattern)]
    page = paginate(names, limit, offset)
    items = []
    for a in page["items"]:
        rec = {"name": a}
        try:
            rec["type"] = cmds.getAttr("{}.{}".format(n, a), type=True)
            if with_values:
                rec["value"] = cmds.getAttr("{}.{}".format(n, a))
        except Exception:
            pass
        items.append(rec)
    page["items"] = items
    return page


@command()
def attr_get(node, attr):
    p = _plug(node, attr)
    t = cmds.getAttr(p, type=True)
    v = cmds.getAttr(p)
    if isinstance(v, list) and len(v) == 1 and isinstance(v[0], tuple):
        v = list(v[0])
    rec = {"plug": p, "type": t, "value": v, "locked": cmds.getAttr(p, lock=True)}
    if t == "enum":
        rec["enum_names"] = (cmds.attributeQuery(attr, node=p.split(".")[0], listEnum=True) or [""])[0].split(":")
    src = cmds.listConnections(p, source=True, destination=False, plugs=True) or []
    if src:
        rec["driven_by"] = src[0]
    return rec


@command(mutating=True)
def attr_set(node, attr, value, unlock=False):
    """value 型は属性型に合わせて自動変換(double3=[x,y,z], string, enum名, matrix16要素)。"""
    p = _plug(node, attr)
    if cmds.getAttr(p, lock=True):
        if not unlock:
            raise InvalidParams("属性がロックされています: {}".format(p), hint="unlock=true で解除して設定")
        cmds.setAttr(p, lock=False)
    if cmds.listConnections(p, source=True, destination=False):
        raise InvalidParams("入力接続がある属性は setAttr できません: {}".format(p),
                            hint="attr_disconnect で切るか、キーなら anim_set_key を使ってください")
    t = cmds.getAttr(p, type=True)
    if t in ("string",):
        cmds.setAttr(p, str(value), type="string")
    elif t == "enum" and isinstance(value, str):
        names = (cmds.attributeQuery(attr, node=p.split(".")[0], listEnum=True) or [""])[0].split(":")
        names = [x.split("=")[0] for x in names]
        if value not in names:
            raise InvalidParams("enum 値が不正: {}".format(value), hint="選択肢: {}".format(names))
        cmds.setAttr(p, names.index(value))
    elif t == "matrix":
        cmds.setAttr(p, *value, type="matrix")
    elif isinstance(value, (list, tuple)):
        if t in ("double3", "float3", "double2", "float2", "long3", "long2", "short3", "short2"):
            cmds.setAttr(p, *value, type=t)
        else:
            cmds.setAttr(p, *value)
    else:
        cmds.setAttr(p, value)
    return attr_get(node, attr)


@command(mutating=True)
def attr_add(node, name, attr_type="double", default=None, min_value=None, max_value=None,
             keyable=True, enum_names=None):
    """attr_type: double/float/long/bool/enum/string/double3/float3/message/matrix"""
    n = require_node(node)
    if cmds.attributeQuery(name, node=n, exists=True):
        raise InvalidParams("既に存在します: {}.{}".format(n, name))
    kw = {"longName": name, "keyable": keyable}
    if attr_type in ("string", "double3", "float3", "matrix"):
        kw["dataType" if attr_type in ("string", "matrix") else "attributeType"] = attr_type
    else:
        kw["attributeType"] = attr_type
    if min_value is not None:
        kw["minValue"] = min_value
    if max_value is not None:
        kw["maxValue"] = max_value
    if default is not None and attr_type not in ("string", "double3", "float3", "matrix"):
        kw["defaultValue"] = default
    if attr_type == "enum":
        kw["enumName"] = ":".join(enum_names or ["off", "on"])
    if attr_type in ("double3", "float3"):
        kw.pop("keyable")
        cmds.addAttr(n, **kw)
        base = attr_type[:-1]
        for ax in "XYZ":
            cmds.addAttr(n, longName=name + ax, attributeType=base, parent=name, keyable=keyable)
    else:
        cmds.addAttr(n, **kw)
    if attr_type == "string" and default is not None:
        cmds.setAttr("{}.{}".format(n, name), default, type="string")
    return {"plug": "{}.{}".format(n, name)}


@command(mutating=True)
def attr_connect(source, destination, force=False):
    """source / destination は 'node.attr' 形式。"""
    for plug in (source, destination):
        if "." not in plug:
            raise InvalidParams("'node.attr' 形式で指定してください: {}".format(plug))
        _plug(*plug.split(".", 1))
    cmds.connectAttr(source, destination, force=force)
    return {"connected": [source, destination]}


@command(mutating=True)
def attr_disconnect(source, destination):
    cmds.disconnectAttr(source, destination)
    return {"disconnected": [source, destination]}


@command()
def attr_connections(node, attr=None, direction="both", limit=200):
    n = require_node(node)
    target = "{}.{}".format(n, attr) if attr else n
    kw = {"plugs": True, "connections": True}
    if direction == "in":
        kw.update(source=True, destination=False)
    elif direction == "out":
        kw.update(source=False, destination=True)
    flat = cmds.listConnections(target, **kw) or []
    pairs = [{"this": flat[i], "other": flat[i + 1]} for i in range(0, len(flat) - 1, 2)]
    return paginate(pairs, limit)
