# -*- coding: utf-8 -*-
"""安全層: 任意コードの静的検査とファイルパス制限。

注意: これはサンドボックスではなく「事故防止の減速帯」。
悪意ある入力を完全に防ぐものではない。本当に守るべきデータがある環境では
PLSMCP_ALLOW_EXEC を有効にしないこと。
"""
import ast
import os
import re

from . import config

BLOCKED_MODULES = {
    "subprocess", "socket", "shutil", "ctypes", "multiprocessing", "webbrowser", "urllib", "http",
    "requests", "httpx", "ftplib", "smtplib", "telnetlib", "pickle", "marshal", "winreg",
    "_winapi", "pty", "signal",
}
BLOCKED_CALLS = {"eval", "exec", "compile", "__import__", "breakpoint", "input"}
BLOCKED_ATTRS = {
    # os / cmds の破壊的操作
    "system", "popen", "remove", "unlink", "rmdir", "removedirs", "rename", "replace", "kill",
    "execv", "execve", "execl", "execvp", "spawnv", "spawnl", "startfile", "sysFile", "quit",
    # サンドボックス脱出の常套句
    "__subclasses__", "__globals__", "__builtins__", "__code__", "__getattribute__", "__dict__",
}
# Maya 固有の危険パターン → 代替手段(abrahamADSK/maya-mcp の危険パターン検出に相当)
MAYA_PATTERNS = {
    "delete_all": "対象を絞らない cmds.delete() は禁止。node_delete で対象を明示してください",
    "undo_off": "cmds.undoInfo(state=False) / flushUndo は禁止。巻き戻しが効かなくなります",
    "file_destructive": "cmds.file(new/open/force) は禁止。scene_new / scene_open ツールを使ってください",
    "unload_plugin": "cmds.unloadPlugin は禁止。ノードが残っているとシーンが壊れます",
    "namespace_delete": "名前空間の中身ごと削除は禁止。namespace_list で確認し、対象を絞ってください",
    "quit": "cmds.quit は禁止です",
}

# 0.3.4 (2026-11-13 方針): 実作業で支障が出たものだけ緩める。
#   importlib は reload だけ許可（import_module 等で禁止モジュールを読み込む抜け道は塞いだまま）。
#   .rename / .replace は maya.cmds 系（cmds / mc / pm）のノード操作だけ許可（os.rename 等は禁止のまま）。
IMPORTLIB_ALLOWED = {"reload"}
MAYA_MODULE_NAMES = {"cmds", "mc", "pm"}
MAYA_ALLOWED_ATTRS = {"rename"}

MEL_BLOCKED = re.compile(r"\b(system|sysFile|quit|exec|popen|python|fopen|fwrite|fprint|deleteUI)\b")


class UnsafeCode(Exception):
    pass


def check_python(code):
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        raise UnsafeCode("構文エラー: {} (line {})".format(e.msg, e.lineno)) from None
    problems = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] in BLOCKED_MODULES:
                    problems.append("import {}".format(a.name))
                elif a.name.startswith("importlib."):
                    problems.append("import {}".format(a.name))
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] in BLOCKED_MODULES:
                problems.append("from {} import".format(node.module))
            elif (node.module or "").split(".")[0] == "importlib" and (
                    node.module != "importlib" or any(a.name not in IMPORTLIB_ALLOWED for a in node.names)):
                problems.append("from {} import {}".format(node.module, ",".join(a.name for a in node.names)))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in BLOCKED_CALLS:
            problems.append("{}()".format(node.func.id))
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                and node.value.id == "importlib" and node.attr not in IMPORTLIB_ALLOWED:
            problems.append("importlib.{}".format(node.attr))
        elif isinstance(node, ast.Attribute) and node.attr in BLOCKED_ATTRS:
            if not (node.attr in MAYA_ALLOWED_ATTRS and isinstance(node.value, ast.Name)
                    and node.value.id in MAYA_MODULE_NAMES):
                problems.append(".{}".format(node.attr))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
            # 書き込みモードの open を禁止(読み込みは許可)
            mode = None
            if len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                mode = node.args[1].value
            for kw in node.keywords:
                if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                    mode = kw.value.value
            if mode and any(c in str(mode) for c in "wax+"):
                problems.append("open(mode={!r})".format(mode))
    for key in _maya_problems(tree):
        problems.append(MAYA_PATTERNS[key])
    if problems:
        raise UnsafeCode(
            "安全検査で拒否: {}。専用ツール(scene_export 等)を使うか、ユーザーに手動実行を依頼してください".format(
                sorted(set(problems))))


def _maya_problems(tree):
    """maya.cmds の破壊的な使い方を検出する。"""
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        fn = node.func.attr
        kw = {k.arg: k.value for k in node.keywords}

        def truthy(*names):
            for n in names:
                v = kw.get(n)
                if isinstance(v, ast.Constant) and v.value:
                    return True
            return False

        if fn == "delete" and not node.args and not node.keywords:
            found.append("delete_all")
        elif fn == "delete" and len(node.args) == 1 and isinstance(node.args[0], ast.Call) \
                and getattr(node.args[0].func, "attr", "") == "ls" and not node.args[0].args:
            found.append("delete_all")
        elif fn == "undoInfo" and any(
                isinstance(v, ast.Constant) and v.value is False for k, v in kw.items() if k in ("state", "st")):
            found.append("undo_off")
        elif fn == "flushUndo":
            found.append("undo_off")
        elif fn == "file" and truthy("new", "open", "force", "f"):
            found.append("file_destructive")
        elif fn == "unloadPlugin":
            found.append("unload_plugin")
        elif fn == "namespace" and truthy("deleteNamespaceContent", "dnc"):
            found.append("namespace_delete")
        elif fn == "removeReference":
            found.append("file_destructive")
        elif fn == "quit":
            found.append("quit")
    return found


def check_mel(code):
    m = MEL_BLOCKED.search(code)
    if m:
        raise UnsafeCode("MEL 安全検査で拒否: '{}' は使用できません".format(m.group(1)))


def check_path(path, must_exist=False):
    """ALLOWED_ROOTS が設定されていればその配下のみ許可。"""
    if not path:
        raise ValueError("path が空です")
    norm = os.path.normcase(os.path.abspath(os.path.expandvars(path)))
    if config.ALLOWED_ROOTS:
        roots = [os.path.normcase(os.path.abspath(r)) for r in config.ALLOWED_ROOTS]
        if not any(norm == r or norm.startswith(r.rstrip("\\/") + os.sep) for r in roots):
            raise PermissionError("許可されていないパスです: {} (許可ルート: {})".format(path, config.ALLOWED_ROOTS))
    if must_exist and not os.path.exists(norm):
        raise FileNotFoundError("ファイルが存在しません: {}".format(path))
    return path
