# -*- coding: utf-8 -*-
"""perf: Maya Profiler と選択まわりの重さを調べる計測コマンド群。

- perf_callbacks          : SelectionChanged/idle 系 scriptJob・expression・評価モードを列挙
- perf_profile_start/stop : Profiler を開始→ユーザーが手で操作→停止して集計(手作業の計測用)
- perf_profile_selection  : select+refresh を自動で計測(実測タイム + Profiler 集計 + expression OFF 比較)

いずれも任意コード実行(allow_exec)は不要。maya_call から呼ぶ。
"""
import collections
import os
import tempfile
import time

from maya import cmds

from plsmcp_maya.registry import command
from plsmcp_maya.util import require_node

_SEL_KEYS = ("SelectionChanged", "idle", "idleHigh", "DagObjectCreated", "SceneOpened",
             "timeChanged", "attributeChange", "ToolChanged", "SelectModeChanged",
             "SelectTypeChanged", "ActiveViewChanged", "NewSceneOpened", "Undo", "Redo",
             "SceneSegmentChanged", "SelectPreferenceChanged")


def _eval_mode():
    try:
        return cmds.evaluationManager(q=True, mode=True)
    except Exception:
        return None


def _renderer():
    try:
        ed = cmds.playblast(activeEditor=True)
        return cmds.modelEditor(ed, q=True, rendererName=True) if ed else None
    except Exception:
        return None


@command()
def perf_callbacks():
    """選択に反応しうる scriptJob・expression・評価モード・アクティブビューポート設定を列挙する。"""
    jobs = cmds.scriptJob(listJobs=True) or []
    sel_jobs = [j for j in jobs if any(k in j for k in _SEL_KEYS)]
    exprs = []
    for e in cmds.ls(type="expression") or []:
        try:
            always = cmds.expression(e, q=True, alwaysEvaluate=True)
        except Exception:
            always = None
        try:
            body = cmds.expression(e, q=True, string=True) or ""
        except Exception:
            body = ""
        exprs.append({
            "node": e,
            "alwaysEvaluate": always,
            "lines": len([l for l in body.splitlines() if l.strip()]),
            "inputs": len(cmds.listConnections(e, s=True, d=False, p=True) or []),
            "outputs": len(cmds.listConnections(e, s=False, d=True, p=True) or []),
        })
    view = {}
    try:
        ed = cmds.playblast(activeEditor=True)
        if ed:
            for f in ("displayTextures", "displayLights", "shadows", "wireframeOnShaded",
                      "selectionHiliteDisplay", "xray", "motionTrails"):
                try:
                    view[f] = cmds.modelEditor(ed, q=True, **{f: True})
                except Exception:
                    pass
    except Exception:
        pass
    return {
        "evaluation_mode": _eval_mode(),
        "viewport_renderer": _renderer(),
        "viewport": view,
        "scriptJob_total": len(jobs),
        "scriptJobs_selection_related": sel_jobs,
        "expressions": exprs,
        "counts": {
            "expression": len(exprs),
            "constraint": len(cmds.ls(type="constraint") or []),
            "ikHandle": len(cmds.ls(type="ikHandle") or []),
            "skinCluster": len(cmds.ls(type="skinCluster") or []),
            "blendShape": len(cmds.ls(type="blendShape") or []),
            "nucleus": len(cmds.ls(type="nucleus") or []),
            "mesh": len(cmds.ls(type="mesh") or []),
            "displayLayer": len(cmds.ls(type="displayLayer") or []),
            "objectSet": len(cmds.ls(type="objectSet") or []),
        },
    }


