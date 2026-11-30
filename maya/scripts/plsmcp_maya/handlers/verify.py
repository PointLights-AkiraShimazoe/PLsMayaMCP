# -*- coding: utf-8 -*-
"""verify: 決定論的な計測とアサーション。

「AIの言う『できました』を信じない」ための層。
viewport_capture(視覚) は曖昧さが残るため、最終判定は数値で行う(blender-ai-mcp の truth layer 相当)。
"""
from maya import cmds

from ..registry import command
from ..errors import InvalidParams
from ..util import require_node, require_nodes


def _bbox(n):
    b = cmds.exactWorldBoundingBox(n)
    mn, mx = b[:3], b[3:]
    return {"min": mn, "max": mx, "size": [mx[i] - mn[i] for i in range(3)],
            "center": [(mx[i] + mn[i]) / 2.0 for i in range(3)]}


@command()
def measure_bbox(nodes):
    return {n: _bbox(n) for n in require_nodes(nodes)}


@command()
def measure_distance(node_a, node_b, mode="pivot"):
    """mode: pivot(回転ピボット間) / bbox_center / bbox_gap(軸ごとの隙間。負値=重なり)"""
    a, b = require_node(node_a), require_node(node_b)
    if mode == "bbox_gap":
        ba, bb = _bbox(a), _bbox(b)
        gap = [max(bb["min"][i] - ba["max"][i], ba["min"][i] - bb["max"][i]) for i in range(3)]
        return {"gap_xyz": gap, "overlapping": all(g < 0 for g in gap)}
    if mode == "bbox_center":
        pa, pb = _bbox(a)["center"], _bbox(b)["center"]
    elif mode == "pivot":
        pa = cmds.xform(a, q=True, rotatePivot=True, worldSpace=True)
        pb = cmds.xform(b, q=True, rotatePivot=True, worldSpace=True)
    else:
        raise InvalidParams("mode は pivot / bbox_center / bbox_gap")
    v = [pb[i] - pa[i] for i in range(3)]
    return {"distance": sum(x * x for x in v) ** 0.5, "vector": v}


def _close(a, b, tol):
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(_close(x, y, tol) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= tol
    return a == b


@command()
def assert_checks(checks):
    """checks の例:
      {"type":"exists","node":"pCube1"}
      {"type":"not_exists","node":"pCube2"}
      {"type":"attr_equals","node":"pCube1","attr":"translateY","value":2,"tol":1e-3}
      {"type":"bbox_size","node":"pCube1","value":[1,2,1],"tol":0.01}
      {"type":"bbox_min_y_gte","node":"pCube1","value":0}      (接地確認)
      {"type":"distance_lte","a":"A","b":"B","value":1.0,"mode":"pivot"}
      {"type":"count","node_type":"mesh","value":3}
      {"type":"parent_is","node":"pCube1","parent":"grp1"}
    """
    results = []
    for c in checks or []:
        t = c.get("type")
        ok, actual, err = False, None, None
        try:
            if t == "exists":
                actual = bool(cmds.ls(c["node"]))
                ok = actual
            elif t == "not_exists":
                actual = bool(cmds.ls(c["node"]))
                ok = not actual
            elif t == "attr_equals":
                v = cmds.getAttr("{}.{}".format(require_node(c["node"]), c["attr"]))
                actual = list(v[0]) if isinstance(v, list) and v and isinstance(v[0], tuple) else v
                ok = _close(actual, c["value"], c.get("tol", 1e-4))
            elif t == "bbox_size":
                actual = _bbox(require_node(c["node"]))["size"]
                ok = _close(actual, c["value"], c.get("tol", 1e-3))
            elif t == "bbox_min_y_gte":
                actual = _bbox(require_node(c["node"]))["min"][1]
                ok = actual >= c["value"] - c.get("tol", 1e-4)
            elif t == "distance_lte":
                actual = measure_distance(c["a"], c["b"], c.get("mode", "pivot"))["distance"]
                ok = actual <= c["value"]
            elif t == "count":
                actual = len(cmds.ls(type=c["node_type"]) or [])
                ok = actual == c["value"]
            elif t == "parent_is":
                p = cmds.listRelatives(require_node(c["node"]), parent=True) or [None]
                actual = p[0]
                ok = (actual or None) == (c.get("parent") or None)
            else:
                err = "未知の check type: {}".format(t)
        except Exception as e:
            err = str(e)
        results.append({"check": c, "pass": bool(ok) and not err, "actual": actual, "error": err})
    failed = [r for r in results if not r["pass"]]
    return {"all_passed": not failed, "passed": len(results) - len(failed), "failed": len(failed),
            "results": results}
