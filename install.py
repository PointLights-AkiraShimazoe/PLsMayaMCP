# -*- coding: utf-8 -*-
"""PLsMayaMCP セットアップ（どの PC・どの置き場所でも同じ手順で入るようにする）。

通常は同じフォルダの setup.bat から呼ぶ（uv の用意 → server の依存解決 → このスクリプト）。
パスは全てこのファイルの場所から求めるので、リポジトリをどこへ置いても動く。標準ライブラリだけで動く。

やること:
  1. server の実行ファイル（.venv）と mcp の版、サーバの読み込みを確認
  2. Maya を探し、モジュール定義（PLsMayaMCP.mod）をユーザーの modules フォルダへ書く
  3. Claude Desktop の設定へ plsmaya を登録（既知の置き場所を全て見る。バックアップあり）
  4. Claude Code（claude コマンドがあれば）と Codex（~/.codex があれば）へ登録
  5. 結果を setup_report.txt に残す（[OK] / [!!] / [NG] と最後の「結果:」行）

使い方:
  setup.bat                    通常のセットアップ
  setup.bat --check            何も書き換えずに診断だけ
  setup.bat --yes              確認を出さずに進める（Claude Desktop の再起動も行う）
  setup.bat --no-restart       Claude Desktop を再起動しない
  setup.bat --autostart        Maya を開くたびにリスナーを自動で起動する（userSetup.py に追記）
  setup.bat --uninstall        登録・モジュール定義・自動起動の追記を取り除く
  setup.bat --reset-env        登録済みの環境変数を既定値に戻す（--no-exec などを元に戻す時）
  他のオプションは setup.bat --help
"""
from __future__ import print_function

import argparse
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(REPO, "server")
MAYA_ROOT = os.path.join(REPO, "maya")
MAYA_SCRIPTS = os.path.join(MAYA_ROOT, "scripts")
APPROVED = os.path.join(REPO, "approved_scripts")
REPORT = os.path.join(REPO, "setup_report.txt")
IS_WIN = os.name == "nt"
NAME = "plsmaya"
MOD_NAME = "PLsMayaMCP.mod"
AUTOSTART_BEGIN = "# >>> PLsMayaMCP autostart >>>"
AUTOSTART_END = "# <<< PLsMayaMCP autostart <<<"
SUPPORTED_MAYA = ("2024", "2025", "2026", "2027")

if IS_WIN:
    VENV_PY = os.path.join(SERVER, ".venv", "Scripts", "python.exe")
    SERVER_EXE = os.path.join(SERVER, ".venv", "Scripts", "plsmaya-mcp.exe")
else:
    VENV_PY = os.path.join(SERVER, ".venv", "bin", "python")
    SERVER_EXE = os.path.join(SERVER, ".venv", "bin", "plsmaya-mcp")


# ----------------------------------------------------------------------------- 出力
class Log(object):
    def __init__(self):
        self.lines = []
        self.ng = 0
        self.warned = 0

    def _put(self, text):
        self.lines.append(text)
        try:
            print(text)
            sys.stdout.flush()
        except Exception:
            pass

    def head(self, title):
        self._put("")
        self._put("--- {} ---".format(title))

    def ok(self, text):
        self._put("[OK] " + text)

    def warn(self, text):
        self.warned += 1
        self._put("[!!] " + text)

    def bad(self, text):
        self.ng += 1
        self._put("[NG] " + text)

    def info(self, text):
        self._put("     " + text)

    def save(self):
        try:
            with open(REPORT, "w", encoding="utf-8-sig", newline="\r\n" if IS_WIN else "\n") as f:
                f.write("\n".join(self.lines) + "\n")
        except Exception as e:
            print("setup_report.txt を書けません: {}".format(e))


LOG = Log()


def stamp():
    return time.strftime("%Y%m%d_%H%M%S")


def run(cmd, cwd=None, timeout=120, env=None):
    """コマンドを実行して (終了コード, 出力) を返す。見つからない・時間切れは終了コード None。"""
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           stdin=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, "{}: {}".format(type(e).__name__, e)
    out = p.stdout or b""
    for enc in ("utf-8", "mbcs" if IS_WIN else "utf-8", "latin-1"):
        try:
            return p.returncode, out.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return p.returncode, out.decode("utf-8", "replace")


def powershell(script, timeout=40):
    """PowerShell の 1 行を実行して UTF-8 の出力を返す（失敗したら空文字）。JSON の編集には使わない。"""
    if not IS_WIN:
        return ""
    code, out = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                     "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + script], timeout=timeout)
    return out if code == 0 else ""


def backup(path):
    dst = "{}.bak_{}".format(path, stamp())
    shutil.copy2(path, dst)
    return dst


