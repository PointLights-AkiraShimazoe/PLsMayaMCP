# -*- coding: utf-8 -*-
"""voice2key: PLs Voice2Key（音声から口・感情・瞬きのキーを作る Maya ツール）を AI から操作するコマンド群。

Voice2Key 本体（Maya モジュール plsVoice2Key）が入っている Maya で使う。本体が無ければ
「未導入」のエラーを返すだけで、ほかのコマンドには影響しない。

AI に任せられること:
  - 人物登録   : 人物の作成・選択・namespace のリンク
  - コントローラー: 口／感情／瞬きのタブごとに、使う属性を登録・解除、レストの取り込み
  - ポーズ登録 : あいうえお・子音・喜怒哀楽・閉・他 の各ラベルへ、今のリグの値（または値の指定）を登録
  - 設定       : キーの計算の設定（合成・サイズ・間隔・柔らかさ・戻り…）
  - 解析とキー : 音源の解析、吹き出しの確認・修正、瞬きの生成、オート（範囲のキー）、ライブ、統合

登録の操作はパネルの操作と同じく、Maya の Undo（Ctrl+Z）で戻せる。
共有フォルダの読み取り専用ファイルには書かない（確認画面を出さずにエラーで止める）。

いずれも allow_exec 不要。maya_call から呼ぶ。
"""
import os
import time

from maya import cmds

from plsmcp_maya.registry import command
from plsmcp_maya.errors import MCPError, InvalidParams

KINDS = ("lip", "emo", "blink")
# 吹き出しのレーン名（Voice2Key 内部の呼び名）。AI からは分かりやすい別名でも受ける
_LANES = {"ph": "ph", "lip": "ph", "phone": "ph", "phones": "ph", "mouth": "ph",
          "emo": "emo", "emotion": "emo", "emotions": "emo",
          "bk": "bk", "blink": "bk", "blinks": "bk"}
_KIND_ALIAS = {"lip": "lip", "mouth": "lip", "口": "lip",
               "emo": "emo", "emotion": "emo", "感情": "emo",
               "blink": "blink", "瞬き": "blink"}
# 吹き出しで直せる欄（解析結果の上書き）
_EVENT_FIELDS = ("jp", "en", "cons", "emo", "pose", "slot", "strength", "enabled", "char",
                 "blend", "soft", "tin_f", "tout_f", "hold_f", "hold_next", "rebound",
                 "close", "hold", "open", "dbl", "gap")
_RUN = {"state": "idle"}


# ---------------------------------------------------------------- 共通
def _v2k():
    try:
        import plsVoice2Key  # noqa: F401
    except ImportError:
        raise MCPError("Voice2Key（plsVoice2Key）がこの Maya に入っていません",
                       hint="Voice2Key を導入した Maya で呼んでください。専用 Maya なら module_paths に導入先を渡して起動します")
    return plsVoice2Key


def _ctrl():
    _v2k()
    from plsVoice2Key.maya_side import controller
    return controller.get()


def _version():
    try:
        return getattr(_v2k(), "__version__", None)
    except MCPError:
        return None


def _kind(kind):
    k = _KIND_ALIAS.get(str(kind or "").strip())
    if not k:
        raise InvalidParams("kind は lip（口）/ emo（感情）/ blink（瞬き）のどれかです: %r" % (kind,))
    return k


def _lane(lane):
    ln = _LANES.get(str(lane or "").strip())
    if not ln:
        raise InvalidParams("lane は lip（口）/ emo（感情）/ blink（瞬き）のどれかです: %r" % (lane,))
    return ln


def _char(c, character=None):
    """人物を名前または ID で引く。省略時はキー対象の人物。"""
    if character is None or character == "":
        return c.cur_char()
    real = [ch for ch in c.s.chars if not ch.get("placeholder")]
    if isinstance(character, int) or (isinstance(character, str) and character.isdigit()):
        ch = c.s.char(int(character))
        if ch:
            return ch
    for ch in real:
        if ch.get("name") == character:
            return ch
    raise MCPError("人物が見つかりません: %r" % (character,),
                   hint="voice2key_characters で名前を確かめるか、voice2key_character_create で登録してください",
                   data={"characters": [ch.get("name") for ch in real]})


