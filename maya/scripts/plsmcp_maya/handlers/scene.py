# -*- coding: utf-8 -*-
"""scene: シーン情報・一覧・階層・ファイルI/O・欠損ファイル・スナップショット差分。"""
import os

from maya import cmds

from ..registry import command
from ..errors import MCPError, InvalidParams
from ..util import paginate, require_node, short

_SNAPSHOTS = {}


# --------------------------------------------------------------------------- 情報
@command()
def scene_info():
    def n(t):
        return len(cmds.ls(type=t) or [])
    return {
        "scene": cmds.file(q=True, sceneName=True) or "(untitled)",
        "modified": cmds.file(q=True, modified=True),
        "counts": {
            "transform": n("transform"), "mesh": n("mesh"), "joint": n("joint"),
            "camera": n("camera"), "light": n("light"), "nurbsCurve": n("nurbsCurve"),
            "shadingEngine": n("shadingEngine"), "skinCluster": n("skinCluster"),
            "blendShape": n("blendShape"), "reference": len(cmds.file(q=True, reference=True) or []),
        },
        "selection": cmds.ls(selection=True)[:100],
        "time": {
            "current": cmds.currentTime(q=True),
            "min": cmds.playbackOptions(q=True, min=True),
            "max": cmds.playbackOptions(q=True, max=True),
            "anim_start": cmds.playbackOptions(q=True, animationStartTime=True),
            "anim_end": cmds.playbackOptions(q=True, animationEndTime=True),
            "unit": cmds.currentUnit(q=True, time=True),
        },
        "linear_unit": cmds.currentUnit(q=True, linear=True),
        "up_axis": cmds.upAxis(q=True, axis=True),
    }


@command()
def scene_list_nodes(node_type=None, pattern="*", dag_only=False, long_names=False, limit=200, offset=0):
    kw = {"long": bool(long_names)}
    if node_type:
        kw["type"] = node_type
    if dag_only:
        kw["dag"] = True
    items = cmds.ls(pattern, **kw) or []
    page = paginate(items, limit, offset)
    page["items"] = [{"name": x, "type": cmds.nodeType(x)} for x in page["items"]]
    return page


@command()
def scene_hierarchy(root=None, depth=3, include_shapes=False, limit=500):
    count = [0]

    def walk(node, d):
        count[0] += 1
        if count[0] > limit:
            return None
        entry = {"name": short(node), "path": node, "type": cmds.nodeType(node)}
        if d < depth:
            kids = cmds.listRelatives(node, children=True, fullPath=True) or []
            if not include_shapes:
                kids = [k for k in kids if not cmds.objectType(k, isAType="shape")]
            children = [c for c in (walk(k, d + 1) for k in kids) if c]
            if children:
                entry["children"] = children
        else:
            n_kids = len(cmds.listRelatives(node, children=True) or [])
            if n_kids:
                entry["children_hidden"] = n_kids
        return entry

    if root:
        roots = [require_node(root)]
    else:
        roots = cmds.ls(assemblies=True, long=True) or []
        roots = [r for r in roots if r not in ("|persp", "|top", "|front", "|side")]
    tree = [t for t in (walk(r, 0) for r in roots) if t]
    return {"tree": tree, "truncated": count[0] > limit}


# --------------------------------------------------------------------------- ファイル
def _guard_unsaved(force):
    if cmds.file(q=True, modified=True) and not force:
        raise MCPError(
            "未保存の変更があります",
            hint="scene_save で保存するか、破棄して良いとユーザーが明示した場合のみ force=true を指定",
        )


@command()
def scene_new(force=False):
    _guard_unsaved(force)
    cmds.file(new=True, force=True)
    return {"scene": "(untitled)"}


@command()
def scene_open(path, force=False):
    if not os.path.exists(path):
        raise InvalidParams("ファイルが存在しません: {}".format(path))
    _guard_unsaved(force)
    cmds.file(path, open=True, force=True)
    return {"scene": cmds.file(q=True, sceneName=True)}