def write_atomic(path, data):
    """bytes を一時ファイル経由で書く（途中で落ちても元のファイルを壊さない）。"""
    tmp = path + ".tmp_plsmcp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def same_path(a, b):
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


# ----------------------------------------------------------------------------- 1. サーバ
def find_uv():
    uv = shutil.which("uv")
    if uv:
        return uv
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    for cand in (os.path.join(home, ".local", "bin", "uv.exe"), os.path.join(home, ".cargo", "bin", "uv.exe"),
                 os.path.join(home, ".local", "bin", "uv")):
        if os.path.isfile(cand):
            return cand
    return None


def venv_healthy():
    if not os.path.isfile(VENV_PY):
        return False
    code, _ = run([VENV_PY, "-c", "print(1)"], timeout=30)
    return code == 0


def check_server(args):
    LOG.head("1. MCP サーバ")
    LOG.info("置き場所: {}".format(REPO))
    try:
        REPO.encode("ascii")
    except UnicodeEncodeError:
        LOG.warn("置き場所に日本語などの非 ASCII 文字があります。Maya への受け渡しで失敗することがあるので、"
                 "英数字だけのパス（例 C:\\Tools\\PLsMayaMCP）へ移して setup.bat をやり直してください")
    if "onedrive" in REPO.lower():
        LOG.warn("置き場所が OneDrive の中です。同期で .venv が壊れることがあるので、同期しないフォルダを勧めます")

    if not venv_healthy():
        if args.check:
            LOG.bad("server\\.venv がありません（または壊れています）。setup.bat を --check なしで実行してください")
            return False
        uv = find_uv()
        if not uv:
            LOG.bad("uv が見つかりません。setup.bat から実行すると自動で入ります（手動なら https://docs.astral.sh/uv/ ）")
            return False
        venv = os.path.join(SERVER, ".venv")
        if os.path.isdir(venv):
            LOG.warn(".venv が壊れています（フォルダを移動した後など）。作り直します")
            shutil.rmtree(venv, ignore_errors=True)
        LOG.info("uv sync を実行します（初回は数十秒かかります）")
        code, out = run([uv, "sync"], cwd=SERVER, timeout=900)
        for line in out.strip().splitlines()[-6:]:
            LOG.info("  " + line)
        if code != 0 or not venv_healthy():
            LOG.bad("uv sync に失敗しました（上の出力が原因）")
            return False

    code, out = run([VENV_PY, "-c", "import importlib.metadata as m; print(m.version('mcp'))"], timeout=60)
    ver = out.strip().splitlines()[-1] if out.strip() else ""
    if code == 0 and ver.startswith("1."):
        LOG.ok("mcp {}（1.x）".format(ver))
    else:
        LOG.bad("mcp が 1.x ではありません（{}）。server フォルダで uv sync をやり直してください。"
                "2.x は FastMCP が無く起動できません".format(ver or out.strip()[:200]))
        return False

    probe = ("import asyncio; from plsmaya_mcp import server; "
             "t = asyncio.run(server.mcp.list_tools()); print('TOOLS=%d' % len(t))")
    env = dict(os.environ)
    for key in [k for k in env if k.upper().startswith("PLSMCP_")]:
        env.pop(key)                      # 既定の設定で数える（この端末の環境変数に左右されない）
    code, out = run([VENV_PY, "-c", probe], cwd=SERVER, timeout=120, env=env)
    m = re.search(r"TOOLS=(\d+)", out or "")
    if code == 0 and m:
        LOG.ok("サーバを読み込めます（既定の設定でツール {} 個）".format(m.group(1)))
    else:
        LOG.bad("サーバの読み込みに失敗しました")
        for line in (out or "").strip().splitlines()[-8:]:
            LOG.info("  " + line)
        return False

    if os.path.isfile(SERVER_EXE):
        LOG.ok("実行ファイル: {}".format(SERVER_EXE))
        return True
    LOG.bad("実行ファイルがありません: {}".format(SERVER_EXE))
    return False


# ----------------------------------------------------------------------------- 2. Maya
def maya_installs(args):
    """[(版, maya.exe)]。新しい順。"""
    found = {}
    if args.maya_exe:
        m = re.search(r"Maya(\d{4})", args.maya_exe.replace("/", "\\"))
        if os.path.isfile(args.maya_exe) and m:
            found[m.group(1)] = args.maya_exe
    roots = [os.environ.get("ProgramFiles") or r"C:\Program Files", r"C:\Program Files"]
    for root in roots:
        for exe in glob.glob(os.path.join(root, "Autodesk", "Maya20*", "bin", "maya.exe")):
            m = re.search(r"Maya(\d{4})", exe)
            if m:
                found.setdefault(m.group(1), exe)
    return sorted(found.items(), reverse=True)