def _aggregate(max_events=30000, top=30, budget_sec=25.0):
    """Profiler に溜まったイベントを集計する。件数・時間の上限で打ち切る。
    Maya の profiler にネストレベルの照会は無いので、開始時刻と長さから自前でトップレベルを判定する。"""
    n = cmds.profiler(q=True, eventCount=True) or 0
    cat_names = {}

    def _cat(c):
        if isinstance(c, int):
            if c not in cat_names:
                try:
                    cat_names[c] = cmds.profiler(q=True, categoryIndexToName=c)
                except Exception:
                    cat_names[c] = str(c)
            return cat_names[c]
        return str(c)

    events = []
    t0 = time.perf_counter()
    for i in range(min(n, max_events)):
        if time.perf_counter() - t0 > budget_sec:
            break
        name = cmds.profiler(q=True, eventIndex=i, eventName=True)
        dur = float(cmds.profiler(q=True, eventIndex=i, eventDuration=True) or 0)
        st = float(cmds.profiler(q=True, eventIndex=i, eventStartTime=True) or 0)
        th = cmds.profiler(q=True, eventIndex=i, eventThreadId=True)
        cat = _cat(cmds.profiler(q=True, eventIndex=i, eventCategory=True))
        events.append((th, st, dur, name, cat, i))
    scanned = len(events)

    by_name = collections.defaultdict(lambda: [0, 0.0])
    by_cat = collections.defaultdict(lambda: [0, 0.0])
    top_level = collections.defaultdict(lambda: [0, 0.0])
    # トップレベル判定: スレッドごとに開始時刻順に並べ、直前のトップレベル区間に含まれなければトップ
    events.sort(key=lambda e: (str(e[0]), e[1], -e[2]))
    cur_th, cur_end = None, -1.0
    for th, st, dur, name, cat, i in events:
        ms = dur / 1000.0
        by_name[name][0] += 1
        by_name[name][1] += ms
        by_cat[cat][0] += 1
        by_cat[cat][1] += ms
        if th != cur_th or st >= cur_end:
            top_level[name][0] += 1
            top_level[name][1] += ms
            cur_th, cur_end = th, st + dur

    longest = sorted(events, key=lambda e: e[2], reverse=True)[:top]
    long_rows = []
    for th, st, dur, name, cat, i in longest:
        desc = ""
        try:
            desc = cmds.profiler(q=True, eventIndex=i, eventDescription=True) or ""
        except Exception:
            pass
        long_rows.append({"ms": round(dur / 1000.0, 2), "name": name, "cat": cat,
                          "thread": th, "desc": str(desc)[:200]})

    def _fmt(d, limit):
        rows = sorted(d.items(), key=lambda kv: kv[1][1], reverse=True)[:limit]
        return [{"name": k, "count": v[0], "ms": round(v[1], 2)} for k, v in rows]

    total_ms = 0.0
    if events:
        total_ms = (max(e[1] + e[2] for e in events) - min(e[1] for e in events)) / 1000.0
    return {
        "event_count": n,
        "events_scanned": scanned,
        "scan_truncated": scanned < n,
        "wall_span_ms": round(total_ms, 2),
        "by_category": _fmt(by_cat, top),
        "top_level": _fmt(top_level, top),
        "by_name_inclusive": _fmt(by_name, top),
        "longest_events": long_rows,
    }


@command()
def perf_profile_start(buffer_mb=100, instrument_mel=False):
    """Profiler の記録を開始する。以降ユーザーが Maya で手作業(選択など)し、perf_profile_stop で集計。
    instrument_mel=True で MEL プロシージャ(scriptJob のコールバック等)もイベントとして記録する。"""
    try:
        cmds.profiler(bufferSize=int(buffer_mb))
    except Exception:
        pass
    try:
        cmds.profiler(instrumentMel=bool(instrument_mel))
    except Exception:
        pass
    cmds.profiler(reset=True)
    cmds.profiler(sampling=True)
    return {"sampling": bool(cmds.profiler(q=True, sampling=True)), "started_at": time.time()}


@command()
def perf_profile_stop(max_events=30000, top=30, save=True):
    """Profiler の記録を停止して集計する。save=True で %TEMP%/plsmcp_profile.txt にも書き出す(Profiler ウィンドウで開ける)。"""
    cmds.profiler(sampling=False)
    try:
        cmds.profiler(instrumentMel=False)
    except Exception:
        pass
    out = _aggregate(max_events=max_events, top=top)
    if save:
        path = os.path.join(tempfile.gettempdir(), "plsmcp_profile.txt").replace("\\", "/")
        try:
            cmds.profiler(output=path)
            out["saved"] = path
        except Exception as e:
            out["saved"] = None
            out["save_error"] = str(e)
    return out


def _time_select(target, repeat, refresh):
    times = []
    for _ in range(repeat):
        cmds.select(clear=True)
        if refresh:
            cmds.refresh(force=True)
        t0 = time.perf_counter()
        cmds.select(target, r=True)
        if refresh:
            cmds.refresh(force=True)
        times.append(round(time.perf_counter() - t0, 4))
    return times