def _licensed(c, what):
    if not c.licensed(what):
        raise MCPError("Voice2Key のライセンス（試用期間）が有効でないため、この操作はできません",
                       hint="Voice2Key の設定 → ライセンス で認証してください")


def _writable(path):
    if path and os.path.exists(path) and not os.access(path, os.W_OK):
        raise MCPError("登録ファイルが読み取り専用です: %s" % path,
                       hint="共有フォルダ（版管理）の場合は、先にチェックアウトしてください")


def _preset(c, kind, ch):
    from plsVoice2Key.core import presets as P
    pr = c.preset_of(kind, ch["id"])
    _writable(P.path_for(kind, pr["name"]))
    return pr


def _step(c, label):
    """登録の変更を Voice2Key 本体の取り消し（Maya の Undo）に載せる。"""
    try:
        from plsVoice2Key.maya_side import regundo
        return regundo.step(c, label)
    except Exception:
        import contextlib
        return contextlib.nullcontext()


def _label(kind, label):
    """ラベルを Voice2Key 内部の名前へ（あ→A、Joy→喜 など）。"""
    from plsVoice2Key.core import labels as L
    lab = str(label or "").strip()
    if not lab:
        raise InvalidParams("label が空です")
    rev = {}
    for table in (L._DISPLAY_JA, L._DISPLAY_EN):
        for k, v in table.items():
            rev.setdefault(v, k)
            rev.setdefault(str(v).lower(), k)
    if kind == "blink":
        return {"close": "閉", "Close": "閉", "other": "他", "Other": "他"}.get(lab, lab)
    if lab.upper() in L.JP_VOWELS + L.EN_VOWELS + L.CONSONANTS:
        return lab.upper()
    return rev.get(lab, rev.get(lab.lower(), lab))


def _labels_of(kind, pr):
    from plsVoice2Key.core import presets as P
    std = list(P.STANDARD.get(kind, ()))
    return std + [k for k in pr.get("poses", {}) if k not in std]


def _slots(pr, kind, lab, create=False):
    poses = pr.setdefault("poses", {})
    if kind == "blink":
        return None
    slots = poses.get(lab)
    if not isinstance(slots, list):
        if not create:
            return []
        slots = poses[lab] = [{"name": lab + "1", "values": {}}]
    return slots


def _plug_name(p):
    """'ns:node.attr' / 'node.attr' → namespace を除いた 'node.attr'（ノード名は長い名前へ）。"""
    from plsVoice2Key.core import keyplan as K
    p = str(p).strip()
    if "." not in p:
        raise InvalidParams("属性は 'ノード.属性' で指定してください: %r" % p)
    node, attr = p.split(".", 1)
    if cmds.objExists(p):
        try:
            attr = cmds.attributeQuery(attr, node=node, longName=True)
        except Exception:
            pass
    return K.strip_ns(node + "." + attr)


def _summary(pr, kind, values=False):
    out = {"preset": pr.get("name"), "plugs": list(pr.get("plugs", [])),
           "rest": dict(pr.get("rest", {})) if values else len(pr.get("rest", {})),
           "options": dict(pr.get("options", {})), "poses": {}}
    for lab in _labels_of(kind, pr):
        v = pr.get("poses", {}).get(lab)
        if kind == "blink":
            out["poses"][lab] = dict(v or {}) if values else len(v or {})
            continue
        out["poses"][lab] = [{"slot": i, "name": s.get("name"),
                              "values": dict(s.get("values", {})) if values else len(s.get("values", {}))}
                             for i, s in enumerate(v or [])]
    return out


def _refresh(c):
    """シーンの音源（Sound ノード・Time Editor の音声）を読み直す。パネルが閉じていても最新にする。"""
    if c.busy:
        return
    try:
        c.refresh_sources()
    except Exception:
        pass


def _source(c, source=None):
    _refresh(c)
    if source:
        if source not in c.s.sources:
            raise MCPError("音源が見つかりません: %r" % (source,), data={"sources": list(c.s.sources)})
        if source != c.s.current:
            c.s.set_current(source)
    return c.s.current