def documents_dir():
    """ユーザーの「ドキュメント」の実体（OneDrive などへ移してあっても正しい場所）。"""
    if IS_WIN:
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD),
                            ("d", ctypes.c_ubyte * 8)]

            fid = GUID(0xFDD39AD0, 0x238F, 0x46AF,
                       (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
            out = ctypes.c_wchar_p()
            fn = ctypes.windll.shell32.SHGetKnownFolderPath
            fn.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
            if fn(ctypes.byref(fid), 0, None, ctypes.byref(out)) == 0 and out.value:
                path = out.value
                ctypes.windll.ole32.CoTaskMemFree(out)
                return path
        except Exception:
            pass
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    return os.path.join(home, "Documents")


def builtin_maya_app_dirs():
    """server.py（_user_maya_dir）が自分で探す場所。ここに無い時だけ環境変数で教える。"""
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    return [os.path.join(home, "Documents", "maya"), os.path.join(home, "OneDrive", "Documents", "maya")]


def maya_app_dir(args):
    """Maya のユーザーフォルダ（<版>/prefs がある場所）。無ければ作る予定の場所を返す。"""
    cands = []
    if args.maya_app_dir:
        cands.append(args.maya_app_dir)
    if os.environ.get("MAYA_APP_DIR"):
        cands.append(os.environ["MAYA_APP_DIR"])
    cands.append(os.path.join(documents_dir(), "maya"))
    cands += builtin_maya_app_dirs()
    for c in cands:
        if os.path.isdir(c):
            return c
    return cands[0]


def repo_version():
    try:
        with open(os.path.join(MAYA_SCRIPTS, "plsmcp_maya", "__init__.py"), "r", encoding="utf-8") as f:
            m = re.search(r'__version__\s*=\s*"([^"]+)"', f.read())
        return m.group(1) if m else "0.0.0"
    except OSError:
        return "0.0.0"


def setup_maya(args, env_out):
    LOG.head("2. Maya")
    installs = maya_installs(args)
    if not installs:
        LOG.warn("Maya が見つかりません（C:\\Program Files\\Autodesk\\Maya20xx）。別の場所なら --maya-exe で指定してください。"
                 "MCP サーバの登録はこのまま進めます")
    else:
        LOG.ok("Maya: " + ", ".join("{}".format(v) for v, _ in installs))
        old = [v for v, _ in installs if v not in SUPPORTED_MAYA]
        if old:
            LOG.info("対象外の版（未確認）: {}".format(", ".join(old)))

    app = maya_app_dir(args)
    LOG.info("Maya のユーザーフォルダ: {}".format(app))
    if not any(same_path(app, b) for b in builtin_maya_app_dirs()) and not os.environ.get("MAYA_APP_DIR"):
        env_out["PLSMCP_USER_MAYA_APP_DIR"] = app

    # maya_launch（専用 Maya）は、人のプリファレンスの写しで起動する。プリファレンスの無い版は起動できない。
    # 既定では一番新しい Maya を使う（server.py の _maya_exe）。別の版にする時だけ --maya-exe で固定する
    def has_prefs(v):
        return os.path.isdir(os.path.join(app, v, "prefs"))

    if args.maya_exe:
        env_out["PLSMCP_MAYA_EXE"] = args.maya_exe
        m = re.search(r"Maya(\d{4})", args.maya_exe.replace("/", "\\"))
        if not os.path.isfile(args.maya_exe):
            LOG.bad("--maya-exe のファイルがありません: {}".format(args.maya_exe))
        elif m and not has_prefs(m.group(1)):
            LOG.warn("Maya {} のプリファレンスがありません。一度起動して終了するまで maya_launch は使えません".format(m.group(1)))
        else:
            LOG.ok("専用 Maya（maya_launch）に使う実行ファイル: {}".format(args.maya_exe))
    elif installs:
        newest, newest_exe = installs[0]
        if has_prefs(newest):
            LOG.ok("専用 Maya（maya_launch）は Maya {} で起動します".format(newest))
        else:
            LOG.warn("Maya {} のプリファレンスがありません（{}）。Maya {} を一度起動して終了するまで maya_launch は使えません".format(
                newest, os.path.join(app, newest, "prefs"), newest))
            others = [(v, exe) for v, exe in installs[1:] if has_prefs(v)]
            if others:
                LOG.info('別の版を使うなら: setup.bat --maya-exe "{}"'.format(others[0][1]))

    if args.no_maya_module:
        LOG.info("モジュール定義の配置は省略しました（--no-maya-module）")
    else:
        mod_dir = os.path.join(app, "modules")
        mod = os.path.join(mod_dir, MOD_NAME)
        text = "+ PLsMayaMCP {} {}\n".format(repo_version(), MAYA_ROOT.replace("\\", "/"))
        current = None
        if os.path.isfile(mod):
            with open(mod, "rb") as f:
                current = f.read().decode("utf-8", "replace")
        if current is not None and current.strip() == text.strip():
            LOG.ok("モジュール定義は最新です: {}".format(mod))
        elif args.check:
            LOG.warn("モジュール定義が未配置か古い状態です: {}".format(mod))
        else:
            os.makedirs(mod_dir, exist_ok=True)
            if current is not None:
                LOG.info("既存の定義を控えました: {}".format(backup(mod)))
            write_atomic(mod, text.encode("utf-8"))
            LOG.ok("モジュール定義を書きました: {}".format(mod))
            LOG.info("（開いている Maya には次の起動から効きます）")

    if args.autostart:
        setup_autostart(args, app)
    else:
        LOG.info("人が開く Maya でのリスナー自動起動: 設定していません（必要なら setup.bat --autostart）")


def autostart_block():
    return "\n".join([
        AUTOSTART_BEGIN,
        "# Added by PLsMayaMCP install.py --autostart. Remove with: setup.bat --uninstall",
        "def _plsmcp_autostart():",
        "    try:",
        "        from maya import cmds",
        "        if cmds.about(batch=True):",
        "            return",
        "        import plsmcp_maya",
        "        plsmcp_maya.start(safe_session=False)",
        "        plsmcp_maya.install_menu()",
        "    except Exception as e:",
        "        print('[PLsMayaMCP] autostart failed:', e)",
        "try:",
        "    import maya.utils",
        "    maya.utils.executeDeferred(_plsmcp_autostart)",
        "except Exception as e:",
        "    print('[PLsMayaMCP] autostart failed:', e)",
        AUTOSTART_END,
    ]) + "\n"


def strip_autostart(data):
    """userSetup.py の中身（bytes）から追記ブロックを除いたものを返す。無ければ None。"""
    b, e = AUTOSTART_BEGIN.encode("ascii"), AUTOSTART_END.encode("ascii")
    i = data.find(b)
    j = data.find(e)
    if i == -1 or j == -1 or j < i:
        return None
    tail = data[j + len(e):]
    if tail.startswith(b"\r\n"):
        tail = tail[2:]
    elif tail.startswith(b"\n"):
        tail = tail[1:]
    head = data[:i]
    for blank in (b"\r\n\r\n", b"\n\n"):          # 追記の時に入れた区切りの空行も戻す
        if head.endswith(blank):
            head = head[:-len(blank) // 2]
            break
    return head + tail


def setup_autostart(args, app):
    path = os.path.join(app, "scripts", "userSetup.py")
    data = b""
    if os.path.isfile(path):
        with open(path, "rb") as f:
            data = f.read()
    if AUTOSTART_BEGIN.encode("ascii") in data:
        LOG.ok("自動起動は設定済みです: {}".format(path))
        return
    if args.check:
        LOG.warn("自動起動は未設定です: {}".format(path))
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if data:
        LOG.info("既存の userSetup.py を控えました: {}".format(backup(path)))
    nl = b"\r\n" if b"\r\n" in data else b"\n"
    block = autostart_block().encode("ascii").replace(b"\n", nl)
    sep = b"" if (not data or data.endswith(b"\n")) else nl
    write_atomic(path, data + sep + (nl if data else b"") + block)
    LOG.ok("Maya 起動時の自動起動を追記しました: {}".format(path))
    LOG.info("（自動起動では自動保存を止めません。作業中に止めたい時は MCP の maya_safe_session を使います）")


# ----------------------------------------------------------------------------- 3. Claude Desktop
def default_env(args, extra):
    env = {
        "PLSMCP_PORT": "7890",
        "PLSMCP_PROFILE": args.profile,
        "PLSMCP_EXEC": "0" if args.no_exec else "1",
        "PLSMCP_ENABLE_EXTERNAL": "0",
        "PLSMCP_AUTO_BOOTSTRAP": "1",
        "PLSMCP_COMMANDPORT": "7001",
        "PLSMCP_SCRIPT_DIRS": APPROVED,
    }
    if args.allowed_roots:
        env["PLSMCP_ALLOWED_ROOTS"] = args.allowed_roots
    env.update(extra)
    return env


def merged_env(args, extra, existing):
    """既に登録がある時は、人が変えた値を残す。置き場所に関わる値と、今回明示された値だけ更新する。"""
    env = default_env(args, extra)
    if args.reset_env or not isinstance(existing, dict):
        return env
    out = dict(env)
    for k, v in existing.items():
        if k in ("PLSMCP_ALLOW_EXEC", "PLSMCP_DEDICATED_ALLOW_EXEC"):
            continue                                    # 0.3.4 で廃止された変数は持ち越さない
        out[k] = v
    dirs = [p for p in str(existing.get("PLSMCP_SCRIPT_DIRS", "")).split(";") if p.strip()]
    if not dirs or not all(os.path.isdir(p) for p in dirs):
        out["PLSMCP_SCRIPT_DIRS"] = APPROVED            # フォルダを移した後の古い場所を直す
    for k in extra:                                     # 今回の検出結果（Maya の場所など）
        out[k] = extra[k]
    if args.allowed_roots:
        out["PLSMCP_ALLOWED_ROOTS"] = args.allowed_roots
    if args.no_exec:
        out["PLSMCP_EXEC"] = "0"
    if args.profile_given:
        out["PLSMCP_PROFILE"] = args.profile
    return out


def desktop_config_paths(args):
    """Claude Desktop が読む可能性のある設定ファイル。版・入れ方で場所が違うので既知の場所を全て見る。
    戻り: (既にあるファイル, 新しく作る場所 or None)。
    新しく作るのは「一番優先度の高い設定フォルダに、まだ設定ファイルが無い時」だけ。"""
    if args.desktop_config:
        p = os.path.abspath(args.desktop_config)
        return ([p] if os.path.isfile(p) else []), (None if os.path.isfile(p) else p)
    local = os.environ.get("LOCALAPPDATA", "")
    roaming = os.environ.get("APPDATA", "")
    fname = "claude_desktop_config.json"
    dirs = []
    if local:
        dirs += sorted(glob.glob(os.path.join(local, "Claude-Data", "*")))                     # Store 版（新）
        dirs += sorted(glob.glob(os.path.join(local, "Packages", "Claude_*", "LocalCache", "Roaming", "Claude")))
    if roaming:
        dirs.append(os.path.join(roaming, "Claude"))                                            # 通常版
    if not IS_WIN:
        home = os.path.expanduser("~")
        dirs += [os.path.join(home, "Library", "Application Support", "Claude"),
                 os.path.join(home, ".config", "Claude")]
    dirs = [d for d in dirs if os.path.isdir(d)]
    existing = [os.path.join(d, fname) for d in dirs if os.path.isfile(os.path.join(d, fname))]
    first = os.path.join(dirs[0], fname) if dirs else None
    create = first if (first and not os.path.isfile(first)) else None
    return existing, create


def load_json(path):
    with open(path, "rb") as f:
        return json.loads(f.read().decode("utf-8-sig"))


def register_desktop(args, extra):
    """戻り: 書き換えた（または登録済みだった）ファイルの数。"""
    LOG.head("3. Claude Desktop")
    if args.no_desktop:
        LOG.info("省略しました（--no-desktop）")
        return 0
    existing, create = desktop_config_paths(args)
    if not existing and not create:
        LOG.info("Claude Desktop の設定フォルダが見つかりません（未インストールなら問題ありません）")
        return 0
    done = 0
    for path in existing + ([create] if create else []):
        fresh = not os.path.isfile(path)
        if fresh:
            data = {}
        else:
            try:
                data = load_json(path)
            except Exception as e:
                LOG.bad("設定を読めないので触りません: {}（{}: {}）".format(path, type(e).__name__, e))
                continue
            if not isinstance(data, dict):
                LOG.bad("設定の形が想定と違うので触りません: {}".format(path))
                continue
        servers = data.get("mcpServers")
        if not isinstance(servers, dict):
            servers = {}
        old = servers.get(NAME) if isinstance(servers.get(NAME), dict) else {}
        entry = {"command": SERVER_EXE, "args": [], "env": merged_env(args, extra, old.get("env"))}
        if old == entry:
            LOG.ok("登録済みです（変更なし）: {}".format(path))
            done += 1
            continue
        if args.check:
            LOG.warn("未登録か古い状態です: {}".format(path))
            continue
        if not fresh:
            LOG.info("控え: {}".format(backup(path)))
        servers[NAME] = entry
        data["mcpServers"] = servers
        write_atomic(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))   # BOM なし
        LOG.ok("{}: {}".format("新しく作って登録しました" if fresh else "登録しました", path))
        LOG.info("登録済みのサーバ: {}".format(", ".join(sorted(servers))))
        done += 1
    return done


def process_table():
    out = powershell("Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name,ExecutablePath"
                     " | ConvertTo-Json -Compress", timeout=60)
    try:
        rows = json.loads(out)
    except ValueError:
        return []
    return rows if isinstance(rows, list) else [rows]


def is_desktop_exe(path):
    """Claude Desktop 本体か（Claude Code の claude.exe は対象にしない）。"""
    p = (path or "").lower().replace("/", "\\")
    if not p.endswith("\\claude.exe"):
        return False
    return any(key in p for key in ("\\windowsapps\\claude_", "\\anthropicclaude\\", "\\programs\\claude\\",
                                    "\\program files\\claude\\"))


def desktop_state():
    """戻り: (Claude Desktop の pid 一覧, このスクリプトが Claude Desktop の中から動いているか)"""
    rows = process_table()
    by_pid = {r.get("ProcessId"): r for r in rows}
    pids = [r.get("ProcessId") for r in rows if is_desktop_exe(r.get("ExecutablePath"))]
    inside, cur, seen = False, os.getpid(), set()
    while cur and cur not in seen:
        seen.add(cur)
        if cur in pids:
            inside = True
            break
        cur = (by_pid.get(cur) or {}).get("ParentProcessId")
    return pids, inside


def restart_desktop(args, touched):
    if not IS_WIN or args.no_desktop or args.check or not touched:
        return
    pids, inside = desktop_state()
    if not pids:
        LOG.info("Claude Desktop は起動していません。次に起動した時から plsmaya が使えます")
        return
    if inside:
        LOG.warn("このセットアップは Claude Desktop の中から実行されています。こちらからは再起動しません。"
                 "作業の区切りで Claude Desktop を完全に終了（タスクトレイのアイコンからも終了）して起動し直してください")
        return
    if args.no_restart:
        LOG.warn("Claude Desktop を完全に終了（タスクトレイのアイコンからも終了）して起動し直すと、plsmaya が現れます")
        return
    if not args.yes:
        if not sys.stdin or not sys.stdin.isatty():
            LOG.warn("Claude Desktop を完全に終了して起動し直すと、plsmaya が現れます（自動で行うなら setup.bat --yes）")
            return
        try:
            ans = input("\nClaude Desktop を再起動して設定を反映します（実行中の作業は止まります。会話は残ります）。"
                        "よろしいですか？ [Y/n] ")
        except EOFError:
            ans = "n"
        if ans.strip().lower() not in ("", "y", "yes"):
            LOG.warn("再起動は見送りました。Claude Desktop を完全に終了して起動し直すと、plsmaya が現れます")
            return
    app_id = powershell("(Get-StartApps | Where-Object { $_.Name -eq 'Claude' } | Select-Object -First 1).AppID").strip()
    for pid in pids:                     # 子プロセスごと（/T）は使わない。maya_launch で起動した Maya まで閉じてしまうため
        run(["taskkill", "/F", "/PID", str(pid)], timeout=20)
    for _ in range(8):
        time.sleep(1.0)
        if not desktop_state()[0]:
            break
    else:
        LOG.warn("Claude Desktop を終了できませんでした。手で終了して起動し直してください")
        return
    time.sleep(1.5)
    if app_id:
        try:
            subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app_id])
            LOG.ok("Claude Desktop を再起動しました")
            return
        except OSError:
            pass
    LOG.warn("Claude Desktop を終了しました。スタートメニューから起動してください")