@command()
def perf_profile_selection(target=None, repeat=3, refresh=True, test_expression=True,
                           max_events=30000, top=30):
    """select+refresh を自動計測する。target 省略時は現在の選択、それも無ければ最初のメッシュ。
    test_expression=True なら全 expression を一時的に HasNoEffect にして再計測し、終了後に必ず戻す。"""
    if not target:
        sel = cmds.ls(sl=True, long=True)
        if sel:
            target = sel[0]
        else:
            meshes = cmds.ls(type="mesh", long=True) or []
            if meshes:
                target = cmds.listRelatives(meshes[0], p=True, f=True)[0]
    if not target:
        return {"error": "対象がありません。Maya で何か選択するか target を指定してください"}
    target = require_node(target)
    prev_sel = cmds.ls(sl=True, long=True) or []

    res = {"target": target, "evaluation_mode": _eval_mode(), "viewport_renderer": _renderer()}
    res["select_times_sec"] = _time_select(target, repeat, refresh)

    cmds.profiler(reset=True)
    cmds.select(clear=True)
    if refresh:
        cmds.refresh(force=True)
    cmds.profiler(sampling=True)
    cmds.select(target, r=True)
    if refresh:
        cmds.refresh(force=True)
    cmds.profiler(sampling=False)
    res["profiler"] = _aggregate(max_events=max_events, top=top)

    exprs = cmds.ls(type="expression") or []
    if test_expression and exprs:
        saved = {}
        try:
            for e in exprs:
                saved[e] = cmds.getAttr(e + ".nodeState")
                cmds.setAttr(e + ".nodeState", 1)  # HasNoEffect
            res["select_times_sec_expressions_off"] = _time_select(target, repeat, refresh)
        finally:
            for e, v in saved.items():
                try:
                    cmds.setAttr(e + ".nodeState", v)
                except Exception:
                    pass
        res["expressions_tested"] = exprs

    try:
        if prev_sel:
            cmds.select(prev_sel, r=True)
        else:
            cmds.select(clear=True)
    except Exception:
        pass
    return res


@command()
def perf_profile_file_head(path=None, lines=60):
    """Profiler 出力ファイルの先頭を返す(フォーマット確認用)。path 省略時は perf_profile_stop の保存先。"""
    path = path or os.path.join(tempfile.gettempdir(), "plsmcp_profile.txt")
    out = []
    size = os.path.getsize(path)
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for i, line in enumerate(fh):
            if i >= lines:
                break
            out.append(line.rstrip("\n")[:300])
    return {"path": path, "bytes": size, "head": out}


@command()
def perf_profile_file_sections(path=None, context=4, max_hits=20):
    """Profiler 出力ファイル内の '#' で始まるセクション見出しと、その直後の数行を返す。"""
    path = path or os.path.join(tempfile.gettempdir(), "plsmcp_profile.txt")
    hits = []
    pending = 0
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for i, line in enumerate(fh):
            if line.startswith("#"):
                if len(hits) >= max_hits:
                    break
                hits.append({"line": i, "header": line.rstrip("\n")[:300], "after": []})
                pending = context
            elif pending > 0 and hits:
                hits[-1]["after"].append(line.rstrip("\n")[:300])
                pending -= 1
            if i > 5000 and not pending and len(hits) >= 3:
                break
    return {"path": path, "sections": hits}


