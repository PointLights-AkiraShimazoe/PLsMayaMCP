# -*- coding: utf-8 -*-
"""mesh: 情報(トポロジ健全性)・押し出し・ベベル・スムース・結合・分離・ブーリアン・ミラー・リダクション・UV。"""
from maya import cmds

from ..registry import command
from ..errors import InvalidParams
from ..util import require_node


def _mesh_transform(name):
    n = require_node(name)
    if cmds.objectType(n, isAType="mesh"):
        n = cmds.listRelatives(n, parent=True, fullPath=True)[0]
    if not cmds.listRelatives(n, shapes=True, type="mesh"):
        raise InvalidParams("メッシュではありません: {}".format(name))
    return n


@command()
def mesh_info(mesh):
    """頂点数等に加え、non-manifold / lamina / UV有無を返す(AI生成モデルの検品用)。"""
    t = _mesh_transform(mesh)
    ev = cmds.polyEvaluate(t, vertex=True, edge=True, face=True, triangle=True, uvcoord=True)
    nm_e = cmds.polyInfo(t, nonManifoldEdges=True) or []
    nm_v = cmds.polyInfo(t, nonManifoldVertices=True) or []
    lamina = cmds.polyInfo(t, laminaFaces=True) or []
    return {
        "mesh": t,
        "counts": ev,
        "uv_sets": cmds.polyUVSet(t, q=True, allUVSets=True) or [],
        "bbox": cmds.exactWorldBoundingBox(t),
        "has_history": len(cmds.listHistory(t, pruneDagObjects=True) or []) > 0,
        "non_manifold_edges": len(nm_e),
        "non_manifold_vertices": len(nm_v),
        "lamina_faces": len(lamina),
    }


@command(mutating=True)
def mesh_extrude(components, local_translate_z=0.1, divisions=1, keep_faces_together=True):
    """components 例: ['pCube1.f[1]', 'pCube1.f[3:4]']"""
    node = cmds.polyExtrudeFacet(components, localTranslateZ=local_translate_z, divisions=divisions,
                                 keepFacesTogether=keep_faces_together)
    return {"node": node[0]}


@command(mutating=True)
def mesh_bevel(targets, fraction=0.2, segments=1, chamfer=True):
    """targets はメッシュ名またはエッジ成分(pCube1.e[0:3])。"""
    node = cmds.polyBevel3(targets, fraction=fraction, segments=segments, chamfer=chamfer,
                           offsetAsFraction=True, autoFit=True)
    return {"node": node[0]}


@command(mutating=True)
def mesh_smooth(mesh, divisions=1):
    node = cmds.polySmooth(_mesh_transform(mesh), divisions=divisions)
    return {"node": node[0]}


@command(mutating=True)
def mesh_combine(meshes, name=None, merge_uv_sets=True):
    ts = [_mesh_transform(m) for m in meshes]
    if len(ts) < 2:
        raise InvalidParams("2つ以上のメッシュが必要です")
    res = cmds.polyUnite(ts, mergeUVSets=merge_uv_sets, name=name or "combined1")
    return {"mesh": cmds.ls(res[0], long=True)[0]}


@command(mutating=True)
def mesh_separate(mesh):
    res = cmds.polySeparate(_mesh_transform(mesh))
    parts = [r for r in res if cmds.objectType(r, isAType="transform")]
    return {"parts": cmds.ls(parts, long=True)}


@command(mutating=True)
def mesh_boolean(mesh_a, mesh_b, operation="difference", name=None):
    op = {"union": 1, "difference": 2, "intersection": 3}.get(operation)
    if not op:
        raise InvalidParams("operation は union / difference / intersection")
    res = cmds.polyCBoolOp(_mesh_transform(mesh_a), _mesh_transform(mesh_b), operation=op,
                           name=name or "boolean1")
    return {"mesh": cmds.ls(res[0], long=True)[0]}


@command(mutating=True)
def mesh_mirror(mesh, axis="x", direction="negative", merge=True):
    ax = {"x": 0, "y": 1, "z": 2}[axis.lower()]
    dirv = 0 if direction == "negative" else 1
    node = cmds.polyMirrorFace(_mesh_transform(mesh), axis=ax, axisDirection=dirv,
                               mergeMode=1 if merge else 0, worldSpace=True)
    return {"node": node[0]}


@command(mutating=True)
def mesh_reduce(mesh, percentage=50.0, keep_border=True, keep_uv_border=True):
    """AI生成/スキャンモデルの軽量化用。"""
    t = _mesh_transform(mesh)
    before = cmds.polyEvaluate(t, face=True)
    cmds.polyReduce(t, percentage=percentage, keepBorder=keep_border, keepMapBorder=keep_uv_border,
                    version=1, termination=0)
    return {"mesh": t, "faces_before": before, "faces_after": cmds.polyEvaluate(t, face=True)}


@command(mutating=True)
def mesh_cleanup(meshes, merge_distance=0.0001, delete_history=True, conform_normals=True):
    ts = [_mesh_transform(m) for m in meshes]
    for t in ts:
        if merge_distance and merge_distance > 0:
            cmds.polyMergeVertex(t, distance=merge_distance)
        if conform_normals:
            cmds.polyNormal(t, normalMode=2, userNormalMode=0)
    if delete_history:
        cmds.delete(ts, constructionHistory=True)
    return {"meshes": ts, "info": [mesh_info(t) for t in ts]}


@command(mutating=True)
def mesh_auto_uv(mesh, method="automatic", planes=6, unfold=True, layout=True):
    """method: automatic / planar / camera"""
    t = _mesh_transform(mesh)
    faces = "{}.f[*]".format(t)
    if method == "automatic":
        cmds.polyAutoProjection(faces, planes=planes, layoutMethod=1, percentageSpace=0.2)
    elif method == "planar":
        cmds.polyPlanarProjection(faces, projectionHorizontalSweep=0, mapDirection="bestPlane")
    elif method == "camera":
        cmds.polyProjection(faces, type="Planar", mapDirection="c")
    else:
        raise InvalidParams("method は automatic / planar / camera")
    if unfold:
        try:
            cmds.u3dUnfold(faces, iterations=1, pack=0, borderintersection=1, triangleflip=1)
        except Exception:
            cmds.unfold(faces, iterations=5000)
    if layout:
        try:
            cmds.u3dLayout(faces, resolution=1024, preScaleMode=1, shellSpacing=0.005)
        except Exception:
            cmds.polyMultiLayoutUV(faces, layoutMethod=1, scale=1, percentageSpace=0.5)
    return {"mesh": t, "uv_sets": cmds.polyUVSet(t, q=True, allUVSets=True)}