# ----------------------------------------------------------------------------- 4. Claude Code / Codex
def find_claude_cli():
    """Claude Code の claude コマンド。Claude Desktop（Store 版）の同名エイリアスは使わない。"""
    exe = shutil.which("claude")
    if not exe or "\\windowsapps\\" in exe.lower():
        return None
    code, out = run([exe, "--version"], timeout=30)
    if code == 0 and "claude code" in (out or "").lower():
        return exe
    return None


def register_claude_code(args, extra):
    LOG.head("4. Claude Code")
    if args.no_claude_code:
        LOG.info("省略しました（--no-claude-code）")
        return
    exe = find_claude_cli()
    if not exe:
        LOG.info("claude コマンドが見つかりません（Claude Code を使わないなら問題ありません）")
        return
    if args.check:
        code, out = run([exe, "mcp", "get", NAME], timeout=60)
        (LOG.ok if code == 0 else LOG.warn)("Claude Code: {}".format("登録済み" if code == 0 else "未登録"))
        return
    env = default_env(args, extra)
    cmd = [exe, "mcp", "add", "--scope", "user"]
    for k in sorted(env):
        cmd += ["--env", "{}={}".format(k, env[k])]
    cmd += ["--transport", "stdio", NAME, "--", SERVER_EXE]      # --env の直後に名前を置くと名前まで変数扱いになる
    run([exe, "mcp", "remove", NAME, "--scope", "user"], timeout=60)
    code, out = run(cmd, timeout=90)
    if code == 0:
        LOG.ok("Claude Code に登録しました（--scope user。開いているセッションには /mcp の再接続か再起動で効きます）")
    else:
        LOG.warn("Claude Code への登録に失敗しました: {}".format((out or "").strip()[:300]))