@command()
def perf_profile_analyze(path=None, parent=None, top=40, max_lines=6000000):
    """Profiler 出力ファイル(perf_profile_stop の保存先)を解析する。
    inclusive/self 時間の上位、トップレベルイベント、parent 指定時はその直下の子イベント内訳と
    Extra comment(ノード名等)別の内訳を返す。数百万イベントでも1回で読む。"""
    path = path or os.path.join(tempfile.gettempdir(), "plsmcp_profile.txt")
    names = {}
    cats = []
    incl = collections.defaultdict(lambda: [0, 0.0])
    self_t = collections.defaultdict(lambda: [0, 0.0])
    top_lv = collections.defaultdict(lambda: [0, 0.0])
    child = collections.defaultdict(lambda: [0, 0.0])      # parent 直下の子(name)
    child_extra = collections.defaultdict(lambda: [0, 0.0])  # parent 配下(全深さ)の extra comment
    child_self = collections.defaultdict(lambda: [0, 0.0])   # parent 配下(全深さ)の self time
    parent_instances = []
    stacks = collections.defaultdict(list)  # thread -> [(end, name, self_accum_ref, is_parent_or_inside)]
    t_min, t_max = None, 0
    n_events = 0
    in_events = False
    t0 = time.perf_counter()
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for i, line in enumerate(fh):
            if i > max_lines:
                break
            if not in_events:
                if line.startswith("@"):
                    k, _, v = line.partition(" = ")
                    names[k.strip()] = v.rstrip("\n")
                elif line.startswith("#Event time"):
                    in_events = True
                elif i == 2:
                    cats = line.rstrip("\n").split("\t")
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 7:
                continue
            try:
                st = int(parts[0]); dur = int(parts[4]); th = parts[6]
            except ValueError:
                continue
            name = names.get(parts[1], parts[1])
            extra = names.get(parts[2], parts[2])
            end = st + dur
            n_events += 1
            if t_min is None or st < t_min:
                t_min = st
            if end > t_max:
                t_max = end
            ms = dur / 1000.0
            stack = stacks[th]
            # 終了済みの親をポップ
            while stack and stack[-1][0] <= st:
                stack.pop()
            inside = bool(stack and stack[-1][3])
            is_parent = bool(parent and name == parent)
            incl[name][0] += 1
            incl[name][1] += ms
            self_t[name][0] += 1
            self_t[name][1] += ms
            if stack:
                pname = stack[-1][1]
                self_t[pname][1] -= ms
                if parent and stack[-1][1] == parent and stack[-1][3] == 2:
                    child[name][0] += 1
                    child[name][1] += ms
                if inside:
                    child_self[name][1] += ms
                    child_self[name][0] += 1
                    if pname in child_self:
                        child_self[pname][1] -= ms
            else:
                top_lv[name][0] += 1
                top_lv[name][1] += ms
            if is_parent:
                parent_instances.append(ms)
            if inside or is_parent:
                if extra and extra != "(null)":
                    child_extra[extra + " [" + name + "]"][0] += 1
                    child_extra[extra + " [" + name + "]"][1] += ms
            stack.append((end, name, None, 2 if is_parent else (1 if inside else 0)))

    def _fmt(d, limit):
        rows = sorted(d.items(), key=lambda kv: kv[1][1], reverse=True)[:limit]
        return [{"name": k, "count": v[0], "ms": round(v[1], 2)} for k, v in rows]

    out = {
        "path": path,
        "events": n_events,
        "wall_span_sec": round(((t_max - (t_min or 0)) / 1e6), 2),
        "parse_sec": round(time.perf_counter() - t0, 1),
        "top_level": _fmt(top_lv, top),
        "self_time": _fmt(self_t, top),
        "inclusive": _fmt(incl, top),
    }
    if parent:
        parent_instances.sort(reverse=True)
        out["parent"] = parent
        out["parent_count"] = len(parent_instances)
        out["parent_total_ms"] = round(sum(parent_instances), 1)
        out["parent_longest_ms"] = [round(x, 1) for x in parent_instances[:10]]
        out["children_direct"] = _fmt(child, top)
        out["descendants_self"] = _fmt(child_self, top)
        out["descendants_by_extra"] = _fmt(child_extra, top)
    return out


@command()
def perf_qt_inventory(limit=60):
    """Maya の Qt 側で動いているものを棚卸しする: 表示中トップレベルウィンドウ、稼働中 QTimer(間隔・親)、
    Maya 標準以外のウィジェット数。Profiler で QtPaint/QtTimer が支配的なときに犯人を絞る用。"""
    try:
        from PySide6 import QtCore, QtWidgets
    except ImportError:
        from PySide2 import QtCore, QtWidgets
    app = QtWidgets.QApplication.instance()
    wins = []
    for w in app.topLevelWidgets():
        try:
            if not w.isVisible():
                continue
            wins.append({
                "class": type(w).__name__, "module": type(w).__module__,
                "objectName": w.objectName(), "title": w.windowTitle()[:80],
                "children": len(w.findChildren(QtWidgets.QWidget)),
            })
        except Exception:
            pass
    timers = []
    seen = set()
    for w in app.topLevelWidgets():
        for t in w.findChildren(QtCore.QTimer):
            if id(t) in seen:
                continue
            seen.add(id(t))
            try:
                if not t.isActive():
                    continue
                p = t.parent()
                timers.append({
                    "interval_ms": t.interval(), "singleShot": t.isSingleShot(),
                    "objectName": t.objectName(),
                    "parent": "{}({})".format(type(p).__name__, p.objectName()) if p else None,
                    "parent_module": type(p).__module__ if p else None,
                    "window": "{}({})".format(type(w).__name__, w.objectName()),
                })
            except Exception:
                pass
    timers.sort(key=lambda d: d["interval_ms"])
    mods = collections.Counter()
    for w in app.allWidgets():
        m = type(w).__module__
        if not (m.startswith("PySide") or m.startswith("shiboken") or m.startswith("maya")):
            mods[m + "." + type(w).__name__] += 1
    return {
        "visible_toplevel_windows": wins[:limit],
        "active_timers": timers[:limit],
        "active_timers_total": len(timers),
        "non_maya_widget_classes": mods.most_common(limit),
        "all_widgets": len(app.allWidgets()),
    }


