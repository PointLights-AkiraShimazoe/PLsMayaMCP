# -*- coding: utf-8 -*-
"""専用 Maya（maya_launch で起動した AI 用の Maya）の補助（0.3.6, V2K-MCP-SAFEMODE）。

- apply_safety(): Maya の安全確認を「確認」→「拒否」にし、専用の導入先を信頼する。
  確認画面は人の画面に出て誰も答えないため、メインスレッドが止まって外から閉じられなくなる。
  安全確認そのものは有効のまま。信頼されていない場所のプラグイン等は、止まらずにエラーで返る。
  サーバが写しの userPrefs.mel にも同じ設定を書く。ここは起動後の念押し（非 ASCII のパスもここで足す）。
- trust_path(path): 場所を信頼済みに足す（その下の階層も含む。この Maya の間だけ有効）。
- prefer_dev(scripts_dir, packages): 検証したい版を、人の導入版より先に import させる。
- prefer_modules(): maya_launch(module_paths=...) のモジュールについて、起動後に prefer_dev を自動で行う。
  人のワークスペースのパネル復元（uiScript）が人の導入版の場所を sys.path の先頭に入れて import するため、
  モジュールの読み込み順だけでは検証版が import されないことがある（2026-11-18 実機で確認）。
"""
import os
import sys

SAFE_ASK_TO_DENY = ("TrustCenterPathAction", "SafeModeDefaultCommandsAction",
                    "SafeModeDefaultBuiltinAction", "SafeModeDefaultImportAction")
ALLOW = "SafeModeAllowedlistPaths"


def _norm(p):
    return os.path.abspath(os.path.expanduser(str(p))).replace("\\", "/").rstrip("/")


def trusted_paths():
    from maya import cmds
    if not cmds.optionVar(exists=ALLOW):
        return []
    v = cmds.optionVar(q=ALLOW)
    return list(v) if isinstance(v, (list, tuple)) else [v]


def trust_path(path):
    """path を Maya の信頼済みの場所に足す（下の階層も含む）。足した時 True。"""
    from maya import cmds
    p = _norm(path)
    have = {_norm(x).lower() for x in trusted_paths() if x}
    if p.lower() in have:
        return False
    cmds.optionVar(sva=(ALLOW, p))
    return True


def apply_safety():
    """専用 Maya の安全確認の設定（確認→拒否、userSetup の変更確認なし、専用の導入先と指定の場所を信頼）。"""
    from maya import cmds
    for name in SAFE_ASK_TO_DENY:
        cmds.optionVar(iv=(name, 2))
    cmds.optionVar(iv=("SafeModeUserSetupHashOption", 0))
    paths = [os.environ.get("MAYA_APP_DIR")] + os.environ.get("PLSMCP_TRUSTED_PATHS", "").split(";")
    added = [p for p in paths if p and p.strip() and trust_path(p)]
    try:
        om = stop_official_mcp()
    except Exception as e:              # 公式 MCP の無い版・止められない時も、ほかの安全設定は済ませる
        om = {"error": str(e)}
    return {"deny": list(SAFE_ASK_TO_DENY), "trusted_added": added, "official_mcp": om}


def official_mcp_state():
    """Autodesk の公式 MCP（Maya 2027.3 以降の mcpBridge）の状態。無い版では available=False。"""
    from maya import cmds, mel
    st = {"available": bool(mel.eval('exists "mcpBridge"')),
          "enabled_pref": cmds.optionVar(q="mcpBridgeEnabled") if cmds.optionVar(exists="mcpBridgeEnabled") else None}
    if st["available"]:
        try:
            st["open"] = bool(mel.eval("mcpBridge -q"))
        except Exception:
            st["open"] = None
    return st


def stop_official_mcp():
    """0.3.9: 専用 Maya では公式 MCP を開かない（PLSMCP_DEDICATED_OFFICIAL_MCP=keep の時は触らない）。
    開いていると、公式 MCP のクライアントが使用権を通らずにこの Maya を操作でき、
    スクリプトの承認の画面（答える人がいない）でメインスレッドが止まるため。"""
    if (os.environ.get("PLSMCP_DEDICATED_OFFICIAL_MCP") or "off").strip().lower() == "keep":
        return {"action": "keep"}
    from maya import cmds, mel
    if cmds.optionVar(exists="mcpBridgeEnabled"):
        cmds.optionVar(iv=("mcpBridgeEnabled", 0))
    if cmds.optionVar(exists="mcpBridgeSavedToken"):
        cmds.optionVar(sv=("mcpBridgeSavedToken", ""))
    st = official_mcp_state()
    if st.get("open"):
        try:
            mel.eval("mcpBridge -close")      # 起動時に開いてしまった時だけ閉じる（開いていない時は呼ばない）
            st["closed"] = not bool(mel.eval("mcpBridge -q"))
        except Exception as e:
            st["close_error"] = str(e)
    st["action"] = "off"
    return st


