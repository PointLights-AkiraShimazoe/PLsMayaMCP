# -*- coding: utf-8 -*-
"""material: 一覧・作成・割当・パラメータ・テクスチャ接続・HDRIドーム。"""
import os

from maya import cmds

from ..registry import command
from ..errors import InvalidParams
from ..util import require_node, vec3

# スロット名 → シェーダ種別ごとの実属性
_SLOTS = {
    "standardSurface": {"base_color": "baseColor", "roughness": "specularRoughness", "metalness": "metalness",
                        "emission_color": "emissionColor", "emission": "emission", "opacity": "opacity",
                        "normal": "normalCamera", "specular": "specular"},
    "aiStandardSurface": {"base_color": "baseColor", "roughness": "specularRoughness", "metalness": "metalness",
                          "emission_color": "emissionColor", "emission": "emission", "opacity": "opacity",
                          "normal": "normalCamera", "specular": "specular"},
    "openPBRSurface": {"base_color": "baseColor", "roughness": "specularRoughness", "metalness": "baseMetalness",
                       "emission_color": "emissionColor", "emission": "emissionLuminance",
                       "opacity": "geometryOpacity", "normal": "normalCamera", "specular": "specularWeight"},
    "lambert": {"base_color": "color", "opacity": "transparency", "normal": "normalCamera",
                "emission_color": "incandescence"},
    "blinn": {"base_color": "color", "opacity": "transparency", "normal": "normalCamera",
              "emission_color": "incandescence", "specular": "specularColor"},
}
_SCALAR_SLOTS = ("roughness", "metalness", "emission", "specular")


def _shader_and_sg(material):
    m = require_node(material)
    if cmds.nodeType(m) == "shadingEngine":
        sg = m
        m = (cmds.listConnections(sg + ".surfaceShader") or [None])[0]
        if not m:
            raise InvalidParams("shadingEngine にシェーダが接続されていません: {}".format(sg))
    else:
        sg = (cmds.listConnections(m + ".outColor", type="shadingEngine") or [None])[0]
    return m, sg


def _attr_for(shader, slot):
    t = cmds.nodeType(shader)
    table = _SLOTS.get(t, {})
    attr = table.get(slot, slot)  # 未知スロットは実属性名として扱う
    if not cmds.attributeQuery(attr.split(".")[0], node=shader, exists=True):
        raise InvalidParams("{} ({}) に属性 {} がありません".format(shader, t, attr),
                            hint="使用可能スロット: {} / attr_list で実属性確認".format(list(table)))
    return attr


@command()
def material_list(limit=200):
    out = []
    for sg in (cmds.ls(type="shadingEngine") or [])[:limit]:
        sh = (cmds.listConnections(sg + ".surfaceShader") or [None])[0]
        members = cmds.sets(sg, q=True) or []
        out.append({"shading_engine": sg, "shader": sh, "shader_type": cmds.nodeType(sh) if sh else None,
                    "members": members[:20], "member_count": len(members)})
    return {"materials": out}


@command(mutating=True)
def material_create(name="mcpMaterial", shader_type="standardSurface", base_color=None,
                    roughness=None, metalness=None):
    if shader_type not in (cmds.allNodeTypes() or []):
        raise InvalidParams("シェーダタイプが存在しません: {}".format(shader_type),
                            hint="standardSurface / openPBRSurface / lambert / aiStandardSurface(要mtoa)")
    sh = cmds.shadingNode(shader_type, asShader=True, name=name)
    sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=sh + "SG")
    cmds.connectAttr(sh + ".outColor", sg + ".surfaceShader", force=True)
    params = {}
    if base_color is not None:
        params["base_color"] = base_color
    if roughness is not None:
        params["roughness"] = roughness
    if metalness is not None:
        params["metalness"] = metalness
    if params:
        material_set_params(sh, params)
    return {"shader": sh, "shading_engine": sg}


@command(mutating=True)
def material_assign(material, targets):
    """targets はオブジェクトまたはフェース成分。"""
    _sh, sg = _shader_and_sg(material)
    if not sg:
        raise InvalidParams("shadingEngine がありません", hint="material_create で作成したものを指定")
    cmds.sets(targets, edit=True, forceElement=sg)
    return {"shading_engine": sg, "assigned": targets}