_QT_TRACE = {"filter": None, "counts": None, "started": 0.0}


def _qt():
    try:
        from PySide6 import QtCore, QtWidgets
    except ImportError:
        from PySide2 import QtCore, QtWidgets
    return QtCore, QtWidgets


@command()
def perf_qt_trace_start(kinds=None):
    """Qt イベントを受信オブジェクト別に数え始める(Paint/Timer/UpdateRequest/WindowActivate 等)。
    perf_qt_trace_stop で集計。どのウィジェットが再描画・タイマーを大量に発生させているか特定する用。"""
    QtCore, QtWidgets = _qt()
    ev = QtCore.QEvent.Type
    want = {}
    for k in (kinds or ["Paint", "Timer", "UpdateRequest", "WindowActivate", "WindowDeactivate",
                        "MetaCall", "PaletteChange", "Show", "Hide", "LayoutRequest", "MouseMove"]):
        if hasattr(ev, k):
            want[getattr(ev, k)] = k
    counts = collections.Counter()

    class _F(QtCore.QObject):
        def eventFilter(self, obj, event):
            t = event.type()
            if t in want:
                try:
                    name = "{}.{}({})#{}".format(type(obj).__module__, type(obj).__name__, obj.objectName(), id(obj))
                    win = obj.window() if hasattr(obj, "window") else None
                    wname = "{}({})".format(type(win).__name__, win.objectName()) if win is not None else "-"
                except Exception:
                    name, wname = str(type(obj)), "-"
                counts[(want[t], wname, name)] += 1
            return False

    if _QT_TRACE["filter"] is not None:
        perf_qt_trace_stop()
    f = _F()
    QtWidgets.QApplication.instance().installEventFilter(f)
    _QT_TRACE.update({"filter": f, "counts": counts, "started": time.time()})
    return {"tracing": True, "kinds": sorted(want.values())}


@command()
def perf_qt_trace_stop(top=40):
    """perf_qt_trace_start の集計を止めて、イベント種別×ウィンドウ×ウィジェットの上位を返す。"""
    QtCore, QtWidgets = _qt()
    f = _QT_TRACE.get("filter")
    if f is None:
        return {"error": "perf_qt_trace_start が呼ばれていません"}
    QtWidgets.QApplication.instance().removeEventFilter(f)
    counts = _QT_TRACE["counts"]
    elapsed = max(time.time() - _QT_TRACE["started"], 1e-6)
    _QT_TRACE.update({"filter": None, "counts": None})
    by_kind = collections.Counter()
    by_window = collections.Counter()
    for (k, w, n), c in counts.items():
        by_kind[k] += c
        by_window[(k, w)] += c
    return {
        "elapsed_sec": round(elapsed, 1),
        "by_kind_per_sec": {k: round(c / elapsed, 1) for k, c in by_kind.most_common()},
        "by_kind_window": [{"kind": k, "window": w, "count": c} for (k, w), c in by_window.most_common(top)],
        "by_widget": [{"kind": k, "window": w, "widget": n, "count": c}
                      for (k, w, n), c in counts.most_common(top)],
    }


