# -*- coding: utf-8 -*-
"""script: コードを走らせる3経路。安全な順に並べてある。

1. script_run_approved  … スタジオが承認済みディレクトリに置いた .py の main() を呼ぶ(既定で可)
2. script_write_module  … AI が書いたコードを「ファイルとして」保存してから実行できる形にする
                          (diff・レビュー・再利用が効く。allow_exec が必要)
3. script_exec_python / mel … その場限りの任意コード実行(最終手段。allow_exec が必要)

GG_MayaMCP の「承認済みスクリプトの発見と実行」と chadrik/maya-mcp-server の write_module を
統合したもの。文字列 exec を第一手段にしないのが Maya 側実装の共通見解。
"""
import ast
import contextlib
import importlib.util
import io
import os
import re

from maya import cmds, mel

from ..registry import command, SETTINGS
from ..errors import InvalidParams

_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _dirs():
    return [d for d in SETTINGS.get("script_dirs", []) if d]


def _module_path(name, must_exist=True):
    if not _NAME_RE.match(name or ""):
        raise InvalidParams("スクリプト名は英数字とアンダースコアのみ: {}".format(name))
    for d in _dirs():
        p = os.path.join(d, name + ".py")
        if os.path.exists(p):
            return p
    if must_exist:
        raise InvalidParams("承認済みスクリプトが見つかりません: {}".format(name),
                            hint="script_list_approved で一覧を確認してください(探索先: {})".format(_dirs()))
    if not _dirs():
        raise InvalidParams("スクリプトディレクトリが未設定です", hint="PLSMCP_SCRIPT_DIRS を設定してください")
    return os.path.join(_dirs()[0], name + ".py")


@command()
def script_list_approved():
    """承認済みスクリプト一覧。各ファイルの docstring と main() の引数を静的解析で読む(実行はしない)。"""
    items = []
    for d in _dirs():
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            if not f.endswith(".py") or f.startswith("_"):
                continue
            path = os.path.join(d, f)
            doc, params = "", []
            try:
                tree = ast.parse(open(path, encoding="utf-8").read())
                doc = (ast.get_docstring(tree) or "").splitlines()[:1]
                doc = doc[0] if doc else ""
                for node in tree.body:
                    if isinstance(node, ast.FunctionDef) and node.name == "main":
                        params = [a.arg for a in node.args.args]
            except SyntaxError as e:
                doc = "(構文エラー: {})".format(e.msg)
            items.append({"name": f[:-3], "path": path, "summary": doc, "main_params": params})
    return {"scripts": items, "dirs": _dirs()}


@command(mutating=True)
def script_run_approved(name, params=None):
    """承認済みスクリプトの main(**params) を実行する。任意コード実行の許可は不要。"""
    path = _module_path(name)
    spec = importlib.util.spec_from_file_location("plsmcp_script_" + name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, "main"):
        raise InvalidParams("{} に main() がありません".format(name),
                            hint="def main(**kwargs) を定義してください")
    return {"script": name, "result": mod.main(**(params or {}))}


@command(needs_exec=True)
def script_write_module(name, code, overwrite=False):
    """AIが書いたコードをスクリプトディレクトリに .py として保存する(実行はしない)。
    保存後 script_run_approved で実行できる。人がファイルを見て差分を確認できるのが利点。"""
    path = _module_path(name, must_exist=False)
    if os.path.exists(path) and not overwrite:
        raise InvalidParams("既に存在します: {}".format(path), hint="上書きするなら overwrite=true")
    try:
        ast.parse(code)
    except SyntaxError as e:
        raise InvalidParams("構文エラー: {} (line {})".format(e.msg, e.lineno)) from None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(code)
    return {"script": name, "path": path, "next": "script_run_approved で実行できます"}


@command(mutating=True, needs_exec=True)
def script_exec_python(code):
    """【最終手段】その場限りの Python 実行。code 内で変数 result に代入した値が返る。"""
    import maya.api.OpenMaya as om
    ns = {"cmds": cmds, "mel": mel, "om": om, "result": None}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        exec(compile(code, "<mcp>", "exec"), ns)
    out = buf.getvalue()
    return {"result": ns.get("result"), "stdout": out[-8000:], "stdout_truncated": len(out) > 8000}


@command(mutating=True, needs_exec=True)
def script_exec_mel(code):
    """【最終手段】その場限りの MEL 実行。"""
    return {"result": mel.eval(code)}


@command(thread="any")
def script_permissions():
    """コード実行まわりの現在の許可状態。AIが「なぜ実行できないか」を自分で確認できるようにする。"""
    return {"allow_exec": SETTINGS["allow_exec"], "script_dirs": _dirs(),
            "approved_run": True, "write_module": SETTINGS["allow_exec"]}