@command(mutating=True)
def material_set_params(material, params):
    """params 例: {"base_color": [1,0,0], "roughness": 0.3, "metalness": 1, "specularIOR": 1.5}"""
    sh, _sg = _shader_and_sg(material)
    done = {}
    for slot, value in (params or {}).items():
        attr = _attr_for(sh, slot)
        plug = "{}.{}".format(sh, attr)
        if isinstance(value, (list, tuple)):
            cmds.setAttr(plug, *vec3(value, slot), type="double3")
        else:
            if slot == "opacity" and cmds.nodeType(sh) in ("lambert", "blinn"):
                v = 1.0 - float(value)
                cmds.setAttr(plug, v, v, v, type="double3")
            elif cmds.getAttr(plug, type=True) in ("float3", "double3"):
                cmds.setAttr(plug, value, value, value, type="double3")
            else:
                cmds.setAttr(plug, value)
        done[slot] = attr
    return {"shader": sh, "set": done}


@command(mutating=True)
def material_set_texture(material, slot, path, color_space=None, uv_tiling=None):
    """slot: base_color/roughness/metalness/normal/emission_color/opacity/実属性名。
    normal は bump2d(tangent space normal) 経由で接続する。"""
    if not os.path.exists(path) and "<udim>" not in path.lower():
        raise InvalidParams("テクスチャが存在しません: {}".format(path))
    sh, _sg = _shader_and_sg(material)
    attr = _attr_for(sh, slot)
    f = cmds.shadingNode("file", asTexture=True, isColorManaged=True, name="{}_{}_file".format(sh, slot))
    p2d = cmds.shadingNode("place2dTexture", asUtility=True)
    for a in ("coverage", "translateFrame", "rotateFrame", "mirrorU", "mirrorV", "stagger", "wrapU", "wrapV",
              "repeatUV", "offset", "rotateUV", "noiseUV", "vertexUvOne", "vertexUvTwo", "vertexUvThree",
              "vertexCameraOne"):
        cmds.connectAttr("{}.{}".format(p2d, a), "{}.{}".format(f, a), force=True)
    cmds.connectAttr(p2d + ".outUV", f + ".uvCoord", force=True)
    cmds.connectAttr(p2d + ".outUvFilterSize", f + ".uvFilterSize", force=True)
    cmds.setAttr(f + ".fileTextureName", path, type="string")
    if "<udim>" in path.lower():
        cmds.setAttr(f + ".uvTilingMode", 3)
    if uv_tiling:
        cmds.setAttr(p2d + ".repeatUV", uv_tiling[0], uv_tiling[1], type="double2")
    is_data = slot in _SCALAR_SLOTS or slot in ("normal", "opacity")
    cs = color_space or ("Raw" if is_data else "sRGB")
    try:
        cmds.setAttr(f + ".colorSpace", cs, type="string")
    except Exception:
        pass
    if is_data:
        cmds.setAttr(f + ".alphaIsLuminance", 1)
    if slot == "normal":
        b = cmds.shadingNode("bump2d", asUtility=True)
        cmds.setAttr(b + ".bumpInterp", 1)  # tangent space normals
        cmds.connectAttr(f + ".outAlpha", b + ".bumpValue", force=True)
        cmds.connectAttr(b + ".outNormal", "{}.{}".format(sh, attr), force=True)
    elif slot in _SCALAR_SLOTS:
        cmds.connectAttr(f + ".outColorR", "{}.{}".format(sh, attr), force=True)
    elif slot == "opacity" and cmds.nodeType(sh) not in ("lambert", "blinn"):
        cmds.connectAttr(f + ".outColor", "{}.{}".format(sh, attr), force=True)
    else:
        cmds.connectAttr(f + ".outColor", "{}.{}".format(sh, attr), force=True)
    return {"shader": sh, "file_node": f, "attr": attr, "color_space": cs}


@command(mutating=True)
def light_create_hdri(path, name="mcpSkyDome", intensity=1.0):
    """HDRI 環境光。Arnold(mtoa) の aiSkyDomeLight を使用。"""
    if not os.path.exists(path):
        raise InvalidParams("HDRI が存在しません: {}".format(path))
    if not cmds.pluginInfo("mtoa", q=True, loaded=True):
        try:
            cmds.loadPlugin("mtoa", quiet=True)
        except Exception:
            raise InvalidParams("Arnold(mtoa) をロードできません", hint="HDRIドームは mtoa が必要です")
    shape = cmds.shadingNode("aiSkyDomeLight", asLight=True, name=name + "Shape")
    xf = cmds.listRelatives(shape, parent=True)[0]
    xf = cmds.rename(xf, name)
    shape = cmds.listRelatives(xf, shapes=True)[0]
    f = cmds.shadingNode("file", asTexture=True, isColorManaged=True, name=name + "_file")
    cmds.setAttr(f + ".fileTextureName", path, type="string")
    cmds.connectAttr(f + ".outColor", shape + ".color", force=True)
    cmds.setAttr(shape + ".intensity", intensity)
    return {"light": cmds.ls(xf, long=True)[0], "shape": shape, "file_node": f}