@command()
def perf_qt_graphics_views():
    """QGraphicsView/QGraphicsScene の一覧(所属ウィンドウ・モジュール・表示状態・アイテム数)。
    Profiler/トレースで QGraphicsScene の MetaCall が大量に出るときに、どのツールのシーンか特定する用。"""
    QtCore, QtWidgets = _qt()
    app = QtWidgets.QApplication.instance()
    out = []
    for v in app.allWidgets():
        if not isinstance(v, QtWidgets.QGraphicsView):
            continue
        try:
            sc = v.scene()
            win = v.window()
            # 親をたどって最初の非Qt標準クラスを記録(どのツールか)
            owner = None
            p = v
            while p is not None:
                m = type(p).__module__
                if not m.startswith("PySide") and not m.startswith("shiboken"):
                    owner = "{}.{}({})".format(m, type(p).__name__, p.objectName())
                    break
                p = p.parent()
            chain = []
            p = v.parent()
            while p is not None and len(chain) < 12:
                chain.append("{}({})".format(type(p).__name__, p.objectName()))
                p = p.parent()
            out.append({
                "view": "{}.{}({})".format(type(v).__module__, type(v).__name__, v.objectName()),
                "owner": owner,
                "ancestors": chain,
                "window": "{}({}) '{}'".format(type(win).__name__, win.objectName(), win.windowTitle()[:40]),
                "visible": v.isVisible(),
                "viewport_update_mode": str(v.viewportUpdateMode()),
                "scene": None if sc is None else "{}.{}({})".format(type(sc).__module__, type(sc).__name__, sc.objectName()),
                "scene_items": None if sc is None else len(sc.items()),
                "scene_id": None if sc is None else id(sc),
            })
        except Exception as e:
            out.append({"view": str(type(v)), "error": str(e)})
    return {"graphics_views": out, "total": len(out)}


@command()
def perf_qt_scenes(limit=40):
    """Python 側から到達できる全 QGraphicsScene(ビューに繋がっていない孤立シーン含む)を gc 経由で列挙する。
    親・ビュー数・アイテム数・アイテムのモジュール・シーン内のアニメーション/タイマーの有無を返す。"""
    import gc
    QtCore, QtWidgets = _qt()
    out = []
    for o in gc.get_objects():
        try:
            if not isinstance(o, QtWidgets.QGraphicsScene):
                continue
        except Exception:
            continue
        try:
            items = o.items()
            mods = collections.Counter(type(i).__module__ + "." + type(i).__name__ for i in items[:2000])
            p = o.parent()
            views = o.views()
            timers = [t for t in o.findChildren(QtCore.QTimer)]
            anims = []
            try:
                from PySide6 import QtCore as _qc
                anims = o.findChildren(_qc.QAbstractAnimation)
            except Exception:
                pass
            out.append({
                "scene_id": id(o),
                "class": type(o).__module__ + "." + type(o).__name__,
                "parent": "{}.{}({})".format(type(p).__module__, type(p).__name__, p.objectName()) if p else None,
                "views": len(views),
                "view_visible": any(v.isVisible() for v in views) if views else None,
                "items": len(items),
                "item_classes": mods.most_common(6),
                "child_timers_active": sum(1 for t in timers if t.isActive()),
                "child_animations_running": sum(1 for a in anims if a.state() == a.State.Running) if anims else 0,
                "py_referrers": [type(r).__name__ for r in gc.get_referrers(o)[:6]],
            })
        except Exception as e:
            out.append({"scene_id": id(o), "error": str(e)})
    out.sort(key=lambda d: d.get("views", 0))
    return {"scenes": out[:limit], "total": len(out)}


@command(mutating=False)
def perf_ui_toggle(name, visible=False):
    """workspaceControl(ドッキングUI)を一時的に閉じる/復元して、負荷の原因切り分けに使う。
    例: NEXDockControl(モデリングツールキット), AttributeEditor, ChannelBoxLayerEditor, Outliner。"""
    if not cmds.workspaceControl(name, q=True, exists=True):
        return {"name": name, "exists": False}
    errors = []
    for kw in ([{"restore": True}] if visible else [{"close": True}, {"visible": False}, {"collapse": True}]):
        try:
            cmds.workspaceControl(name, e=True, **kw)
            break
        except Exception as e:
            errors.append("{}: {}".format(kw, e))
    else:
        if visible:
            try:
                cmds.workspaceControl(name, e=True, visible=True)
            except Exception as e:
                errors.append(str(e))
    return {"name": name, "exists": True, "visible": cmds.workspaceControl(name, q=True, visible=True),
            "errors": errors}


@command()
def perf_ui_list(visible_only=True):
    """存在する workspaceControl の一覧(表示状態・フローティング)。"""
    out = []
    for c in cmds.lsUI(type="workspaceControl") or []:
        try:
            v = cmds.workspaceControl(c, q=True, visible=True)
            if visible_only and not v:
                continue
            out.append({"name": c, "visible": v,
                        "floating": cmds.workspaceControl(c, q=True, floating=True),
                        "label": cmds.workspaceControl(c, q=True, label=True)})
        except Exception:
            pass
    return {"controls": out, "total": len(out)}