@command()
def scene_save(path=None):
    if path:
        ext = os.path.splitext(path)[1].lower()
        ftype = {".ma": "mayaAscii", ".mb": "mayaBinary"}.get(ext)
        if not ftype:
            raise InvalidParams("保存形式は .ma / .mb のみ", hint="他形式は scene_export を使用")
        cmds.file(rename=path)
        cmds.file(save=True, type=ftype)
    else:
        if not cmds.file(q=True, sceneName=True):
            raise InvalidParams("未命名シーンです", hint="path を指定してください")
        cmds.file(save=True)
    return {"scene": cmds.file(q=True, sceneName=True)}


def _ensure_plugin(name):
    if not cmds.pluginInfo(name, q=True, loaded=True):
        cmds.loadPlugin(name, quiet=True)


@command(mutating=True)
def scene_import(path, namespace=None, group_name=None):
    """拡張子から形式を判定して読み込む。戻り値に新規トップノードを含める。"""
    if not os.path.exists(path):
        raise InvalidParams("ファイルが存在しません: {}".format(path))
    before = set(cmds.ls(assemblies=True, long=True) or [])
    ext = os.path.splitext(path)[1].lower()
    kw = {"i": True, "ignoreVersion": True, "mergeNamespacesOnClash": False}
    if namespace:
        kw["namespace"] = namespace
    if ext == ".fbx":
        _ensure_plugin("fbxmaya")
        cmds.file(path, type="FBX", **kw)
    elif ext == ".obj":
        _ensure_plugin("objExport")
        cmds.file(path, type="OBJ", **kw)
    elif ext == ".abc":
        _ensure_plugin("AbcImport")
        cmds.AbcImport(path, mode="import")
    elif ext in (".usd", ".usda", ".usdc", ".usdz"):
        _ensure_plugin("mayaUsdPlugin")
        cmds.mayaUSDImport(file=path)
    elif ext in (".ma", ".mb"):
        cmds.file(path, **kw)
    else:
        # glTF 等: 対応トランスレータがあれば Maya に判定させる
        try:
            cmds.file(path, **kw)
        except RuntimeError:
            raise MCPError("この形式を読み込めるトランスレータがありません: {}".format(ext),
                           hint="FBX/USD に変換してから読み込むか、対応プラグインを導入してください")
    new = sorted(set(cmds.ls(assemblies=True, long=True) or []) - before)
    if group_name and new:
        grp = cmds.group(new, name=group_name)
        new = [cmds.ls(grp, long=True)[0]]
    return {"imported_roots": new}


@command()
def scene_export(path, nodes=None, overwrite=False):
    """nodes 指定時は選択書き出し、未指定はシーン全体。"""
    if os.path.exists(path) and not overwrite:
        raise MCPError("既にファイルが存在します: {}".format(path), hint="上書きしてよければ overwrite=true")
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    ext = os.path.splitext(path)[1].lower()
    sel = bool(nodes)
    if sel:
        cmds.select(nodes, replace=True)
    if ext == ".fbx":
        _ensure_plugin("fbxmaya")
        cmds.file(path, force=True, type="FBX export", exportSelected=sel, exportAll=not sel, preserveReferences=False)
    elif ext == ".obj":
        _ensure_plugin("objExport")
        cmds.file(path, force=True, type="OBJexport", exportSelected=sel, exportAll=not sel,
                  options="groups=1;ptgroups=1;materials=1;smoothing=1;normals=1")
    elif ext == ".abc":
        _ensure_plugin("AbcExport")
        roots = " ".join("-root {}".format(n) for n in (nodes or []))
        start = cmds.playbackOptions(q=True, min=True)
        end = cmds.playbackOptions(q=True, max=True)
        job = "-frameRange {} {} -uvWrite -worldSpace -dataFormat ogawa {} -file \"{}\"".format(
            start, end, roots, path.replace("\\", "/"))
        cmds.AbcExport(j=job)
    elif ext in (".usd", ".usda", ".usdc"):
        _ensure_plugin("mayaUsdPlugin")
        cmds.mayaUSDExport(file=path, selection=sel)
    elif ext in (".ma", ".mb"):
        t = "mayaAscii" if ext == ".ma" else "mayaBinary"
        cmds.file(path, force=True, type=t, exportSelected=sel, exportAll=not sel)
    else:
        raise InvalidParams("未対応の書き出し形式: {}".format(ext), hint=".fbx .obj .abc .usd .ma .mb")
    return {"path": path, "exists": os.path.exists(path)}


