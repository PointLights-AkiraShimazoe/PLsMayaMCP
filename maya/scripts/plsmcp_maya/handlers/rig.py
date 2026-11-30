# -*- coding: utf-8 -*-
"""rig: ジョイントチェーン・IK・コンストレイント・スキン・デフォーマ。"""
from maya import cmds

from ..registry import command
from ..errors import InvalidParams
from ..util import require_node, require_nodes, vec3


@command(mutating=True)
def rig_create_joint_chain(positions, prefix="jnt", parent=None, orient="xyz", secondary_axis="yup"):
    """positions: [[x,y,z], ...] ワールド座標。先頭から順に親子。"""
    if not positions or len(positions) < 1:
        raise InvalidParams("positions が空です")
    cmds.select(clear=True)
    if parent:
        cmds.select(require_node(parent))
    joints = []
    for i, p in enumerate(positions):
        j = cmds.joint(position=vec3(p, "position"), name="{}_{:02d}".format(prefix, i + 1))
        joints.append(j)
    if len(joints) > 1:
        cmds.joint(joints[0], edit=True, orientJoint=orient, secondaryAxisOrient=secondary_axis,
                   children=True, zeroScaleOrient=True)
        cmds.setAttr(joints[-1] + ".jointOrient", 0, 0, 0)
    cmds.select(clear=True)
    return {"joints": cmds.ls(joints, long=True)}


@command(mutating=True)
def rig_ik_handle(start_joint, end_joint, solver="ikRPsolver", name=None, curve=None):
    """solver: ikRPsolver / ikSCsolver / ikSplineSolver"""
    kw = {"startJoint": require_node(start_joint, "joint"), "endEffector": require_node(end_joint, "joint"),
          "solver": solver}
    if name:
        kw["name"] = name
    if solver == "ikSplineSolver":
        if curve:
            kw.update(curve=require_node(curve), createCurve=False)
        else:
            kw["createCurve"] = True
    res = cmds.ikHandle(**kw)
    return {"handle": res[0], "effector": res[1], "curve": res[2] if len(res) > 2 else None}


@command(mutating=True)
def rig_constraint(kind, drivers, driven, maintain_offset=True, aim_vector=None, up_vector=None,
                   world_up_type=None, world_up_object=None, skip_translate=None, skip_rotate=None):
    """kind: parent/point/orient/scale/aim/poleVector"""
    fn = {"parent": cmds.parentConstraint, "point": cmds.pointConstraint, "orient": cmds.orientConstraint,
          "scale": cmds.scaleConstraint, "aim": cmds.aimConstraint, "poleVector": cmds.poleVectorConstraint}.get(kind)
    if not fn:
        raise InvalidParams("kind は parent/point/orient/scale/aim/poleVector")
    drv = require_nodes(drivers)
    tgt = require_node(driven)
    kw = {}
    if kind != "poleVector":
        kw["maintainOffset"] = maintain_offset
    if kind == "aim":
        if aim_vector:
            kw["aimVector"] = vec3(aim_vector)
        if up_vector:
            kw["upVector"] = vec3(up_vector)
        if world_up_type:
            kw["worldUpType"] = world_up_type
        if world_up_object:
            kw["worldUpObject"] = require_node(world_up_object)
    if skip_translate and kind in ("parent", "point"):
        kw["skipTranslate"] = skip_translate
    if skip_rotate and kind in ("parent", "orient"):
        kw["skipRotate"] = skip_rotate
    res = fn(drv + [tgt], **kw)
    return {"constraint": res[0]}


@command(mutating=True)
def rig_skin_bind(joints, mesh, max_influences=4, bind_method="closest_distance", skin_method="linear",
                  normalize=True, name=None):
    """bind_method: closest_distance / closest_hierarchy / heat_map / geodesic_voxel"""
    bm = {"closest_distance": 0, "closest_hierarchy": 1, "heat_map": 2, "geodesic_voxel": 3}.get(bind_method)
    sm = {"linear": 0, "dual_quaternion": 1, "blend": 2}.get(skin_method)
    if bm is None or sm is None:
        raise InvalidParams("bind_method / skin_method が不正です")
    js = require_nodes(joints)
    m = require_node(mesh)
    kw = {"toSelectedBones": True, "maximumInfluences": max_influences, "bindMethod": bm,
          "skinMethod": sm, "normalizeWeights": 1 if normalize else 0, "obeyMaxInfluences": True}
    if name:
        kw["name"] = name
    if bm == 3:
        res = cmds.skinCluster(js + [m], bindMethod=0, toSelectedBones=True, maximumInfluences=max_influences)
        cmds.geomBind(res[0], bindMethod=3, maxInfluences=max_influences, falloff=0.2, geodesicVoxelParams=(256, 1))
    else:
        res = cmds.skinCluster(js + [m], **kw)
    return {"skin_cluster": res[0]}