_DEV = {}      # 検証版から読むトップレベルのパッケージ名 → scripts フォルダ


class _DevFinder(object):
    """_DEV にある名前は、sys.path の順に関係なく検証版の scripts から読む（0.3.6）。
    人のワークスペースのパネル復元などが、後から人の導入版の場所を sys.path の先頭に入れても負けない。"""

    @classmethod
    def find_spec(cls, name, path=None, target=None):
        if "." in name:
            return None                      # 下の階層はパッケージの __path__（検証版）から見つかる
        d = _DEV.get(name)
        if not d:
            return None
        import importlib.machinery
        return importlib.machinery.PathFinder.find_spec(name, [d])

    @classmethod
    def invalidate_caches(cls):
        pass


def _install_finder():
    if not any(f is _DevFinder for f in sys.meta_path):
        sys.meta_path.insert(0, _DevFinder)


def prefer_dev(scripts_dir, packages=(), plugin_dirs=()):
    """検証したい版（scripts_dir）を先に読む。packages は sys.path の順に関係なく必ず scripts_dir から読み、
    別の場所から読み込み済みのものは外す（次の import で検証版）。plugin_dirs は信頼済みにする。
    起動前に分かっているなら maya_launch(module_paths=[...]) の方が確実（.mod ごと先に読まれ、これも自動で行う）。"""
    import importlib
    d = os.path.abspath(scripts_dir)
    if not os.path.isdir(d):
        raise RuntimeError("フォルダがありません: {}".format(d))
    key = os.path.normcase(d)
    sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.abspath(p)) != key]
    sys.path.insert(0, d)
    purged = []
    for pkg in packages or ():
        _DEV[pkg] = d
        for name in list(sys.modules):
            if name == pkg or name.startswith(pkg + "."):
                f = getattr(sys.modules[name], "__file__", None) or ""
                if f and os.path.normcase(os.path.abspath(f)).startswith(key + os.sep):
                    continue                 # 既に検証版
                sys.modules.pop(name, None)
                purged.append(name)
    if packages:
        _install_finder()
    importlib.invalidate_caches()
    trusted = [p for p in plugin_dirs or () if trust_path(p)]
    return {"sys_path0": d, "purged": purged, "trusted_added": trusted}


STATE = {}


def _packages_in(scripts_dir):
    names = []
    for n in sorted(os.listdir(scripts_dir)):
        p = os.path.join(scripts_dir, n)
        if os.path.isdir(p) and os.path.isfile(os.path.join(p, "__init__.py")):
            names.append(n)
        elif n.endswith(".py") and n != "userSetup.py":
            names.append(n[:-3])
    return names


def _env_module_paths():
    """PLSMCP_MODULE_PATHS。無ければ信頼済みの場所のうち専用の写し以外（0.3.6 初版のサーバ向け）。"""
    v = os.environ.get("PLSMCP_MODULE_PATHS")
    if v is not None:
        return v.split(";")
    app = os.path.normcase(os.path.abspath(os.environ.get("MAYA_APP_DIR") or os.sep + "nonexistent"))
    return [p for p in os.environ.get("PLSMCP_TRUSTED_PATHS", "").split(";")
            if p.strip() and not os.path.normcase(os.path.abspath(p)).startswith(app)]


def prefer_modules(module_paths=None):
    """module_paths（既定は PLSMCP_MODULE_PATHS）にあるモジュールの scripts を sys.path の先頭に置き、
    別の場所から読み込み済みの同名パッケージを外す（次の import で検証版が読まれる）。
    既に開いているパネルは古いコードのまま。開き直すと検証版になる。"""
    from maya import cmds
    if module_paths is None:
        module_paths = _env_module_paths()
    roots = [os.path.normcase(os.path.abspath(p)) for p in module_paths if p and p.strip()]
    out = {"modules": [], "purged": [], "conflicts": []}
    if not roots:
        STATE["prefer_modules"] = out
        return out
    for name in cmds.moduleInfo(listModules=True) or []:
        try:
            mpath = os.path.abspath(cmds.moduleInfo(path=True, moduleName=name))
        except Exception:
            continue
        if not any(os.path.normcase(mpath).startswith(r) for r in roots):
            continue
        scripts = os.path.join(mpath, "scripts")
        if not os.path.isdir(scripts):
            continue
        key = os.path.normcase(scripts)
        pkgs = _packages_in(scripts)
        for pkg in pkgs:
            m = sys.modules.get(pkg)
            f = getattr(m, "__file__", None) or ""
            if m is not None and not os.path.normcase(os.path.abspath(f)).startswith(key):
                out["conflicts"].append({"package": pkg, "was": f})
        res = prefer_dev(scripts, packages=pkgs)
        out.setdefault("packages", []).extend(pkgs)
        out["modules"].append({"name": name, "scripts": scripts})
        out["purged"] += res["purged"]
    STATE["prefer_modules"] = out
    return out