@command()
def scene_missing_files():
    """テクスチャ/リファレンス/キャッシュ等のリンク切れを一覧化(公式Blender MCPのfile analysis相当)。"""
    missing = []

    def chk(node, attr, kind):
        try:
            p = cmds.getAttr("{}.{}".format(node, attr))
        except Exception:
            return
        if p and "<udim>" not in p.lower() and not os.path.exists(os.path.expandvars(p)):
            missing.append({"node": node, "attr": attr, "kind": kind, "path": p})

    for n in cmds.ls(type="file") or []:
        chk(n, "fileTextureName", "texture")
    for n in cmds.ls(type="audio") or []:
        chk(n, "filename", "audio")
    for n in cmds.ls(type="gpuCache") or []:
        chk(n, "cacheFileName", "gpuCache")
    for n in cmds.ls(type="AlembicNode") or []:
        chk(n, "abc_File", "alembic")
    for n in cmds.ls(type="aiImage") or []:
        chk(n, "filename", "aiImage")
    for ref in cmds.file(q=True, reference=True) or []:
        path = cmds.referenceQuery(ref, filename=True, withoutCopyNumber=True)
        if not os.path.exists(os.path.expandvars(path)):
            missing.append({"node": ref, "attr": None, "kind": "reference", "path": path})
    return {"missing": missing, "count": len(missing)}


# --------------------------------------------------------------------------- スナップショット
_SNAP_ATTRS = ("translate", "rotate", "scale", "visibility")


def _capture():
    data = {}
    for t in cmds.ls(type="transform", long=True) or []:
        if t in ("|persp", "|top", "|front", "|side"):
            continue
        rec = {"type": cmds.nodeType(t), "parent": (cmds.listRelatives(t, parent=True, fullPath=True) or [None])[0]}
        for a in _SNAP_ATTRS:
            try:
                v = cmds.getAttr("{}.{}".format(t, a))
                rec[a] = [round(x, 5) for x in v[0]] if isinstance(v, list) else v
            except Exception:
                pass
        shapes = cmds.listRelatives(t, shapes=True, fullPath=True, type="mesh") or []
        if shapes:
            ev = cmds.polyEvaluate(shapes[0], vertex=True, face=True)
            if isinstance(ev, dict):
                rec["verts"] = ev.get("vertex")
                rec["faces"] = ev.get("face")
        data[t] = rec
    return data


@command()
def scene_snapshot(name="default"):
    """変更前の状態を保存。操作後に scene_compare_snapshot で差分を検証する。"""
    _SNAPSHOTS[name] = _capture()
    return {"name": name, "nodes": len(_SNAPSHOTS[name])}


@command()
def scene_compare_snapshot(name="default", limit=200):
    if name not in _SNAPSHOTS:
        raise InvalidParams("スナップショットがありません: {}".format(name), hint="先に scene_snapshot を実行")
    a, b = _SNAPSHOTS[name], _capture()
    added = sorted(set(b) - set(a))
    removed = sorted(set(a) - set(b))
    changed = []
    for k in sorted(set(a) & set(b)):
        diff = {f: {"before": a[k].get(f), "after": b[k].get(f)}
                for f in set(a[k]) | set(b[k]) if a[k].get(f) != b[k].get(f)}
        if diff:
            changed.append({"node": k, "diff": diff})
    return {"added": added[:limit], "removed": removed[:limit], "changed": changed[:limit],
            "summary": {"added": len(added), "removed": len(removed), "changed": len(changed)}}
