# -*- coding: utf-8 -*-
"""refs: リファレンスと名前空間。Maya のプロダクション作業で外せない領域。

Blender 側 MCP には相当機能がほぼ無いため、Maya 実装(GG_MayaMCP の scene 系)の
考え方に寄せて追加した。
"""
import os

from maya import cmds

from ..registry import command
from ..errors import InvalidParams
from ..util import paginate


def _ref_node(name):
    refs = cmds.ls(type="reference") or []
    if name in refs:
        return name
    for r in refs:
        try:
            if cmds.referenceQuery(r, namespace=True, shortName=True) == name:
                return r
        except RuntimeError:
            continue
    raise InvalidParams("リファレンスが見つかりません: {}".format(name),
                        hint="reference_list で referenceNode 名を取得してください")


@command()
def reference_list(limit=200):
    """読み込まれているリファレンスの一覧(パス・名前空間・ロード状態・リンク切れ)。"""
    items = []
    for r in cmds.ls(type="reference") or []:
        if r in ("sharedReferenceNode",) or cmds.referenceQuery(r, isNodeReferenced=True):
            continue
        try:
            path = cmds.referenceQuery(r, filename=True, withoutCopyNumber=True)
        except RuntimeError:
            continue
        items.append({
            "reference_node": r,
            "path": path,
            "namespace": cmds.referenceQuery(r, namespace=True, shortName=True),
            "loaded": cmds.referenceQuery(r, isLoaded=True),
            "missing": not os.path.exists(os.path.expandvars(path)),
        })
    return paginate(items, limit)


@command(mutating=True)
def reference_create(path, namespace=None):
    """ファイルをリファレンスとして読み込む。"""
    if not os.path.exists(path):
        raise InvalidParams("ファイルが存在しません: {}".format(path))
    kw = {"reference": True, "ignoreVersion": True}
    if namespace:
        kw["namespace"] = namespace
    else:
        kw["namespace"] = os.path.splitext(os.path.basename(path))[0]
    cmds.file(path, **kw)
    return reference_list()


@command()
def reference_set_loaded(reference, loaded=True):
    """リファレンスのロード/アンロード切替(重いシーンの軽量化)。"""
    r = _ref_node(reference)
    if loaded:
        cmds.file(loadReference=r)
    else:
        cmds.file(unloadReference=r)
    return {"reference_node": r, "loaded": cmds.referenceQuery(r, isLoaded=True)}


@command()
def reference_replace(reference, path):
    """リファレンス先ファイルを差し替える(リンク切れ修復・バージョン差し替え)。"""
    r = _ref_node(reference)
    if not os.path.exists(path):
        raise InvalidParams("ファイルが存在しません: {}".format(path))
    cmds.file(path, loadReference=r)
    return {"reference_node": r,
            "path": cmds.referenceQuery(r, filename=True, withoutCopyNumber=True)}


@command()
def namespace_list(root=":", recursive=True):
    """名前空間の一覧とノード数。"""
    cmds.namespace(setNamespace=root)
    names = cmds.namespaceInfo(listOnlyNamespaces=True, recurse=recursive) or []
    cmds.namespace(setNamespace=":")
    out = []
    for ns in names:
        if ns in ("UI", "shared"):
            continue
        out.append({"namespace": ns, "nodes": len(cmds.namespaceInfo(ns, listOnlyDependencyNodes=True) or [])})
    return {"namespaces": out}
