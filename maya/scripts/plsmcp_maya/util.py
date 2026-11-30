# -*- coding: utf-8 -*-
"""共通ユーティリティ: JSON化・ノード解決(候補提示つき)・件数制限。"""
import difflib
import math

from maya import cmds

from .errors import NodeNotFound, InvalidParams


def to_jsonable(obj, _depth=0):
    """Maya/Python の戻り値を JSON 化可能な形へ正規化する。"""
    if _depth > 20:
        return str(obj)
    if obj is None or isinstance(obj, (bool, int, str)):
        return obj
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return str(obj)
        return round(obj, 6)
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v, _depth + 1) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_jsonable(v, _depth + 1) for v in obj]
    # MVector / MPoint / MMatrix など反復可能な型
    try:
        return [to_jsonable(v, _depth + 1) for v in obj]
    except TypeError:
        return str(obj)


def suggest(name, node_type=None, n=5):
    """存在しないノード名に対して近い候補を返す(AIの自己修正用)。"""
    try:
        pool = cmds.ls(type=node_type) if node_type else cmds.ls()
    except Exception:
        pool = []
    short = name.split("|")[-1].split(":")[-1]
    shorts = {p.split("|")[-1]: p for p in pool}
    hits = difflib.get_close_matches(short, list(shorts.keys()), n=n, cutoff=0.5)
    return [shorts[h] for h in hits]


def require_node(name, node_type=None):
    """ノードの存在を保証する。無ければ候補付きで NodeNotFound。複数一致なら InvalidParams。"""
    if not name or not isinstance(name, str):
        raise InvalidParams("ノード名が空です", hint="scene_list_nodes で名前を確認してください")
    found = cmds.ls(name, long=True)
    if not found:
        cands = suggest(name, node_type)
        raise NodeNotFound(
            "ノードが見つかりません: {}".format(name),
            hint="候補: {}".format(cands) if cands else "scene_list_nodes / scene_hierarchy で実在する名前を取得してください",
            data={"candidates": cands},
        )
    if len(found) > 1:
        raise InvalidParams(
            "名前が複数のノードに一致します: {}".format(name),
            hint="フルパス(|grp|node)で指定してください",
            data={"matches": found[:20]},
        )
    if node_type and not cmds.objectType(found[0], isAType=node_type):
        # transform を渡されたら shape を探す
        shapes = cmds.listRelatives(found[0], shapes=True, fullPath=True, type=node_type) or []
        if shapes:
            return shapes[0]
        raise InvalidParams(
            "{} は {} ではありません (実際: {})".format(name, node_type, cmds.objectType(found[0])),
            hint="対象の種類を確認してください",
        )
    return found[0]


def require_nodes(names, node_type=None):
    if isinstance(names, str):
        names = [names]
    if not names:
        raise InvalidParams("ノードが指定されていません", hint="selection_get で選択を取得するか名前を渡してください")
    return [require_node(n, node_type) for n in names]


def short(name):
    return name.split("|")[-1] if name else name


def paginate(items, limit, offset=0):
    """大量結果でトークンを食い潰さないための件数制限。truncated を必ず返す。"""
    limit = max(1, min(int(limit or 200), 5000))
    offset = max(0, int(offset or 0))
    total = len(items)
    page = items[offset:offset + limit]
    return {
        "items": page,
        "total": total,
        "offset": offset,
        "truncated": offset + len(page) < total,
    }


def vec3(v, label="値"):
    if v is None:
        return None
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        raise InvalidParams("{} は [x, y, z] の3要素で指定してください: {}".format(label, v))
    return [float(x) for x in v]