def codex_block(args, extra):
    env = default_env(args, extra)
    q = lambda s: '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'
    lines = ["[mcp_servers.{}]".format(NAME), "command = " + q(SERVER_EXE), "args = []",
             "startup_timeout_sec = 60", "tool_timeout_sec = 300", "",
             "[mcp_servers.{}.env]".format(NAME)]
    lines += ["{} = {}".format(k, q(env[k])) for k in sorted(env)]
    return "\n".join(lines) + "\n"


def split_codex(text):
    """config.toml を (前, plsmaya の部分, 後) に分ける。無ければ None。"""
    m = re.search(r"(?m)^\[mcp_servers\.{}\][^\n]*\n".format(re.escape(NAME)), text)
    if not m:
        return None
    rest = text[m.end():]
    nxt = None
    for h in re.finditer(r"(?m)^\[[^\n]*\]", rest):
        if not h.group(0).startswith("[mcp_servers.{}.".format(NAME)):
            nxt = h.start()
            break
    end = m.end() + (nxt if nxt is not None else len(rest))
    return text[:m.start()], text[m.start():end], text[end:]


def register_codex(args, extra):
    LOG.head("5. Codex")
    if args.no_codex:
        LOG.info("省略しました（--no-codex）")
        return
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    cdir = os.path.join(home, ".codex")
    path = os.path.join(cdir, "config.toml")
    if not os.path.isdir(cdir):
        LOG.info("~/.codex がありません（Codex を使わないなら問題ありません）")
        return
    text = ""
    if os.path.isfile(path):
        with open(path, "rb") as f:
            text = f.read().decode("utf-8-sig", "replace")
    block = codex_block(args, extra)
    parts = split_codex(text)
    if parts and parts[1].strip() == block.strip():
        LOG.ok("登録済みです（変更なし）: {}".format(path))
        return
    if args.check:
        LOG.warn("未登録か古い状態です: {}".format(path))
        return
    if text:
        LOG.info("控え: {}".format(backup(path)))
    if parts:
        new = parts[0] + block + ("\n" if parts[2] and not parts[2].startswith("\n") else "") + parts[2]
    else:
        new = text + ("" if (not text or text.endswith("\n")) else "\n") + ("\n" if text else "") + block
    write_atomic(path, new.encode("utf-8"))
    LOG.ok("{}: {}".format("更新しました" if parts else "追記しました", path))