def _model_panel_widget():
    """アクティブなモデルパネルの QWidget を返す。"""
    QtCore, QtWidgets = _qt()
    import maya.OpenMayaUI as omui
    try:
        import shiboken6 as shiboken
    except ImportError:
        import shiboken2 as shiboken
    panel = cmds.getPanel(withFocus=True)
    if not panel or cmds.getPanel(typeOf=panel) != "modelPanel":
        vis = cmds.getPanel(visiblePanels=True) or []
        panels = [p for p in vis if cmds.getPanel(typeOf=p) == "modelPanel"]
        panel = panels[0] if panels else None
    if not panel:
        return None, None
    ptr = omui.MQtUtil.findControl(panel)
    if not ptr:
        return panel, None
    w = shiboken.wrapInstance(int(ptr), QtWidgets.QWidget)
    # 実際に描画している子 = 表示中で面積最大のリーフ寄りウィジェット
    best, best_area = w, 0
    for c in w.findChildren(QtWidgets.QWidget):
        if not c.isVisible() or isinstance(c, (QtWidgets.QMenuBar, QtWidgets.QToolBar)):
            continue
        area = c.width() * c.height()
        if area > best_area:
            best, best_area = c, area
    return panel, best


@command()
def perf_mousemove_bench(moves=30, tool=None):
    """ビューポートに合成マウス移動イベントを送り、1回あたりの処理時間(ms)を測る。
    ユーザー操作なしで『マウス移動が重い』を再現・比較する用。tool に 'moveSuperContext' 等を渡すと
    そのツールに切り替えて計測し、終了後に元へ戻す。"""
    QtCore, QtWidgets, QtGui = None, None, None
    try:
        from PySide6 import QtCore, QtWidgets, QtGui
    except ImportError:
        from PySide2 import QtCore, QtWidgets, QtGui
    panel, w = _model_panel_widget()
    if w is None:
        return {"error": "モデルパネルの QWidget が見つかりません", "panel": panel}
    prev_tool = cmds.currentCtx()
    if tool:
        cmds.setToolTo(tool)
    app = QtWidgets.QApplication.instance()
    rect = w.rect()
    times = []
    try:
        for i in range(int(moves)):
            x = rect.width() * (0.2 + 0.6 * (i % 10) / 10.0)
            y = rect.height() * (0.3 + 0.4 * ((i // 10) % 3) / 3.0)
            pos = QtCore.QPointF(x, y)
            gpos = QtCore.QPointF(w.mapToGlobal(pos.toPoint()))
            ev = QtGui.QMouseEvent(QtCore.QEvent.Type.MouseMove, pos, gpos,
                                   QtCore.Qt.MouseButton.NoButton, QtCore.Qt.MouseButton.NoButton,
                                   QtCore.Qt.KeyboardModifier.NoModifier)
            t0 = time.perf_counter()
            app.sendEvent(w, ev)
            app.processEvents()
            times.append((time.perf_counter() - t0) * 1000.0)
    finally:
        if tool:
            cmds.setToolTo(prev_tool)
    times_sorted = sorted(times)
    return {
        "panel": panel, "widget": "{}({})".format(type(w).__name__, w.objectName()),
        "tool": tool or prev_tool, "moves": len(times),
        "ms_median": round(times_sorted[len(times) // 2], 2),
        "ms_mean": round(sum(times) / len(times), 2),
        "ms_max": round(times_sorted[-1], 2),
        "ms_first5": [round(t, 1) for t in times[:5]],
    }


@command()
def perf_time_editor_info():
    """Time Editor の規模(コンポジション/トラック/クリップ数)と関連設定。重さの見当付け用。"""
    info = {}
    for t in ("timeEditor", "timeEditorTracks", "timeEditorClip", "timeEditorAnimSource", "timeEditorInterpolator"):
        info[t] = len(cmds.ls(type=t) or [])
    try:
        info["compositions"] = cmds.timeEditorComposition(q=True, allCompositions=True) or []
        info["active_composition"] = cmds.timeEditorComposition(q=True, active=True)
    except Exception as e:
        info["composition_error"] = str(e)
    try:
        info["panel_exists"] = cmds.workspaceControl("timeEditorPanel1Window", q=True, exists=True)
    except Exception:
        pass
    return info


_PY_PROF = {"prof": None, "started": 0.0}


@command()
def perf_py_profile_start():
    """メインスレッドの Python コード全体を cProfile で記録し始める(ツール群のコールバック・イベントフィルタ含む)。
    ユーザーが操作した後に perf_py_profile_stop で集計。Profiler に名前が出ない『Python 側の重さ』を特定する用。"""
    import cProfile
    if _PY_PROF["prof"] is not None:
        try:
            _PY_PROF["prof"].disable()
        except Exception:
            pass
    prof = cProfile.Profile()
    try:
        prof.enable()
    except ValueError:
        # plugins 再読み込みで参照を失った旧プロファイラが残っている場合
        import sys
        sys.setprofile(None)
        mon = getattr(sys, "monitoring", None)
        if mon is not None:
            try:
                mon.set_events(mon.PROFILER_ID, 0)
                mon.free_tool_id(mon.PROFILER_ID)
            except Exception:
                pass
        prof = cProfile.Profile()
        prof.enable()
    _PY_PROF.update({"prof": prof, "started": time.time()})
    return {"profiling": True}


@command()
def perf_py_profile_stop(top=30, callers_of=None, exclude_self=True):
    """cProfile を止めて、累積時間の上位関数と、callers_of(例: 'currentTime')の呼び出し元を返す。"""
    import pstats
    import io
    prof = _PY_PROF.get("prof")
    if prof is None:
        return {"error": "perf_py_profile_start が呼ばれていません"}
    prof.disable()
    _PY_PROF["prof"] = None
    elapsed = time.time() - _PY_PROF["started"]
    st = pstats.Stats(prof)
    rows = []
    for (fn, ln, name), (cc, nc, tt, ct, callers) in st.stats.items():
        if exclude_self and ("plsmcp_maya" in fn or "plsmcp_plugin" in fn):
            continue
        rows.append({"func": "{}:{}({})".format(fn.replace("\\", "/").split("/")[-1], ln, name),
                     "file": fn, "calls": nc, "tottime_ms": round(tt * 1000, 1), "cumtime_ms": round(ct * 1000, 1)})
    by_cum = sorted(rows, key=lambda r: r["cumtime_ms"], reverse=True)[:top]
    by_tot = sorted(rows, key=lambda r: r["tottime_ms"], reverse=True)[:top]
    out = {"elapsed_sec": round(elapsed, 1), "functions": len(rows), "by_cumtime": by_cum, "by_tottime": by_tot}
    if callers_of:
        buf = io.StringIO()
        st.stream = buf
        try:
            st.print_callers(callers_of)
        except Exception as e:
            buf.write(str(e))
        out["callers_of"] = buf.getvalue()[-6000:]
    return out


@command()
def perf_hotpatch_animpicker():
    """mGear Anim Picker の maya_handlers.py を再読み込みし、稼働中の __SELECTION__ に新クラスを適用する
    (Maya を再起動せずに is_selected 高速化パッチを有効にする用)。"""
    import importlib
    from mgear.anim_picker import handlers
    from mgear.anim_picker.handlers import maya_handlers
    importlib.reload(maya_handlers)
    sel = handlers.__SELECTION__
    sel.__class__ = maya_handlers.SelectionCheck
    if not hasattr(sel, "_names"):
        sel._names = set()
    sel.update()
    return {"patched": True, "class": maya_handlers.SelectionCheck.__module__,
            "has_fast_lookup": hasattr(sel, "_names"), "file": maya_handlers.__file__}


@command()
def perf_bench_ls(node_type="timeSliderBookmark", repeat=20):
    """cmds.ls(type=...) の所要時間を実測する(ツールのポーリング負荷の見積もり用)。"""
    times = []
    n = 0
    for _ in range(int(repeat)):
        t0 = time.perf_counter()
        r = cmds.ls(type=node_type) or []
        times.append((time.perf_counter() - t0) * 1000.0)
        n = len(r)
    t0 = time.perf_counter()
    everything = cmds.ls(long=True) or []
    all_ms = (time.perf_counter() - t0) * 1000.0
    kinds = collections.Counter(cmds.nodeType(x) for x in everything[:200000])
    times.sort()
    return {"type": node_type, "found": n, "ms_median": round(times[len(times) // 2], 3),
            "ms_max": round(times[-1], 3), "ls_all_long_ms": round(all_ms, 1),
            "total_nodes": len(everything), "top_types": kinds.most_common(15)}
