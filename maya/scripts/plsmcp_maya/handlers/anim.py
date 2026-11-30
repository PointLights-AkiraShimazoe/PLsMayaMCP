# -*- coding: utf-8 -*-
"""anim: キー設定/取得/削除・タイムレンジ・fps・接線・ベイク。"""
from maya import cmds

from ..registry import command
from ..errors import InvalidParams
from ..util import require_node, require_nodes

_FPS = {24: "film", 25: "pal", 30: "ntsc", 48: "show", 50: "palf", 60: "ntscf", 15: "game"}


@command(mutating=True)
def anim_set_key(node, attributes=None, time=None, value=None):
    """attributes 省略時はキー可能な全属性。value 指定時は単一属性のみ。"""
    n = require_node(node)
    kw = {}
    if time is not None:
        kw["time"] = time
    if value is not None:
        if not attributes or len(attributes) != 1:
            raise InvalidParams("value 指定時は attributes を1つだけ指定してください")
        kw["value"] = value
    if attributes:
        kw["attribute"] = attributes
    count = cmds.setKeyframe(n, **kw)
    return {"node": n, "keys_set": count}


@command()
def anim_get_keys(node, attribute=None, limit=500):
    n = require_node(node)
    curves = cmds.keyframe(n, q=True, name=True, attribute=attribute) if attribute else \
        cmds.keyframe(n, q=True, name=True)
    out = []
    for c in curves or []:
        times = cmds.keyframe(c, q=True, timeChange=True) or []
        vals = cmds.keyframe(c, q=True, valueChange=True) or []
        itt = cmds.keyTangent(c, q=True, inTangentType=True) or []
        ott = cmds.keyTangent(c, q=True, outTangentType=True) or []
        keys = [{"t": t, "v": v, "in": i, "out": o} for t, v, i, o in zip(times, vals, itt, ott)]
        plug = (cmds.listConnections(c + ".output", plugs=True) or [c])[0]
        out.append({"curve": c, "plug": plug, "count": len(keys), "keys": keys[:limit],
                    "truncated": len(keys) > limit})
    return {"node": n, "curves": out}


@command(mutating=True)
def anim_delete_keys(node, attribute=None, start=None, end=None):
    n = require_node(node)
    kw = {}
    if attribute:
        kw["attribute"] = attribute
    if start is not None or end is not None:
        kw["time"] = (start if start is not None else -1e9, end if end is not None else 1e9)
    removed = cmds.cutKey(n, clear=True, **kw)
    return {"node": n, "removed_curves": removed}


@command(mutating=True)
def anim_set_time_range(start=None, end=None, anim_start=None, anim_end=None, fps=None):
    if fps is not None:
        unit = _FPS.get(int(fps), "{}fps".format(int(fps)))
        cmds.currentUnit(time=unit)
    kw = {}
    if start is not None:
        kw["minTime"] = start
    if end is not None:
        kw["maxTime"] = end
    if anim_start is not None:
        kw["animationStartTime"] = anim_start
    if anim_end is not None:
        kw["animationEndTime"] = anim_end
    if kw:
        cmds.playbackOptions(**kw)
    return {"min": cmds.playbackOptions(q=True, min=True), "max": cmds.playbackOptions(q=True, max=True),
            "time_unit": cmds.currentUnit(q=True, time=True)}


@command()
def anim_set_current_time(frame):
    cmds.currentTime(frame, edit=True)
    return {"current": cmds.currentTime(q=True)}


@command(mutating=True)
def anim_set_tangents(node, in_type="auto", out_type="auto", attribute=None, start=None, end=None):
    """type: auto/spline/linear/flat/stepped/clamped/plateau"""
    n = require_node(node)
    kw = {"inTangentType": in_type, "outTangentType": out_type}
    if in_type == "stepped":
        kw.pop("inTangentType")
    if attribute:
        kw["attribute"] = attribute
    if start is not None and end is not None:
        kw["time"] = (start, end)
    cmds.keyTangent(n, edit=True, **kw)
    return {"node": n, "in": in_type, "out": out_type}


@command(mutating=True)
def anim_bake(nodes, start=None, end=None, attributes=None, simulation=True, sample=1.0):
    ts = require_nodes(nodes)
    s = start if start is not None else cmds.playbackOptions(q=True, min=True)
    e = end if end is not None else cmds.playbackOptions(q=True, max=True)
    kw = {"time": (s, e), "simulation": simulation, "sampleBy": sample, "preserveOutsideKeys": True}
    if attributes:
        kw["attribute"] = attributes
    cmds.bakeResults(ts, **kw)
    return {"nodes": ts, "range": [s, e]}