def _skin_of(mesh):
    m = require_node(mesh)
    sc = cmds.ls(cmds.listHistory(m, pruneDagObjects=True) or [], type="skinCluster")
    if not sc:
        raise InvalidParams("skinCluster がありません: {}".format(mesh), hint="rig_skin_bind でバインド")
    return m, sc[0]


@command()
def rig_skin_info(mesh, sample_vertices=None):
    """sample_vertices: [0, 10, 25] のように頂点IDを指定するとウェイトを返す。"""
    m, sc = _skin_of(mesh)
    infl = cmds.skinCluster(sc, q=True, influence=True) or []
    info = {"skin_cluster": sc, "influences": infl, "influence_count": len(infl),
            "max_influences": cmds.getAttr(sc + ".maxInfluences"),
            "skinning_method": cmds.getAttr(sc + ".skinningMethod")}
    if sample_vertices:
        w = {}
        for vid in sample_vertices[:200]:
            vtx = "{}.vtx[{}]".format(m, int(vid))
            vals = cmds.skinPercent(sc, vtx, q=True, value=True) or []
            w[str(vid)] = {j: round(v, 4) for j, v in zip(infl, vals) if v > 1e-4}
        info["weights"] = w
    return info


@command(mutating=True)
def rig_skin_copy_weights(source_mesh, target_meshes, surface_association="closestPoint",
                          influence_association=("label", "closestJoint", "oneToOne")):
    _sm, ssc = _skin_of(source_mesh)
    done = []
    for t in require_nodes(target_meshes):
        _tm, tsc = _skin_of(t)
        cmds.copySkinWeights(sourceSkin=ssc, destinationSkin=tsc, noMirror=True,
                             surfaceAssociation=surface_association,
                             influenceAssociation=list(influence_association))
        done.append(tsc)
    return {"source": ssc, "targets": done}


@command(mutating=True)
def deformer_create(kind, targets, name=None, options=None):
    """kind: blendShape(先頭targets=ターゲット群, 最後=ベース)/cluster/lattice/
    bend/twist/wave/sine/squash/flare/wrap/deltaMush/tension/proximityWrap"""
    options = dict(options or {})
    ts = require_nodes(targets)
    kw = {"name": name} if name else {}
    if kind == "blendShape":
        if len(ts) < 2:
            raise InvalidParams("blendShape は [ターゲット..., ベース] の2つ以上が必要")
        res = cmds.blendShape(*ts, **dict(kw, **options))
    elif kind == "cluster":
        res = cmds.cluster(ts, **dict(kw, **options))
    elif kind == "lattice":
        options.setdefault("divisions", (3, 3, 3))
        options.setdefault("objectCentered", True)
        res = cmds.lattice(ts, **dict(kw, **options))
    elif kind in ("bend", "twist", "wave", "sine", "squash", "flare"):
        res = cmds.nonLinear(ts, type=kind, **dict(kw, **options))
    elif kind in ("deltaMush", "tension", "proximityWrap"):
        res = cmds.deformer(ts, type=kind, **dict(kw, **options))
    elif kind == "wrap":
        if len(ts) < 2:
            raise InvalidParams("wrap は [変形対象..., ドライバ] の2つ以上が必要")
        cmds.select(ts[:-1], replace=True)
        cmds.select(ts[-1], add=True)
        from maya import mel
        mel.eval("CreateWrap")
        res = cmds.ls(cmds.listHistory(ts[0]) or [], type="wrap")[:1]
    else:
        raise InvalidParams("未対応の kind: {}".format(kind))
    return {"nodes": res}
