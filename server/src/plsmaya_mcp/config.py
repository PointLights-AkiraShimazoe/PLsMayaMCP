# -*- coding: utf-8 -*-
"""環境変数による設定。Claude Desktop / Claude Code の MCP 設定 "env" で渡す。"""
import os
import tempfile
from pathlib import Path


def _flag(name, default="0"):
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


HOST = os.environ.get("PLSMCP_HOST", "127.0.0.1")
PORT = int(os.environ.get("PLSMCP_PORT", "7890"))
TOKEN = os.environ.get("PLSMCP_TOKEN") or None
TIMEOUT = float(os.environ.get("PLSMCP_TIMEOUT", "60"))

# Maya の commandPort。リスナー未起動でもここから起動できる(PatrickPalmer/MayaMCP 方式)。
COMMANDPORT = int(os.environ.get("PLSMCP_COMMANDPORT", "7001"))
AUTO_BOOTSTRAP = _flag("PLSMCP_AUTO_BOOTSTRAP", "1")
# 複数 Maya を同時に扱うときの探索範囲(chadrik/maya-mcp-server のセッション探索)
SESSION_SCAN = int(os.environ.get("PLSMCP_SESSION_SCAN", "9"))   # 7890〜7899
# 専用 Maya の起動（maya_launch。0.3.0）。未指定なら C:/Program Files/Autodesk/Maya20xx/bin/maya.exe の最新
MAYA_EXE = os.environ.get("PLSMCP_MAYA_EXE") or None
LAUNCH_PORTS = (int(os.environ.get("PLSMCP_LAUNCH_PORT_MIN", "7891")), int(os.environ.get("PLSMCP_LAUNCH_PORT_MAX", "7899")))
LEASE_TTL = float(os.environ.get("PLSMCP_LEASE_TTL", "1800"))
# 人が普段使う Maya のユーザーフォルダ（未指定なら Documents\maya）。専用 Maya はここのプリファレンスを写して使う
USER_MAYA_APP_DIR = os.environ.get("PLSMCP_USER_MAYA_APP_DIR") or None
# 専用 Maya の UI 言語（未指定なら環境の MAYA_UI_LANGUAGE、それも無ければ英語 en_US）
MAYA_UI_LANGUAGE = os.environ.get("PLSMCP_MAYA_UI_LANGUAGE") or None
# 専用 Maya のビューポートの描画デバイス（未指定なら人のプリファレンスが DirectX 11 の時 VirtualDeviceDx11）
VP2_DEVICE = os.environ.get("PLSMCP_VP2_DEVICE") or None
# 0.3.7: 専用 Maya に渡す GPU メモリ（MB）。未指定なら PC の GPU の専用メモリを測って渡す。"0" / "off" で渡さない
GPU_MEMORY_MB = os.environ.get("PLSMCP_GPU_MEMORY_MB") or None
# 専用 Maya で Autodesk の公式 MCP（Maya 2027.3 以降の Maya MCP Server）を止めるか。
# off（既定）: 止める。keep: 人のプリファレンスのまま（人が公式 MCP を入れていれば専用 Maya でも開く）
DEDICATED_OFFICIAL_MCP = (os.environ.get("PLSMCP_DEDICATED_OFFICIAL_MCP") or "off").strip().lower()
# このリポジトリの場所（<REPO>）
REPO_ROOT = str(Path(__file__).resolve().parents[3])
# 専用 Maya のプリファレンス（写し）の置き場
DEDICATED_APP_ROOT = os.environ.get("PLSMCP_DEDICATED_APP_ROOT") or str(
    Path(__file__).resolve().parents[3] / "_dedicated_maya_app")
# Maya 側パッケージの場所。bootstrap 時に sys.path へ追加する
MAYA_SCRIPTS = os.environ.get("PLSMCP_MAYA_SCRIPTS") or str(
    Path(__file__).resolve().parents[3] / "maya" / "scripts")
# ツール名の形式: underscore(既定, Claude Desktop 互換) / dot(scene.info 形式)
TOOL_STYLE = os.environ.get("PLSMCP_TOOL_STYLE", "underscore")

# ツール公開プロファイル: core / standard / full (カンマ区切りで追加グループ指定も可: "core,rig")
PROFILE = os.environ.get("PLSMCP_PROFILE", "standard")

# script_exec_* / script_write_module をツールとして公開するか。
# 0.3.4: 常に既定で公開。
# 止めたい時だけ PLSMCP_EXEC=0。旧 PLSMCP_ALLOW_EXEC は既存設定に "0" が残っているため参照しない。
ALLOW_EXEC = _flag("PLSMCP_EXEC", "1")
ENABLE_EXTERNAL = _flag("PLSMCP_ENABLE_EXTERNAL")  # PolyHaven / Sketchfab / Rodin を公開するか

# ファイルI/Oを許可するルート(; 区切り)。空なら制限なし。
ALLOWED_ROOTS = [p for p in os.environ.get("PLSMCP_ALLOWED_ROOTS", "").split(";") if p.strip()]

DOWNLOAD_DIR = os.environ.get("PLSMCP_DOWNLOAD_DIR") or os.path.join(tempfile.gettempdir(), "plsmcp_downloads")

SKETCHFAB_API_KEY = os.environ.get("SKETCHFAB_API_KEY") or None
RODIN_API_KEY = os.environ.get("RODIN_API_KEY") or None     # hyperhuman.deemos.com
FAL_KEY = os.environ.get("FAL_KEY") or None                 # fal.ai 経由で Rodin を使う場合

_GROUPS = {
    "core": {"system", "scene", "nodes", "attrs", "verify", "history", "viewport"},
    "standard": {"system", "scene", "nodes", "attrs", "verify", "history", "viewport",
                 "mesh", "material", "anim", "refs"},
    "full": {"system", "scene", "nodes", "attrs", "verify", "history", "viewport",
             "mesh", "material", "anim", "refs", "rig", "curve"},
}


def enabled_groups():
    groups = set()
    for token in PROFILE.split(","):
        token = token.strip()
        groups |= _GROUPS.get(token, {token} if token else set())
    groups.add("scripts")   # 承認済みスクリプトは常時(実行許可とは別枠)
    if ALLOW_EXEC:
        groups.add("script")
    if ENABLE_EXTERNAL:
        groups.add("external")
    return groups