def _frame_range(c, start, end):
    if start is None and end is None:
        win = (c.s.info() or {}).get("win")
        return tuple(win) if win else c.playback_range()
    a, b = c.playback_range()
    return (float(a if start is None else start), float(b if end is None else end))


# ---------------------------------------------------------------- 状態
@command(mutating=False)
def voice2key_status():
    """Voice2Key の状態: 版・ライセンス・プロジェクト・人物・音源・解析・ライブ。最初に呼ぶ。"""
    try:
        c = _ctrl()
    except MCPError as e:
        return {"installed": False, "reason": e.message}
    from plsVoice2Key.core import license as LIC
    _refresh(c)
    srcs = {}
    for sid, v in c.s.sources.items():
        d = v.get("data") or {}
        info = v.get("info") or {}
        srcs[sid] = {"path": info.get("path"), "fps": info.get("fps"), "range": info.get("win"),
                     "analyzed": bool(d), "phones": len(d.get("phones", [])),
                     "emotions": len(d.get("emotions", [])), "blinks": len(d.get("blinks", []))}
    cur = c.cur_char()
    return {"installed": True, "version": _version(), "licensed": bool(LIC.allowed()),
            "project": c.project, "current_character": cur.get("name"),
            "characters": [ch.get("name") for ch in c.s.chars if not ch.get("placeholder")],
            "sources": srcs, "current_source": c.s.current, "analysis": {k: v for k, v in _RUN.items() if k != "t0"},
            "busy": bool(c.busy), "live_mode": bool(c.live_mode), "live": c.live,
            "live_layers": c.live_layers()}


@command(mutating=False)
def voice2key_open_panel():
    """Voice2Key のパネルを開く（人が結果を見るため。操作そのものはパネルが無くてもできる）。"""
    v = _v2k()
    v.show()
    return {"version": _version()}


# ---------------------------------------------------------------- 人物
@command(mutating=False)
def voice2key_characters():
    """登録人物の一覧（namespace・色・どの種類にコントローラーがあるか）。"""
    c = _ctrl()
    cur = c.cur_char()
    out = []
    for ch in c.s.chars:
        if ch.get("placeholder"):
            continue
        out.append({"id": ch["id"], "name": ch.get("name"), "namespace": ch.get("ns", ""),
                    "color": ch.get("color"), "registered": bool(ch.get("lib")),
                    "presets": {k: ch.get(k) for k in KINDS},
                    "kinds_with_controllers": c.registered_kinds(ch["id"]),
                    "current": ch["id"] == cur["id"]})
    from plsVoice2Key.core import library
    return {"project": c.project, "projects": library.projects(), "characters": out}


@command(mutating=True)
def voice2key_set_project(project):
    """人物登録のプロジェクトを切り替える（無ければ次の人物作成で作られる）。"""
    c = _ctrl()
    if not str(project or "").strip():
        raise InvalidParams("project が空です")
    c.set_project(project)
    return {"project": c.project}


@command(mutating=True)
def voice2key_character_create(name, color=None, project=None, namespace=None, make_current=True):
    """人物を登録する（口・感情・瞬きのプリセットも作られる）。namespace でシーンのリグに結ぶ。"""
    c = _ctrl()
    _licensed(c, "registry")
    if project:
        c.set_project(project)
    if not c.project:
        raise InvalidParams("プロジェクトが未設定です", hint="project を渡してください（例: project='MyShow'）")
    if any(ch.get("name") == name for ch in c.s.chars if not ch.get("placeholder")):
        raise MCPError("同じ名前の人物が既にいます: %s" % name)
    with _step(c, "人物の登録"):
        cid = c.reg_create(name, color)
    if cid is None:
        raise MCPError("人物を登録できませんでした: %s" % name)
    if namespace is not None:
        c.set_char_namespace(cid, namespace)
    if make_current:
        c.s.set_char_current(cid)
    ch = c.s.char(cid)
    return {"id": cid, "name": ch.get("name"), "namespace": ch.get("ns", ""), "project": c.project}


@command(mutating=True)
def voice2key_character_select(character):
    """キー対象の人物を切り替える（以降、character を省いた操作はこの人物に効く）。"""
    c = _ctrl()
    ch = _char(c, character)
    c.s.set_char_current(ch["id"])
    return {"current_character": c.cur_char().get("name")}