# ----------------------------------------------------------------------------- 取り除く
def uninstall(args):
    LOG.head("登録の取り消し")
    existing, _ = desktop_config_paths(args)
    for path in existing:
        try:
            data = load_json(path)
        except Exception as e:
            LOG.warn("読めないので触りません: {}（{}）".format(path, e))
            continue
        servers = data.get("mcpServers") if isinstance(data, dict) else None
        if isinstance(servers, dict) and NAME in servers:
            LOG.info("控え: {}".format(backup(path)))
            servers.pop(NAME)
            write_atomic(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))
            LOG.ok("Claude Desktop から外しました: {}".format(path))
    exe = find_claude_cli()
    if exe:
        code, _ = run([exe, "mcp", "remove", NAME, "--scope", "user"], timeout=60)
        if code == 0:
            LOG.ok("Claude Code から外しました")
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    cpath = os.path.join(home, ".codex", "config.toml")
    if os.path.isfile(cpath):
        with open(cpath, "rb") as f:
            text = f.read().decode("utf-8-sig", "replace")
        parts = split_codex(text)
        if parts:
            LOG.info("控え: {}".format(backup(cpath)))
            before, after = parts[0].rstrip("\r\n"), parts[2].lstrip("\r\n")
            joined = before + ("\n\n" if (before and after) else "") + after
            write_atomic(cpath, (joined.rstrip("\n") + "\n").encode("utf-8"))
            LOG.ok("Codex から外しました: {}".format(cpath))
    app = maya_app_dir(args)
    mod = os.path.join(app, "modules", MOD_NAME)
    if os.path.isfile(mod):
        with open(mod, "rb") as f:
            cur = f.read().decode("utf-8", "replace")
        if MAYA_ROOT.replace("\\", "/").lower() in cur.replace("\\", "/").lower():
            os.remove(mod)
            LOG.ok("モジュール定義を消しました: {}".format(mod))
        else:
            LOG.info("別の置き場所を指すモジュール定義なので残しました: {}".format(mod))
    us = os.path.join(app, "scripts", "userSetup.py")
    if os.path.isfile(us):
        with open(us, "rb") as f:
            data = f.read()
        stripped = strip_autostart(data)
        if stripped is not None:
            LOG.info("控え: {}".format(backup(us)))
            write_atomic(us, stripped)
            LOG.ok("自動起動の追記を消しました: {}".format(us))
    LOG.info("リポジトリのフォルダと server\\.venv は残しています（不要ならフォルダごと削除）")
    LOG.info("Claude Desktop は再起動すると一覧から消えます")


