"""インメモリの超簡易 cmds。テストで使う範囲のみ実装。"""
import copy

S = {"nodes": {}, "counter": 0, "undo": [], "chunk": None, "modified": False, "sel": []}


def reset():
    S.update({"nodes": {}, "counter": 0, "undo": [], "chunk": None, "modified": False, "sel": []})


def _full(n):
    if n.startswith("|"):
        return n if n in S["nodes"] else None
    for k in S["nodes"]:
        if k.split("|")[-1] == n:
            return k
    return None


def _new(name, ntype, parent=None):
    base = name
    i = 1
    while _full(name):
        i += 1
        name = "{}{}".format(base.rstrip("0123456789"), i)
    path = (parent or "") + "|" + name
    S["nodes"][path] = {"type": ntype, "attrs": {"translate": [0.0, 0.0, 0.0], "rotate": [0.0, 0.0, 0.0],
                                                 "scale": [1.0, 1.0, 1.0], "visibility": True,
                                                 "rotateOrder": 0}}
    S["modified"] = True
    return path


# ---------------------------------------------------------------- undo
def undoInfo(q=False, openChunk=False, closeChunk=False, chunkName=None, undoName=False, redoName=False,
             state=False, length=False):
    if openChunk:
        S["chunk"] = (chunkName, copy.deepcopy(S["nodes"]))
    elif closeChunk:
        name, snap = S["chunk"]
        S["undo"].append((name, snap))
        S["chunk"] = None
    elif q and undoName:
        return S["undo"][-1][0] if S["undo"] else ""
    elif q and redoName:
        return ""
    elif q and state:
        return True
    elif q and length:
        return len(S["undo"])


def undo():
    name, snap = S["undo"].pop()
    S["nodes"] = snap


# ---------------------------------------------------------------- scene query
def about(version=False, apiVersion=False, batch=False):
    return "2027" if version else (20270000 if apiVersion else False)


def file(*a, q=False, sceneName=False, modified=False, reference=False, **k):
    if q and sceneName:
        return ""
    if q and modified:
        return S["modified"]
    if q and reference:
        return []
    if k.get("new"):
        reset()


def currentUnit(q=False, linear=False, angle=False, time=None):
    return "cm" if linear else ("deg" if angle else "film")


def upAxis(q=False, axis=False):
    return "y"


def getAttr(plug, type=False, lock=False):
    node, attr = plug.split(".", 1)
    f = _full(node)
    if f is None:
        raise RuntimeError("No object matches name: " + plug)
    if lock:
        return False
    if attr == "currentRenderer":
        return "arnold"
    base = {"translateX": ("translate", 0), "translateY": ("translate", 1), "translateZ": ("translate", 2)}
    if attr in base:
        a, i = base[attr]
        return "double" if type else S["nodes"][f]["attrs"][a][i]
    v = S["nodes"][f]["attrs"][attr]
    if type:
        return "double3" if isinstance(v, list) else ("enum" if attr == "rotateOrder" else "bool")
    return [tuple(v)] if isinstance(v, list) else v


def pluginInfo(*a, q=False, listPlugins=False, loaded=False):
    return [] if listPlugins else True


def ls(*args, long=False, type=None, selection=False, assemblies=False, dag=False, **k):
    if selection:
        return list(S["sel"])
    names = list(S["nodes"])
    if assemblies:
        names = [n for n in names if n.count("|") == 1]
    if type:
        types = type if isinstance(type, list) else [type]
        names = [n for n in names if S["nodes"][n]["type"] in types
                 or ("transform" in types and S["nodes"][n]["type"] in ("transform", "joint"))]
    if args:
        pats = args[0] if isinstance(args[0], (list, tuple)) else [args[0]]
        if pats != ["*"]:
            names = [f for f in (_full(p) for p in pats) if f]
    return names if long else [n.split("|")[-1] for n in names]


def nodeType(n, inherited=False, **k):
    t = S["nodes"][_full(n)]["type"]
    return [t] if inherited else t


def objectType(n, isAType=None):
    t = S["nodes"][_full(n)]["type"]
    if isAType == "shape":
        return t in ("mesh",)
    if isAType == "transform":
        return t in ("transform", "joint")
    if isAType == "dagNode":
        return True
    return t == isAType


def listRelatives(n, shapes=False, parent=False, children=False, fullPath=False, type=None, **k):
    f = _full(n)
    if parent:
        p = f.rsplit("|", 1)[0]
        return [p] if p else None
    kids = [k2 for k2 in S["nodes"] if k2.rsplit("|", 1)[0] == f]
    if shapes:
        kids = [c for c in kids if S["nodes"][c]["type"] == "mesh"]
    if type:
        kids = [c for c in kids if S["nodes"][c]["type"] == type]
    if not fullPath:
        kids = [c.split("|")[-1] for c in kids]
    return kids or None


# ---------------------------------------------------------------- create / edit
def polyCube(name="pCube1", constructionHistory=True, **k):
    t = _new(name, "transform")
    _new(t.split("|")[-1] + "Shape", "mesh", parent=t)
    return [t.split("|")[-1], "polyCube1"]


def parent(node, p=None, world=False, relative=False):
    f = _full(node) if isinstance(node, str) else _full(node[0])
    pf = _full(p) if p else None
    if p and not pf:
        raise RuntimeError("No object matches name: " + p)
    newp = (pf or "") + "|" + f.split("|")[-1]
    for k in list(S["nodes"]):
        if k == f or k.startswith(f + "|"):
            S["nodes"][newp + k[len(f):]] = S["nodes"].pop(k)
    return [newp.split("|")[-1]]


def xform(node, q=False, translation=None, rotation=None, scale=None, worldSpace=False, objectSpace=False,
          relative=False, rotatePivot=False, matrix=False, **k):
    f = _full(node)
    a = S["nodes"][f]["attrs"]
    if q:
        if translation or rotatePivot:
            return list(a["translate"])
        if rotation:
            return list(a["rotate"])
        if scale:
            return list(a["scale"])
        if matrix:
            return [1.0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0] + a["translate"] + [1.0]
        return None
    if translation is not None:
        a["translate"] = list(translation)
    if rotation is not None:
        a["rotate"] = list(rotation)
    if scale is not None:
        a["scale"] = list(scale)


def exactWorldBoundingBox(n):
    t = S["nodes"][_full(n)]["attrs"]["translate"]
    s = S["nodes"][_full(n)]["attrs"]["scale"]
    return [t[i] - s[i] / 2 for i in range(3)] + [t[i] + s[i] / 2 for i in range(3)]


def polyEvaluate(n, **k):
    return {"vertex": 8, "face": 6}


def delete(nodes, **k):
    for n in nodes if isinstance(nodes, list) else [nodes]:
        f = _full(n)
        for kk in list(S["nodes"]):
            if kk == f or kk.startswith(f + "|"):
                del S["nodes"][kk]


def __getattr__(name):
    def _nyi(*a, **k):
        raise NotImplementedError("fake cmds: " + name)
    _nyi.__name__ = name
    return _nyi