@command(mutating=True)
def voice2key_character_link(character, namespace):
    """人物とシーンのリグの namespace を結ぶ（人物リンク）。namespace なしのリグは ""。"""
    c = _ctrl()
    ch = _char(c, character)
    c.set_char_namespace(ch["id"], namespace or "")
    return {"name": ch.get("name"), "namespace": c.s.char(ch["id"]).get("ns", "")}


# ---------------------------------------------------------------- コントローラーとポーズ
@command(mutating=False)
def voice2key_registration(kind="lip", character=None, include_values=False):
    """人物の登録内容（コントローラー・レスト・ラベルごとのポーズ・設定）。include_values で値まで返す。"""
    c = _ctrl()
    kind = _kind(kind)
    ch = _char(c, character)
    pr = c.preset_of(kind, ch["id"])
    out = _summary(pr, kind, values=include_values)
    from plsVoice2Key.maya_side import keyer
    out["missing_in_scene"] = keyer.missing(pr.get("plugs", []), ch.get("ns", ""))
    out["character"] = ch.get("name")
    out["namespace"] = ch.get("ns", "")
    return out


@command(mutating=True)
def voice2key_controllers_add(kind, plugs=None, character=None, namespace=None):
    """コントローラー（属性）を登録する。plugs を省くと、選択中のノード（チャンネルボックスで選んだ属性があればそれだけ）。
    今の値をレストとして控える。人物に namespace のリンクが無ければ、リグの namespace を結ぶ。"""
    c = _ctrl()
    _licensed(c, "preset")
    kind = _kind(kind)
    ch = _char(c, character)
    from plsVoice2Key.core import keyplan as K
    from plsVoice2Key.maya_side import keyer
    src_ns = namespace
    if plugs:
        if isinstance(plugs, str):
            plugs = [plugs]
        full = [str(p) for p in plugs]
        bad = [p for p in full if not cmds.objExists(p if src_ns is None or ":" in p.split(".")[0]
                                                    else K.add_ns(p, src_ns))]
        if bad:
            raise MCPError("シーンに無い属性があります: %s" % ", ".join(bad[:8]), data={"missing": bad})
        if src_ns is None:
            n0 = full[0].split(".")[0].split("|")[-1]
            src_ns = n0.rsplit(":", 1)[0] if ":" in n0 else ""
        new = [_plug_name(p if ":" in p.split(".")[0] or not src_ns else K.add_ns(p, src_ns)) for p in full]
    else:
        new = keyer.selected_plugs()
        if not new:
            raise MCPError("登録する属性がありません", hint="plugs を渡すか、シーンでコントローラーを選択してください")
        if src_ns is None:
            sel = (cmds.ls(sl=True) or [""])[0].split("|")[-1]
            src_ns = sel.rsplit(":", 1)[0] if ":" in sel else ""
    pr = _preset(c, kind, ch)
    with _step(c, "コントローラーの登録"):
        if src_ns and not ch.get("ns"):
            c.set_char_namespace(ch["id"], src_ns)
        vals = keyer.capture(new, src_ns or "")
        added = []
        for p in new:
            if p not in pr["plugs"]:
                pr["plugs"].append(p)
                pr["rest"].setdefault(p, vals.get(p, 0.0))
                added.append(p)
        c.preset_changed(kind, save=True, cid=ch["id"])
    return {"character": ch.get("name"), "kind": kind, "added": added,
            "already": [p for p in new if p not in added], "count": len(pr["plugs"]),
            "namespace": c.s.char(ch["id"]).get("ns", "")}