# ----------------------------------------------------------------------------- main
def parse_args(argv):
    ap = argparse.ArgumentParser(prog="setup.bat", description="PLsMayaMCP セットアップ")
    ap.add_argument("--check", action="store_true", help="何も書き換えずに診断だけ行う")
    ap.add_argument("--yes", "-y", action="store_true", help="確認を出さずに進める（Claude Desktop の再起動も行う）")
    ap.add_argument("--no-restart", action="store_true", help="Claude Desktop を再起動しない")
    ap.add_argument("--autostart", action="store_true",
                    help="人が開く Maya でリスナーを自動起動する（<Maya ユーザーフォルダ>/scripts/userSetup.py に追記）")
    ap.add_argument("--uninstall", action="store_true", help="登録・モジュール定義・自動起動の追記を取り除く")
    ap.add_argument("--profile", default=None, help="公開するツールの範囲: core / standard（既定）/ full")
    ap.add_argument("--no-exec", action="store_true", help="任意コード実行のツールを公開しない（PLSMCP_EXEC=0）")
    ap.add_argument("--allowed-roots", default="", help="ファイルの読み書きを許すフォルダ（; 区切り）。省略時は制限なし")
    ap.add_argument("--reset-env", action="store_true",
                    help="登録済みの環境変数を引き継がず、既定値（と今回のオプション）で書き直す")
    ap.add_argument("--maya-exe", default="", help="専用 Maya に使う maya.exe（既定は最新の Maya）")
    ap.add_argument("--maya-app-dir", default="", help="Maya のユーザーフォルダ（既定は ドキュメント\\maya）")
    ap.add_argument("--desktop-config", default="", help="Claude Desktop の設定ファイルを直接指定する")
    ap.add_argument("--no-desktop", action="store_true", help="Claude Desktop へ登録しない")
    ap.add_argument("--no-claude-code", action="store_true", help="Claude Code へ登録しない")
    ap.add_argument("--no-codex", action="store_true", help="Codex へ登録しない")
    ap.add_argument("--no-maya-module", action="store_true", help="Maya のモジュール定義を書かない")
    args = ap.parse_args(argv)
    args.profile_given = args.profile is not None
    args.profile = args.profile or "standard"
    return args


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream.isatty():
                stream.reconfigure(errors="replace")
            else:
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    args = parse_args(sys.argv[1:] if argv is None else argv)
    LOG._put("=== PLsMayaMCP セットアップ {}  {} ===".format(
        repo_version(), datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    mode = "取り消し" if args.uninstall else ("診断のみ（書き換えなし）" if args.check else "セットアップ")
    LOG.info("モード: {}".format(mode))
    if not IS_WIN:
        LOG.warn("Windows 以外では MCP サーバの確認だけ行えます（Maya の起動まわりは Windows 前提）")

    if args.uninstall:
        uninstall(args)
        LOG._put("")
        LOG._put("結果: 取り消しを終えました")
        LOG.save()
        return 0

    server_ok = check_server(args)
    extra = {}
    touched = 0
    try:
        setup_maya(args, extra)
        if server_ok:
            touched = register_desktop(args, extra)
            register_claude_code(args, extra)
            register_codex(args, extra)
        else:
            LOG.head("3. クライアント登録")
            LOG.info("サーバを起動できる状態になっていないので、登録は行いませんでした")
    except Exception as e:      # 想定外の失敗も報告に残す
        import traceback
        LOG.bad("想定外のエラー: {}: {}".format(type(e).__name__, e))
        for line in traceback.format_exc().strip().splitlines()[-6:]:
            LOG.info("  " + line)

    LOG._put("")
    LOG._put("==============================================")
    if LOG.ng:
        LOG._put("結果: NG（[NG] が {} 件。上の [NG] の行が原因）".format(LOG.ng))
    elif args.check:
        LOG._put("結果: {}".format("OK（診断のみ）" if not LOG.warned else "要確認（[!!] が {} 件）".format(LOG.warned)))
    else:
        LOG._put("結果: OK" + ("（[!!] が {} 件。内容を確認してください）".format(LOG.warned) if LOG.warned else ""))
        LOG._put("次にすること: AI クライアントを起動し直し、AI に「Maya を自分用に起動してキューブを作って」と頼んで確かめる（docs/install.md の手順 4〜5）")
    LOG._put("==============================================")
    LOG.save()                           # 再起動の前に一度残す（再起動中に閉じられても報告が残る）
    if not LOG.ng:
        restart_desktop(args, touched)
        LOG.save()
    print("\nレポート: {}".format(REPORT))
    return 1 if LOG.ng else 0


if __name__ == "__main__":
    sys.exit(main())