@command(mutating=True)
def voice2key_controllers_remove(kind, plugs, character=None):
    """コントローラーの登録を外す（その属性のレスト・ポーズの値も外れる）。"""
    c = _ctrl()
    _licensed(c, "preset")
    kind = _kind(kind)
    ch = _char(c, character)
    if isinstance(plugs, str):
        plugs = [plugs]
    pr = _preset(c, kind, ch)
    from plsVoice2Key.core import keyplan as K
    rm = [K.strip_ns(str(p)) for p in plugs or []]
    removed = [p for p in rm if p in pr["plugs"]]
    with _step(c, "コントローラーの登録解除"):
        for p in removed:
            pr["plugs"].remove(p)
            pr["rest"].pop(p, None)
            for lab, v in pr.get("poses", {}).items():
                if isinstance(v, dict):
                    v.pop(p, None)
                else:
                    for s in v:
                        s.get("values", {}).pop(p, None)
        if removed:
            c.preset_changed(kind, save=True, cid=ch["id"])
    return {"removed": removed, "not_registered": [p for p in rm if p not in removed], "count": len(pr["plugs"])}


@command(mutating=True)
def voice2key_rest_capture(kind, character=None):
    """今のリグの値をレスト（通常の顔）として取り込む。"""
    c = _ctrl()
    _licensed(c, "preset")
    kind = _kind(kind)
    ch = _char(c, character)
    pr = _preset(c, kind, ch)
    from plsVoice2Key.maya_side import keyer
    with _step(c, "レストの取り込み"):
        vals = keyer.capture(pr["plugs"], ch.get("ns", ""))
        pr["rest"].update(vals)
        c.preset_changed(kind, save=True, cid=ch["id"])
    return {"captured": len(vals), "plugs": len(pr["plugs"])}


@command(mutating=True)
def voice2key_pose_register(kind, label, slot=0, values=None, name=None, character=None):
    """ポーズを登録する。values を省くと今のリグの値を取り込む（パネルの「取り込み」と同じ）。
    values は {"node.attr": 値}（namespace なし。登録済みのコントローラーのみ）。
    label: 口=A I U E O N / AA…UW / PP FF TH DD KK CH SS NN RR / 他（あいうえお・ん でも可）、
    感情=喜 怒 哀 楽 驚 恐 嫌 他（Joy などでも可）、瞬き=閉 他。
    slot はパターンの番号（0=既定）。今の数と同じ番号を渡すとパターンを足す。name でパターンに名前を付ける。"""
    c = _ctrl()
    _licensed(c, "preset")
    kind = _kind(kind)
    ch = _char(c, character)
    pr = _preset(c, kind, ch)
    lab = _label(kind, label)
    if lab not in _labels_of(kind, pr):
        raise InvalidParams("この種類に無いラベルです: %r" % label, data={"labels": _labels_of(kind, pr)})
    if not pr["plugs"]:
        raise MCPError("この人物の %s にコントローラーが未登録です" % kind,
                       hint="先に voice2key_controllers_add で属性を登録してください")
    from plsVoice2Key.maya_side import keyer
    if values is None:
        vals = keyer.capture(pr["plugs"], ch.get("ns", ""))
        if not vals:
            raise MCPError("シーンに登録済みのコントローラーが見つかりません",
                           hint="voice2key_character_link で人物の namespace を確かめてください",
                           data={"namespace": ch.get("ns", "")})
    else:
        from plsVoice2Key.core import keyplan as K
        vals = {K.strip_ns(str(k)): float(v) for k, v in dict(values).items()}
        unknown = [k for k in vals if k not in pr["plugs"]]
        if unknown:
            raise InvalidParams("登録していないコントローラーがあります: %s" % ", ".join(unknown[:8]),
                                hint="voice2key_controllers_add で先に登録してください")
    slot = int(slot or 0)
    with _step(c, "ポーズの取り込み"):
        if kind == "blink":
            d = pr["poses"].setdefault(lab, {})
            d.clear()
            d.update(vals)
            slot = 0
        else:
            slots = _slots(pr, kind, lab, create=True)
            if slot < 0 or slot > len(slots):
                raise InvalidParams("slot は 0〜%d です（%d でパターンを追加）" % (len(slots) - 1, len(slots)))
            if slot == len(slots):
                slots.append({"name": lab + str(slot + 1), "values": {}})
            slots[slot]["values"] = dict(vals)
            if name:
                slots[slot]["name"] = str(name)
        c.preset_changed(kind, save=True, cid=ch["id"])
    moved = {p: round(v - pr["rest"].get(p, 0.0), 4) for p, v in vals.items() if abs(v - pr["rest"].get(p, 0.0)) > 1e-6}
    return {"character": ch.get("name"), "kind": kind, "label": lab, "slot": slot,
            "values": len(vals), "differs_from_rest": moved}


@command(mutating=True)
def voice2key_pose_apply(kind, label, slot=0, character=None):
    """登録したポーズをリグに入れる（キーは打たない。表情の確認用）。"""
    c = _ctrl()
    kind = _kind(kind)
    ch = _char(c, character)
    pr = c.preset_of(kind, ch["id"])
    lab = _label(kind, label)
    if kind == "blink":
        pose = pr.get("poses", {}).get(lab) or {}
    else:
        slots = _slots(pr, kind, lab)
        if not slots or int(slot) >= len(slots):
            raise MCPError("そのポーズは未登録です: %s[%s]" % (lab, slot))
        pose = slots[int(slot)].get("values", {})
    if not pose:
        raise MCPError("ポーズの値が空です: %s" % lab, hint="voice2key_pose_register で登録してください")
    from plsVoice2Key.core import keyplan as K
    from plsVoice2Key.maya_side import keyer
    d = K.pose_delta(pose, pr["rest"], pr["plugs"], 1.0)
    keyer.set_pose(d, ch.get("ns", ""), pr["rest"], "replace")
    return {"label": lab, "slot": int(slot), "attrs": len(d)}


@command(mutating=True)
def voice2key_pose_remove_slot(kind, label, slot, character=None):
    """パターンを 1 つ消す（最後の 1 つは値を空にする）。そのパターンを指す吹き出しは既定へ戻る。"""
    c = _ctrl()
    _licensed(c, "preset")
    kind = _kind(kind)
    if kind == "blink":
        raise InvalidParams("瞬きにはパターンがありません")
    ch = _char(c, character)
    pr = _preset(c, kind, ch)
    lab = _label(kind, label)
    slots = _slots(pr, kind, lab)
    slot = int(slot)
    if not slots or slot >= len(slots):
        raise MCPError("そのパターンはありません: %s[%d]" % (lab, slot))
    with _step(c, "パターンの削除"):
        if len(slots) == 1:
            slots[0]["values"] = {}
        else:
            slots.pop(slot)
            lane = "emo" if kind == "emo" else "ph"
            key = "emo" if kind == "emo" else None
            for sid in list(c.s.sources):
                for e in c.s.events(lane, sid):
                    if e.get("char", ch["id"]) != ch["id"] or e.get("slot") is None:
                        continue
                    if key and e.get(key) != lab:
                        continue
                    if not key and lab not in (e.get("jp"), e.get("en"), e.get("cons"), e.get("pose")):
                        continue
                    if e["slot"] == slot:
                        c.s.update(lane, e["id"], {"slot": None}, sid=sid, record=False)
                    elif e["slot"] > slot:
                        c.s.update(lane, e["id"], {"slot": e["slot"] - 1}, sid=sid, record=False)
        c.preset_changed(kind, save=True, cid=ch["id"])
    return {"label": lab, "slots": len(slots)}


@command(mutating=True)
def voice2key_options_set(kind, options, character=None):
    """キーの計算の設定を変える（オート・ライブに効く）。主な項目:
    blend（replace/add/None）, weight, auto_weight, interval, auto_interval, soft, min_trans,
    pre_key, post_key, clear_between, rebound・join_gap・use_v・use_c・cons_feat・close_first・close_hold・nasal_close（口）。
    瞬きは頻度・ゆらぎなど瞬きタブの項目。voice2key_registration で今の値と項目名を確かめられる。"""
    c = _ctrl()
    _licensed(c, "preset")
    kind = _kind(kind)
    ch = _char(c, character)
    pr = _preset(c, kind, ch)
    opts = pr.setdefault("options", {})
    unknown = [k for k in dict(options) if k not in opts]
    if unknown:
        raise InvalidParams("知らない設定項目です: %s" % ", ".join(unknown), data={"keys": sorted(opts)})
    with _step(c, "設定の変更"):
        for k, v in dict(options).items():
            opts[k] = v
            if k == "blend":
                opts["blend_set"] = True
        c.preset_changed(kind, save=True, cid=ch["id"])
    return {"options": {k: opts[k] for k in dict(options)}}


# ---------------------------------------------------------------- 解析と吹き出し
@command(mutating=False)
def voice2key_analyze(source=None, separation=None, speakers=None):
    """音源を解析する（別スレッド）。すぐ返るので voice2key_analysis_state で終わりを待つ。
    source: 音源 ID（voice2key_status の sources。省略で今の音源）。
    separation: "on"/"off"（話者分離）、speakers: "auto" または人数（設定としても残る）。"""
    c = _ctrl()
    _licensed(c, "analyze")
    if c.busy:
        return {"state": "busy"}
    sid = _source(c, source)
    if not sid:
        raise MCPError("音源がありません", hint="シーンに音声（Sound ノードや Time Editor の音声クリップ）を置いてください")
    from plsVoice2Key.core import settings as S
    if separation is not None:
        S.set("separation", separation)
    if speakers is not None:
        S.set("diarize", str(speakers))
    _RUN.clear()
    _RUN.update(state="running", source=sid, t0=time.time(), progress=0.0, stage="")

    def done(ok, m):
        _RUN.update(state="done" if ok else "error", message=m, sec=round(time.time() - _RUN["t0"], 1))

    def prog(v, m):
        _RUN.update(progress=round(float(v), 3), stage=m)

    ok = c.analyze(sid=sid, progress=prog, done=done)
    if not ok and _RUN.get("state") == "running":
        _RUN.update(state="error", message="解析を始められませんでした")
    c.notify("settings")
    return dict(_RUN)


@command(mutating=False)
def voice2key_analysis_state():
    """解析の進み具合（running / done / error）。done なら音素・感情の数も返す。"""
    out = dict(_RUN)
    if out.get("state") == "running" and out.get("t0"):
        out["elapsed"] = round(time.time() - out["t0"], 1)
    if out.get("state") == "done":
        c = _ctrl()
        d = c.s.data(out.get("source")) or {}
        out.update(phones=len(d.get("phones", [])), emotions=len(d.get("emotions", [])))
    out.pop("t0", None)
    return out


@command(mutating=False)
def voice2key_events(lane="lip", start=None, end=None, character=None, source=None, limit=200):
    """吹き出しの一覧（フレーム・ラベル・強さ・パターン・人物）。start/end はフレーム。"""
    c = _ctrl()
    ln = _lane(lane)
    sid = source or c.s.current
    want = _char(c, character)["id"] if character not in (None, "") else None
    out = []
    for e in c.s.events(ln, sid):
        f = c.s.frame_of(e["t"], sid)
        if (start is not None and f < float(start)) or (end is not None and f > float(end)):
            continue
        if want is not None and want not in c.s.chars_of(e, sid):
            continue
        r = {"id": e["id"], "frame": round(f, 2), "label": c.s.label(e, ln),
             "enabled": e.get("enabled", True), "char": c.s.char_of(e, sid)}
        for k in ("kind", "jp", "en", "cons", "emo", "pose", "slot", "strength", "blend", "soft",
                  "hold_f", "close", "hold", "open", "dbl", "conf"):
            if e.get(k) is not None:
                r[k] = e[k]
        if e.get("start") is not None and e.get("end") is not None:
            r["frames"] = [round(c.s.frame_of(e["start"], sid), 2), round(c.s.frame_of(e["end"], sid), 2)]
        out.append(r)
        if len(out) >= int(limit):
            break
    return {"source": sid, "lane": ln, "count": len(out), "events": out}


@command(mutating=False)
def voice2key_event_set(lane, event_id, changes, source=None):
    """吹き出しを直す（パネルの吹き出しの設定と同じ。パネルの ↶ で戻せる）。
    changes の例: {"jp": "O"}（口の母音）, {"emo": "怒"}, {"pose": "他"}, {"slot": 1}, {"strength": 0.6},
    {"enabled": false}, {"frame": 120}（位置）, {"char": "人物名"}。"""
    c = _ctrl()
    _licensed(c, "edit")
    ln = _lane(lane)
    sid = source or c.s.current
    e = c.s.get(ln, int(event_id), sid)
    if e is None:
        raise MCPError("吹き出しが見つかりません: %s #%s" % (ln, event_id))
    ch = dict(changes or {})
    if "frame" in ch:
        ch["t"] = c.s.time_of(float(ch.pop("frame")), sid)
    if "char" in ch and ch["char"] is not None and not isinstance(ch["char"], int):
        ch["char"] = _char(c, ch["char"])["id"]
    for k in ("jp", "en", "cons"):
        if k in ch and ch[k]:
            ch[k] = _label("lip", ch[k])
    if "emo" in ch and ch["emo"]:
        ch["emo"] = _label("emo", ch["emo"])
    bad = [k for k in ch if k not in _EVENT_FIELDS + ("t",)]
    if bad:
        raise InvalidParams("直せない欄です: %s" % ", ".join(bad), data={"fields": list(_EVENT_FIELDS) + ["frame"]})
    r = c.s.update(ln, int(event_id), ch, sid=sid)
    e = c.s.get(ln, int(event_id), sid)
    return {"changed": bool(r), "frame": round(c.s.frame_of(e["t"], sid), 2), "label": c.s.label(e, ln)}


@command(mutating=False)
def voice2key_blink_generate(character=None, start=None, end=None):
    """瞬きの吹き出しを置き直す（瞬きタブの頻度・ゆらぎ・連続の設定で）。キーは voice2key_auto_keys で打つ。"""
    c = _ctrl()
    ch = _char(c, character)
    if not c.s.data():
        raise MCPError("音源の解析結果がありません", hint="先に voice2key_analyze を実行してください")
    rng = None if start is None and end is None else _frame_range(c, start, end)
    n = c.blink_generate(ch["id"], rng)
    return {"character": ch.get("name"), "blinks": n}


# ---------------------------------------------------------------- キー
@command(mutating=True)
def voice2key_auto_keys(kinds=None, character=None, start=None, end=None):
    """オート: 吹き出しから専用レイヤー（plsV2K_Emo_/Lip_/Blink_…）へキーを打つ。ライブを範囲で切り取ったのと同じ結果。
    kinds 省略で 感情 → 口 → 瞬き（コントローラーのある種類だけ）。start/end 省略で音源の範囲。"""
    c = _ctrl()
    _licensed(c, "keys")
    ch = _char(c, character)
    have = c.registered_kinds(ch["id"])
    todo = [_kind(k) for k in (kinds or ("emo", "lip", "blink"))]
    rng = _frame_range(c, start, end)
    res, skipped = {}, []
    for k in ("emo", "lip", "blink"):
        if k not in todo:
            continue
        if k not in have:
            skipped.append(k)
            continue
        n_plug, n_key = c.apply_range(k, rng, cid=ch["id"])
        res[k] = {"attrs": n_plug, "keys": n_key, "layer": c.layer_name(k, ch["id"])}
    return {"character": ch.get("name"), "range": list(rng), "result": res,
            "skipped_no_controllers": skipped}


@command(mutating=False)
def voice2key_live(on=True, kinds=None, character=None):
    """ライブ: 吹き出しを直すたびに専用レイヤーへ反映し続ける。on=False で反映を止める（レイヤーは残る）。"""
    c = _ctrl()
    ch = _char(c, character)
    c.s.set_char_current(ch["id"])
    if on:
        _licensed(c, "live")
        c.set_live_mode(True)
        if kinds:
            want = {_kind(k) for k in kinds}
            for k in KINDS:
                c.set_live(k, k in want, ch["id"])
    else:
        c.set_live_mode(False)
    return {"live_mode": bool(c.live_mode), "live": c.live, "layers": c.live_layers()}


@command(mutating=True)
def voice2key_live_merge(kind=None, character=None):
    """専用レイヤーを BaseAnimation へ統合する（kind 省略で全人物・全種類。Maya の Undo で戻せる）。"""
    c = _ctrl()
    before = c.live_layers()
    if kind:
        c.live_merge(_kind(kind), _char(c, character)["id"])
    else:
        c.live_merge_all()
    return {"merged": [l for l in before if l not in c.live_layers()], "remaining": c.live_layers()}
