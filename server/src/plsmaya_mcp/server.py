# -*- coding: utf-8 -*-
"""PLsMayaMCP サーバ本体 (FastMCP / stdio)。

設計:
    - ツール定義(型・説明・アノテーション)はここ、実処理は Maya 側ハンドラ(同名)。
      → 関数本体は空で、@forward がシグネチャを保ったまま Maya へ転送する。
    - プロファイル(core/standard/full)で公開ツール数を絞れる。ツールが多すぎると
      AI のツール選択精度とコンテキストが悪化するため。
"""
import functools
import glob
import inspect
import json
import os
import socket
import subprocess
import time
from typing import Annotated, Any, Literal, Optional

import anyio
# mcp 1.x と 2.x のインポート差を吸収する。
# 2.x で FastMCP → MCPServer に改名され mcp.server.fastmcp が削除された。
# ただし 2.x はツール注釈のフィールド名も snake_case 化されるため、現状は
# pyproject で mcp<2 に固定している（2.x 対応は未検証）。
try:  # mcp 1.x
    from mcp.server.fastmcp import Context, FastMCP as MCPServer, Image
except ModuleNotFoundError:  # mcp 2.x
    from mcp.server.mcpserver import Context, MCPServer, Image
try:
    from mcp.server.elicitation import AcceptedElicitation
except ModuleNotFoundError:
    from mcp.server.mcpserver.elicitation import AcceptedElicitation
from pydantic import BaseModel
from mcp.types import ToolAnnotations
from pydantic import Field

from . import config, safety
from .bridge import MayaBridge, MayaError, bridge_for_port, lease_port

INSTRUCTIONS = """\
PLsMayaMCP: ローカルの Autodesk Maya を操作するサーバ。
接続できないときは maya_bootstrap（commandPort 経由でリスナーを起動）、
複数の Maya が立っているときは maya_sessions / maya_use_session。
推奨手順:
1. 作業開始時に maya_info と scene_info で単位(cm既定)・上軸(y既定)・fps・既存ノードを把握する。
2. 変更の前に scene_snapshot、後に scene_compare_snapshot と assert_checks で「数値で」検証する。
   「できました」と報告する前に必ず検証すること。
3. 見た目の確認は viewport_capture。ただし最終判定は計測値で行う。
4. 不確かな Maya コマンド/ノードタイプは maya_command_help / maya_node_type_info で確認してから使う。
5. エラーの hint に従って修正する。変更系ツールは失敗時に自動で巻き戻される。1ツール呼び出し=1 Undo。
6. scene_new / scene_open の force=true、node_delete、上書き export はユーザーの明示的な同意がある時だけ。
7. 一覧系は limit/offset でページングされる。truncated=true なら絞り込み条件を足す。
8. 専用ツールに無い操作は、まず maya_list_commands / maya_search_commands で探し、
   スタジオ追加コマンドなら maya_call、定型作業なら script_run_approved を使う。
   その場限りの任意コード実行は最後の手段。
9. Maya 側で出たエラーや、ユーザーの手作業で出た警告は maya_recent_output で読める。
10. 複数の担当（セッション）が同時に使う時（0.3.0）:
   - label には自分のスレッド名（会話・作業の名前）を入れる。Maya の状態アイコンに出て、人が誰の作業か分かる。
   - 自分専用の Maya は maya_launch で起動する（空のシーン・専用ポート・使用権つき）。返る session を
     以降の全ツールの session 引数に必ず渡す。session を渡さない呼び出しは既定の Maya（人が使っている Maya）へ行く。
   - 既存の Maya を使う時は maya_sessions で空き（lease なし）を確かめ、maya_claim(port=..) で使用権を取る。
     人が作業中の Maya は、本人の許可なく claim しない。force で他の担当から奪わない。
   - 終わったら maya_release。使用中の Maya へは SessionBusy で断られる。
"""

mcp = MCPServer("PLsMayaMCP", instructions=INSTRUCTIONS)
bridge = MayaBridge()
GROUPS = config.enabled_groups()


def _route(session):
    u"""session（使用権の札）→ (接続, 札)。無ければ既定の接続。"""
    if not session:
        return bridge, None
    try:
        return bridge_for_port(_session_port(session)), session
    except ValueError as e:
        raise RuntimeError(str(e)) from None


def _session_file(session):
    return os.path.join(config.DEDICATED_APP_ROOT, "sessions", "{}.json".format(_token_id(session)))


def _session_port(session):
    u"""session の宛先ポート。専用 Maya が実際に待ち受けたポート（session ファイル）を優先する（0.3.2）。
    同時起動で取り合いに負けた Maya は別ポートへ移るので、札のポート番号だけでは宛先を決めない。"""
    port = lease_port(session)
    try:
        with open(_session_file(session), "r") as f:
            info = json.load(f)
        port = int(info["port"])
        if info.get("pid"):
            _LAUNCHED.setdefault(session, int(info["pid"]))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return port


async def call(method, params=None, timeout=None, session=None):
    b, lease = _route(session)
    try:
        return await anyio.to_thread.run_sync(functools.partial(b.call, method, params or {}, timeout, lease))
    except MayaError as e:
        raise RuntimeError(e.format()) from None


SessionArg = Annotated[Optional[str], Field(
    description="使用権の札（maya_launch / maya_claim が返す session）。複数担当で使う時は必ず渡す。"
                "省略すると既定の Maya（人が使っている Maya）へ送る")]


def _with_session(fn):
    u"""ツールの引数に session を足す（シグネチャの末尾・キーワード専用）。"""
    sig = inspect.signature(fn)
    params = list(sig.parameters.values())
    params.append(inspect.Parameter("session", inspect.Parameter.KEYWORD_ONLY, default=None, annotation=SessionArg))
    return sig.replace(parameters=params)


def tool_name(name):
    """PLSMCP_TOOL_STYLE=dot なら scene_info → scene.info(GG_MayaMCP 形式)。"""
    if config.TOOL_STYLE == "dot" and "_" in name:
        return name.replace("_", ".", 1)
    return name


def forward(group, *, read_only=False, destructive=False, idempotent=False, timeout=None,
            path_params=(), title=None):
    """空関数を『同名の Maya コマンドへ転送するツール』として登録するデコレータ。"""
    def deco(fn):
        if group not in GROUPS:
            return fn
        name = fn.__name__

        @functools.wraps(fn)
        async def wrapper(**kwargs):
            session = kwargs.pop("session", None)
            for p in path_params:
                if kwargs.get(p):
                    try:
                        safety.check_path(kwargs[p])
                    except PermissionError as e:
                        raise RuntimeError(str(e)) from None
            return await call(name, kwargs, timeout, session)

        wrapper.__signature__ = _with_session(fn)

        ann = ToolAnnotations(title=title, readOnlyHint=read_only, destructiveHint=destructive,
                              idempotentHint=idempotent, openWorldHint=False)
        mcp.tool(name=tool_name(name), annotations=ann)(wrapper)
        return fn
    return deco


Vec3 = Annotated[list[float], Field(min_length=3, max_length=3, description="[x, y, z]")]
Nodes = Annotated[list[str], Field(description="ノード名のリスト(曖昧ならフルパス)")]

# =========================================================================== system
if "system" in GROUPS:
    @mcp.tool(name=tool_name("maya_ping"), annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True))
    async def maya_ping(session: SessionArg = None) -> dict[str, Any]:
        """Mayaリスナーの生存確認。メインスレッドを経由しないので、Mayaが重い処理中でも busy 状態を返す。"""
        try:
            b, _l = _route(session)
            res = await anyio.to_thread.run_sync(b.ping)
            res = res.get("result", res)
        except Exception as e:
            return {"alive": False, "error": str(e),
                    "hint": "Mayaで import plsmcp_maya; plsmcp_maya.start() を実行"}
        bad = _session_mismatch(session, res) if session else None
        if bad:
            return {"alive": False, "session_mismatch": True, "error": bad, "other": res}
        return res


if "system" in GROUPS:
    @mcp.tool(name=tool_name("maya_bootstrap"), annotations=ToolAnnotations(idempotentHint=True))
    async def maya_bootstrap(commandport: Optional[int] = None) -> dict[str, Any]:
        """Maya の commandPort 経由でリスナーを起動する。Maya 側に何もインストールしていなくても、
        commandPort が開いていればこれで接続できる。接続エラーが出たら最初にこれを試す。"""
        try:
            return await anyio.to_thread.run_sync(functools.partial(bridge.bootstrap, commandport))
        except MayaError as e:
            raise RuntimeError(e.format()) from None

    @mcp.tool(name=tool_name("maya_sessions"), annotations=ToolAnnotations(readOnlyHint=True))
    async def maya_sessions() -> dict[str, Any]:
        """起動中の Maya(リスナー)をポート走査で列挙する。各 Maya の使用権（lease: 使用中の担当名・残り秒）、
        専用 Maya か（dedicated）も返す。lease が null の Maya が空き。"""
        found = await anyio.to_thread.run_sync(bridge.scan)
        return {"sessions": found, "default_port": bridge.port}

    @mcp.tool(name=tool_name("maya_use_session"), annotations=ToolAnnotations(idempotentHint=True))
    async def maya_use_session(port: int) -> dict[str, Any]:
        """【旧方式】既定の接続先を切り替える。サーバ全体で共有されるので、複数担当では使わず
        maya_claim / maya_launch の session を各ツールに渡すこと。"""
        bridge.use_port(port)
        return {"default_port": bridge.port, "note": "複数担当では maya_claim の session を使ってください"}

    @mcp.tool(name=tool_name("maya_claim"), annotations=ToolAnnotations(idempotentHint=False))
    async def maya_claim(label: str, port: int, ttl_minutes: float = 30, force: bool = False,
                         session: SessionArg = None) -> dict[str, Any]:
        """指定ポートの Maya の使用権を取る。返る session を以降の全ツールの session 引数に渡す。
        label は自分のスレッド名（Maya の状態アイコンと他の担当に見える）。使用中なら断られる。人が作業中の Maya は本人の許可なく取らない。
        force=true は使用中の担当と本人の同意がある時だけ。session を渡すと自分の使用権の延長。"""
        b = bridge_for_port(port)
        try:
            return await anyio.to_thread.run_sync(functools.partial(
                b.call, "session_claim", {"label": label, "ttl": float(ttl_minutes) * 60.0, "force": force},
                10, session))
        except MayaError as e:
            raise RuntimeError(e.format()) from None

    @mcp.tool(name=tool_name("maya_release"), annotations=ToolAnnotations(idempotentHint=True))
    async def maya_release(session: str) -> dict[str, Any]:
        """使用権を手放す（作業の終わりに必ず呼ぶ）。専用 Maya は閉じない（maya_quit_dedicated で閉じる）。"""
        b, lease = _route(session)
        try:
            return await anyio.to_thread.run_sync(functools.partial(b.call, "session_release", {}, 10, lease))
        except MayaError as e:
            raise RuntimeError(e.format()) from None

    @mcp.tool(name=tool_name("maya_launch"), annotations=ToolAnnotations(idempotentHint=False, openWorldHint=True))
    async def maya_launch(label: str, ttl_minutes: float = 30,
                          version: Optional[str] = None,
                          module_paths: Optional[list[str]] = None) -> dict[str, Any]:
        """自分専用の Maya を新しく起動し（空のシーン・空いているポート・使用権つき）、すぐ session を返す。
        label は自分のスレッド名（Maya の状態アイコンに出る）。起動には数分かかるので、
        maya_ping(session=...) が alive を返すまで待ってから使う。返る session を全ツールに渡す。
        version で Maya の版を選べる（例 "2024"）。省略時は PLSMCP_MAYA_EXE、無ければ入っている中で一番新しい版。
        起動できない版（未インストール・プリファレンス無し）を指定すると、理由と起動できる版の一覧を返して止まる。
        module_paths: 検証したい版の .mod があるフォルダ（複数可）。人の導入版より先に読み込まれ、信頼済みの場所になる。
        専用 Maya は人のプリファレンスの写しで起動する（人の設定を書き換えない・移行画面を出さない）。
        写しでは Maya の安全確認を「確認」→「拒否」にする（答える人がいないため。止まらずエラーで返る）。
        返る modules（専用の導入先）と module_paths は信頼済み。それ以外の場所のプラグインは読み込みを拒否される。
        PC の GPU の専用メモリを測って Maya に渡す（Maya が測れない環境でテクスチャが縮むのを防ぐ。戻り値 gpu_memory_mb）。"""
        return await anyio.to_thread.run_sync(functools.partial(_launch, label, ttl_minutes, version, module_paths))

    @mcp.tool(name=tool_name("maya_quit_dedicated"), annotations=ToolAnnotations(destructiveHint=True))
    async def maya_quit_dedicated(session: str, discard_unsaved: bool = False, force: bool = False) -> dict[str, Any]:
        """maya_launch で起動した専用 Maya を閉じる（使用権を持っている時だけ）。
        未保存の変更があれば discard_unsaved=true が要る。人が使っている Maya は閉じられない（dedicated のみ）。
        force=true: 応答しない専用 Maya（確認画面・メインスレッドの停止）をプロセスごと終了する。
        使用権を持っている担当（または起動した担当で使用権が空いている時）だけ。未保存の変更は失われる。
        閉じた後、その Maya 用のプリファレンスの写し（s-*）を消す。"""
        if force:
            return await anyio.to_thread.run_sync(functools.partial(_force_quit, session))
        b, lease = _route(session)
        try:
            res = await anyio.to_thread.run_sync(functools.partial(
                b.call, "session_quit_dedicated", {"discard_unsaved": discard_unsaved}, 30, lease))
        except MayaError as e:
            msg = e.format()
            if "Timeout" in msg:
                msg += ("\n応答しない時は maya_quit_dedicated(session, force=true) でプロセスごと終了できます"
                        "（使用権を持っている時だけ。未保存の変更は失われます）")
            raise RuntimeError(msg) from None
        _cleanup_session(session, _LAUNCHED.get(session))
        return res


MAYA_GLOB = r"C:\Program Files\Autodesk\Maya20*\bin\maya.exe"


def _maya_installs():
    u"""入っている Maya {版: maya.exe}（0.3.5）。PLSMCP_MAYA_EXE が既定の場所の外でも一覧に含める。"""
    found = {}
    for exe in glob.glob(MAYA_GLOB):
        v = _maya_version(exe)
        if v:
            found[v] = exe
    if config.MAYA_EXE and os.path.isfile(config.MAYA_EXE):
        v = _maya_version(config.MAYA_EXE)
        if v:
            found[v] = config.MAYA_EXE
    return dict(sorted(found.items()))


def _maya_versions_report():
    u"""起動できない時に添える一覧: 版ごとに「起動できる / プリファレンス無し」。"""
    rows = []
    for v in _maya_installs():
        rows.append("{}（{}）".format(v, "起動できる" if _user_maya_dir(v) else "プリファレンス無し"))
    return "、".join(rows) or "なし"


def _maya_exe(version=None):
    u"""専用 Maya に使う maya.exe。version 省略時は PLSMCP_MAYA_EXE、無ければ一番新しい版。"""
    if version is None or str(version).strip() == "":
        if config.MAYA_EXE:
            return config.MAYA_EXE
        found = _maya_installs()
        if not found:
            raise RuntimeError("maya.exe が見つかりません。PLSMCP_MAYA_EXE で指定してください")
        return found[max(found)]
    v = str(version).strip()
    if v.lower().startswith("maya"):
        v = v[4:].strip()
    if not (len(v) == 4 and v.isdigit()):
        raise RuntimeError("version は Maya の版を 4 桁で指定してください（例 \"2024\"）: {!r}".format(version))
    found = _maya_installs()
    if v not in found:
        raise RuntimeError("Maya {} はこの PC に入っていません。入っている版: {}".format(v, _maya_versions_report()))
    return found[v]


_LAUNCHED = {}          # session -> 起動した Maya の pid（このサーバーが起動したものだけ）


def _token_id(token):
    import hashlib
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()[:12] if token else None


def _session_mismatch(session, res):
    u"""session の札と、そのポートで応答した Maya が食い違っていれば理由の文字列（0.3.1）。
    同時起動などで別の Maya が同じポートに立った時に、他人の Maya を自分のものと誤認しないため。"""
    lease = (res or {}).get("lease") or {}
    tid = lease.get("token_id")
    if tid and tid != _token_id(session):
        return ("このポートで応答した Maya は別の担当（{}）のものです。session が無効になっています。"
                "maya_launch で起動し直してください".format(lease.get("label")))
    pid = _LAUNCHED.get(session)
    if pid and res.get("pid") and int(res["pid"]) != int(pid):
        return ("このポートで応答した Maya（pid {}）は、この session で起動した Maya（pid {}）ではありません".format(
            res.get("pid"), pid))
    return None


RESERVE_SECONDS = 600   # 起動〜待受開始までポートを予約しておく時間


def _reserve_port(port, token):
    u"""ポートを予約する（複数サーバー・複数担当の同時起動で同じポートを選ばないため。0.3.1）。
    予約ファイルを排他作成できた時だけ True。期限切れの予約は取り直す。"""
    import time
    root = config.DEDICATED_APP_ROOT
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, "port{}.reserve".format(port))
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(path) < RESERVE_SECONDS:
                    return False
                os.remove(path)             # 期限切れ（起動に失敗した等）の予約は取り直す
            except OSError:
                return False
            continue
        with os.fdopen(fd, "w") as f:
            f.write("{} {}\n".format(_token_id(token), time.time()))
        return True
    return False


def _unreserve_port(port):
    try:
        os.remove(os.path.join(config.DEDICATED_APP_ROOT, "port{}.reserve".format(port)))
    except OSError:
        pass


def _port_free(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(0.3)
        return s.connect_ex((config.HOST, port)) != 0
    finally:
        s.close()


def _maya_version(exe):
    import re
    m = re.search(r"Maya(\d{4})", exe.replace("/", "\\"))
    return m.group(1) if m else None


def _user_maya_dir(version):
    u"""人が普段使う Maya のユーザーフォルダ（<ver>/prefs があるもの）。見つからなければ None。"""
    cands = []
    if config.USER_MAYA_APP_DIR:
        cands.append(config.USER_MAYA_APP_DIR)
    if os.environ.get("MAYA_APP_DIR"):
        cands.append(os.environ["MAYA_APP_DIR"])
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    cands += [os.path.join(home, "Documents", "maya"), os.path.join(home, "OneDrive", "Documents", "maya")]
    for c in cands:
        if c and os.path.isdir(os.path.join(c, version, "prefs")):
            return c
    return None


def _no_prefs_error(version):
    return RuntimeError(
        "Maya {} のプリファレンスが見つかりません（Documents\\maya\\{}\\prefs）。"
        "プリファレンス移行の画面が出るのを避けるため起動しません。その版の Maya を一度起動して終了するか、"
        "PLSMCP_USER_MAYA_APP_DIR で場所を指定してください。入っている版: {}".format(
            version, version, _maya_versions_report()))


def _prepare_app_dir(version, port, tag=None):
    u"""専用 Maya 用のプリファレンス（人の 2027 等を毎回写した複製）。人のプリファレンスには書き込まない。
    戻り: (専用 MAYA_APP_DIR, 元のユーザーフォルダ)。"""
    import shutil
    src = _user_maya_dir(version)
    if not src:
        raise _no_prefs_error(version)
    # 0.3.2: 起動ごとに別フォルダ（同じポートで前の Maya が残っていてもファイルを取り合わない）
    _sweep_app_dirs()
    dst = os.path.join(config.DEDICATED_APP_ROOT, "s-{}".format(tag) if tag else "port{}".format(port))
    vdst = os.path.join(dst, version)
    if os.path.isdir(vdst):
        shutil.rmtree(vdst, ignore_errors=True)
    if os.path.isdir(os.path.join(vdst, "prefs")):
        raise RuntimeError("専用 Maya のプリファレンスを作り直せません（使用中）: {}".format(vdst))
    os.makedirs(vdst, exist_ok=True)
    ign = shutil.ignore_patterns("*.log", "cache*", "Cache*", "autoSave*", "*.tmp")
    shutil.copytree(os.path.join(src, version, "prefs"), os.path.join(vdst, "prefs"), ignore=ign)
    env_file = os.path.join(src, version, "Maya.env")
    if os.path.isfile(env_file):
        shutil.copy2(env_file, os.path.join(vdst, "Maya.env"))
    return dst, src


APP_DIR_KEEP_SECONDS = 2 * 24 * 3600   # 印（plsmcp_session.json）の無い古い写しを消すまでの時間
APP_DIR_MARKER = "plsmcp_session.json"  # 0.3.6: 写しを使っている Maya の pid
APP_DIR_GRACE_SECONDS = 3600            # 印に pid が無い時に待つ時間

# 0.3.6 (V2K-MCP-SAFEMODE): 専用 Maya の写しでは Maya の安全確認を「確認」→「拒否」にする。
#   確認画面は人の画面に出て誰も答えないため、メインスレッドが止まり外から閉じられなくなる。
#   安全確認そのものは有効のまま（信頼されていない場所のプラグイン等は止まらずに拒否＝エラーで返る）。
SAFE_ASK_TO_DENY = ("TrustCenterPathAction",          # プラグインの場所（1=確認 2=拒否）
                    "SafeModeDefaultCommandsAction",  # シーン内の MEL コマンド
                    "SafeModeDefaultBuiltinAction",   # シーン内の Python 組み込み関数
                    "SafeModeDefaultImportAction")    # シーン内の Python import
PREFS_MARK = "// PLsMayaMCP dedicated"
OFFICIAL_MCP_ENABLE = "mcpBridgeEnabled"       # 設定 > MCP の Maya MCP Server（Maya 2027.3 以降）
OFFICIAL_MCP_TOKEN = "mcpBridgeSavedToken"


def _mel_path(p):
    return os.path.abspath(p).replace("\\", "/")


def _dedicated_prefs_mel(trusted):
    u"""写しの userPrefs.mel の末尾に足す MEL（Maya は起動時にこの順で読むので、後の値が勝つ）。"""
    lines = [PREFS_MARK + " (0.3.6): safe mode prompts -> deny (nobody can answer them); trust own modules"]
    lines += ['optionVar -iv "{}" 2;'.format(n) for n in SAFE_ASK_TO_DENY]
    lines.append('optionVar -iv "SafeModeUserSetupHashOption" 0;')      # userSetup の変更確認の画面を出さない
    if config.DEDICATED_OFFICIAL_MCP != "keep":
        # 0.3.9: 公式の Maya MCP Server（2027.3 以降）を専用 Maya では開かない。開くと、公式 MCP の
        # クライアントが使用権を通らずに専用 Maya を操作でき、スクリプトの承認の画面（答える人がいない）で止まるため
        lines += ['optionVar -iv "{}" 0;'.format(OFFICIAL_MCP_ENABLE),
                  'optionVar -sv "{}" "";'.format(OFFICIAL_MCP_TOKEN)]
    lines += ['optionVar -sva "SafeModeAllowedlistPaths" "{}";'.format(p) for p in trusted]
    return "\n".join(lines) + "\n"


def _harden_prefs(vdst, trusted):
    u"""写しのプリファレンスに安全確認の設定を書く。非 ASCII のパスは文字コードが合わない恐れがあるので、
    Maya 側（plsmcp_maya.start）で起動後に足す（そちらでも全て足し直す）。"""
    path = os.path.join(vdst, "prefs", "userPrefs.mel")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    block = _dedicated_prefs_mel([p for p in trusted if p.isascii() and '"' not in p])
    with open(path, "ab") as f:
        f.write(("\n" + block).encode("ascii"))
    return path


def _pid_alive(pid):
    u"""pid のプロセスが生きていれば True（種類は問わない）。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = w.HANDLE
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    h = kernel.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = w.DWORD()
        return bool(kernel.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259   # STILL_ACTIVE
    finally:
        kernel.CloseHandle(h)


def _pid_is_maya(pid):
    u"""pid が生きている Maya（maya.exe）なら True。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = w.HANDLE
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    h = kernel.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = w.DWORD()
        if not kernel.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != 259:   # STILL_ACTIVE
            return False
        buf = ctypes.create_unicode_buffer(1024)
        size = w.DWORD(len(buf))
        if not kernel.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return False
        return os.path.basename(buf.value).lower() == "maya.exe"
    finally:
        kernel.CloseHandle(h)


def _kill_pid(pid):
    u"""Maya をプロセスごと終了する（子プロセスも）。"""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True, timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        import signal
        os.kill(int(pid), signal.SIGKILL)


def _wait_pid_exit(pid, timeout):
    end = time.time() + timeout
    while time.time() < end:
        if not _pid_is_maya(pid):
            return True
        time.sleep(0.5)
    return not _pid_is_maya(pid)


def _app_dir_of(session):
    return os.path.join(config.DEDICATED_APP_ROOT, "s-{}".format(_token_id(session)))


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _marker_pid(app_dir):
    try:
        return int(_read_json(os.path.join(app_dir, APP_DIR_MARKER)).get("pid") or 0) or None
    except (TypeError, ValueError):
        return None


RMTREE_TRIES = 30
RMTREE_INTERVAL = 2.0


def _remove_app_dir(app_dir, pid=None, wait=180.0):
    u"""Maya が終わってから写しを消す（終了時に Maya がプリファレンスを書くので、終わるまで待つ）。"""
    import shutil
    import threading

    def run():
        if pid and not _wait_pid_exit(pid, wait):
            return                                   # まだ動いている＝次の起動時の片付けに任せる
        for _ in range(RMTREE_TRIES):                # 終了直後は mayaLog 等がまだ使用中のことがある（実機で確認）
            shutil.rmtree(app_dir, ignore_errors=True)
            if not os.path.isdir(app_dir):
                return
            time.sleep(RMTREE_INTERVAL)
    if not os.path.isdir(app_dir):
        return
    th = threading.Thread(target=run, name="plsmcp-remove-app-dir", daemon=True)
    th.start()
    return th


def _cleanup_session(session, pid=None):
    u"""閉じた専用 Maya の後始末: ポートの予約・session ファイル・写し（s-*）。"""
    app_dir = _app_dir_of(session)
    pid = pid or _marker_pid(app_dir)
    for p in {lease_port(session), _session_port(session)}:
        _unreserve_port(p)
    try:
        os.remove(_session_file(session))
    except OSError:
        pass
    _LAUNCHED.pop(session, None)
    return _remove_app_dir(app_dir, pid)


def _force_quit(session):
    u"""応答しない専用 Maya をプロセスごと終了する（0.3.6）。
    許可: この Maya の使用権の札を持っている、または使用権が空いていて、この session で起動した Maya である。"""
    port = _session_port(session)               # session ファイルがあれば pid も読む
    tid = _token_id(session)
    app_dir = _app_dir_of(session)
    known = _LAUNCHED.get(session) or _read_json(_session_file(session)).get("pid") or _marker_pid(app_dir)
    info = None
    try:
        info = bridge_for_port(port).ping(timeout=3.0)
        info = info.get("result", info)
    except Exception:
        info = None                             # リスナーも応答しない
    if info:
        if not info.get("dedicated"):
            raise RuntimeError("人が使っている Maya は強制終了できません（maya_launch で起動した専用 Maya のみ）")
        lease = info.get("lease") or {}
        pid = int(info.get("pid") or 0)
        if lease.get("token_id") and lease["token_id"] != tid:
            raise RuntimeError("この Maya の使用権を持っていません（使用中: {}）".format(lease.get("label")))
        if not lease.get("token_id") and (not known or int(known) != pid):
            raise RuntimeError("この Maya はこの session で起動したものではありません（使用権も空いています）")
        if known and int(known) != pid:
            raise RuntimeError("このポートの Maya（pid {}）は、この session で起動した Maya（pid {}）ではありません".format(
                pid, known))
    else:
        pid = int(known or 0)
        if not pid:
            raise RuntimeError("この session の Maya が見つかりません（応答なし・記録なし）。既に閉じている可能性があります")
    if not _pid_is_maya(pid):
        _cleanup_session(session, None)
        return {"quit": True, "forced": False, "pid": pid, "port": port, "note": "既に終了していました。後始末をしました"}
    _kill_pid(pid)
    gone = _wait_pid_exit(pid, 20.0)
    _cleanup_session(session, pid)
    return {"quit": gone, "forced": True, "pid": pid, "port": port,
            "note": ("プロセスごと終了しました（未保存の変更は失われました）" if gone
                     else "終了を指示しましたが、まだ残っています。少し待って maya_sessions で確かめてください")}


def _sweep_app_dirs():
    u"""専用 Maya の写し（s-*）の片付け（起動のたびに実行）。
    0.3.6: 印（plsmcp_session.json）がある写しは、その Maya が終わっていれば消す。
    印の無い古い写しは、従来どおり 2 日以上前のものだけ消す。使用中で消せなければ残す。"""
    import shutil
    root = config.DEDICATED_APP_ROOT
    try:
        names = os.listdir(root)
    except OSError:
        return []
    now = time.time()
    removed = []
    for n in names:
        d = os.path.join(root, n)
        if not (n.startswith("s-") and os.path.isdir(d)):
            continue
        try:
            age = now - os.path.getmtime(d)
        except OSError:
            continue
        if os.path.isfile(os.path.join(d, APP_DIR_MARKER)):
            pid = _marker_pid(d)
            if pid and _pid_is_maya(pid):
                continue
            if not pid and age < APP_DIR_GRACE_SECONDS:
                continue
        elif age <= APP_DIR_KEEP_SECONDS:
            continue
        shutil.rmtree(d, ignore_errors=True)
        if not os.path.isdir(d):
            removed.append(n)
    sess = os.path.join(root, "sessions")           # 終わった Maya の session ファイルも片付ける
    try:
        for n in os.listdir(sess):
            f = os.path.join(sess, n)
            info = _read_json(f)
            if n.endswith(".json") and now - os.path.getmtime(f) > APP_DIR_GRACE_SECONDS \
                    and not _pid_is_maya(info.get("pid")):
                os.remove(f)
    except OSError:
        pass
    return removed


def _user_env():
    u"""現在ユーザーの標準環境。CommonProgramFiles 等はレジストリ2箇所の読取だけでは復元できない。"""
    if os.name != "nt":
        return {}
    import ctypes
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    userenv = ctypes.WinDLL("userenv", use_last_error=True)
    kernel.GetCurrentProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    advapi.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
    advapi.OpenProcessToken.restype = w.BOOL
    userenv.CreateEnvironmentBlock.argtypes = [ctypes.POINTER(ctypes.c_void_p), w.HANDLE, w.BOOL]
    userenv.CreateEnvironmentBlock.restype = w.BOOL
    userenv.DestroyEnvironmentBlock.argtypes = [ctypes.c_void_p]
    token, block = w.HANDLE(), ctypes.c_void_p()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x000A, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not userenv.CreateEnvironmentBlock(ctypes.byref(block), token, False):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            out, address = {}, block.value
            while True:
                entry = ctypes.wstring_at(address)
                if not entry:
                    break
                address += (len(entry.encode("utf-16-le")) + 2)
                name, separator, value = entry.partition("=")
                if name and separator:
                    out[name.upper()] = value
            return out
        finally:
            userenv.DestroyEnvironmentBlock(block)
    finally:
        kernel.CloseHandle(token)


_GPU_MB_CACHE = []


def _gpu_dedicated_mb():
    u"""PC の GPU（ハードウェアのアダプタのうち専用メモリが一番大きいもの）の専用メモリ（MB）。測れなければ None。
    DXGI（Windows 標準）で測る。Maya の描画エンジンが選ぶのも専用メモリの大きい GPU なので、その値を使う。"""
    if _GPU_MB_CACHE:
        return _GPU_MB_CACHE[0]
    mb = None
    if os.name == "nt":
        try:
            mb = _dxgi_max_dedicated_mb()
        except Exception:
            mb = None
    _GPU_MB_CACHE.append(mb)
    return mb


def _dxgi_max_dedicated_mb():
    import ctypes
    import uuid
    from ctypes import wintypes as w

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    class DESC1(ctypes.Structure):
        _fields_ = [("Description", ctypes.c_wchar * 128), ("VendorId", w.UINT), ("DeviceId", w.UINT),
                    ("SubSysId", w.UINT), ("Revision", w.UINT), ("DedicatedVideoMemory", ctypes.c_size_t),
                    ("DedicatedSystemMemory", ctypes.c_size_t), ("SharedSystemMemory", ctypes.c_size_t),
                    ("Luid", ctypes.c_int64), ("Flags", w.UINT)]

    def vcall(obj, idx, restype, *argtypes):
        vt = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vt[idx])
    u = uuid.UUID("770aae78-f26f-4dba-a829-253c83d1b387")          # IID_IDXGIFactory1
    iid = GUID(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))
    fac = ctypes.c_void_p()
    if ctypes.WinDLL("dxgi").CreateDXGIFactory1(ctypes.byref(iid), ctypes.byref(fac)) != 0:
        return None
    best = 0
    try:
        for i in range(16):
            ad = ctypes.c_void_p()
            if vcall(fac, 12, ctypes.c_long, w.UINT, ctypes.POINTER(ctypes.c_void_p))(fac, i, ctypes.byref(ad)) != 0:
                break                                               # EnumAdapters1 の終わり
            d = DESC1()
            if vcall(ad, 10, ctypes.c_long, ctypes.POINTER(DESC1))(ad, ctypes.byref(d)) == 0 and not (d.Flags & 2):
                best = max(best, int(d.DedicatedVideoMemory // 1048576))   # Flags 2 = ソフトウェアのアダプタ
            vcall(ad, 2, ctypes.c_ulong)(ad)
    finally:
        vcall(fac, 2, ctypes.c_ulong)(fac)
    return best or None


def _gpu_memory_env(base_env):
    u"""0.3.7: Maya が GPU メモリを測れない環境では、
    使える GPU メモリが最低値の 512 MB になり、テクスチャが縮む。起動の環境変数 MAYA_OGS_GPU_MINIMUM_MEMORY に
    PC の GPU の専用メモリを渡す（Maya が正しく測れる環境では、測った値と同じなので変わらない）。
    人や環境が MAYA_OGS_GPU_MINIMUM_MEMORY / MAYA_OGS_GPU_MEMORY_LIMIT を決めている時は触らない。"""
    if base_env.get("MAYA_OGS_GPU_MINIMUM_MEMORY") or base_env.get("MAYA_OGS_GPU_MEMORY_LIMIT"):
        return None
    v = (config.GPU_MEMORY_MB or "").strip().lower()
    if v in ("0", "off", "none", "no"):
        return None
    if v:
        try:
            mb = int(float(v))
        except ValueError:
            mb = None
    else:
        mb = _gpu_dedicated_mb()
    if not mb or mb <= 512:
        return None
    base_env["MAYA_OGS_GPU_MINIMUM_MEMORY"] = str(mb)
    return mb


def _pref_engine(user_dir, version):
    u"""人のプリファレンスのビューポート描画エンジン（"DirectX11" / "OpenGL..." / None）。"""
    import re
    p = os.path.join(user_dir, version, "prefs", "userPrefs.mel")
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            m = re.search(r'"vp2RenderingEngine"\s+"([^"]+)"', f.read())
        return m.group(1) if m else None
    except OSError:
        return None


def _launch(label, ttl_minutes=30, version=None, module_paths=None):
    u"""専用 Maya を起動して、すぐ戻る（起動完了は待たない。待つと呼び出し側の時間切れになるため）。
    使用権は起動時に Maya 側へ渡すので、返る session はリスナーが立った瞬間から有効。
    0.3.6: module_paths（検証したい版の .mod のフォルダ）と専用の導入先を、人の導入版より先に読む。"""
    import secrets
    extra = []
    for m in module_paths or []:                 # 先に確かめる（無いフォルダならポートを予約せずに止める）
        m = os.path.abspath(os.path.expanduser(str(m)))
        if not os.path.isdir(m):
            raise RuntimeError("module_paths のフォルダがありません: {}".format(m))
        if m not in extra:
            extra.append(m)
    lo, hi = config.LAUNCH_PORTS
    token = None
    port = None
    for p in range(lo, hi + 1):
        if not _port_free(p):
            continue
        t = "L{}-{}".format(p, secrets.token_hex(8))
        if _reserve_port(p, t):             # 待受前の Maya が選んだポートを、他の起動が選ばない
            port, token = p, t
            break
    if port is None:
        raise RuntimeError("専用 Maya 用の空きポートがありません（{}〜{}。起動中の予約を含む）".format(lo, hi))
    try:
        user_env = _user_env()
        exe = _maya_exe(version)            # 0.3.5: 版の指定（無い版・プリファレンス無しは理由と一覧を返して止まる）
        version = _maya_version(exe)
        if not version:
            raise RuntimeError("Maya の版が分かりません: {}".format(exe))
        app_dir, user_dir = _prepare_app_dir(version, port, tag=_token_id(token))
        own_modules = [os.path.join(app_dir, version, "modules"), os.path.join(app_dir, "modules")]
        for d in own_modules:
            os.makedirs(d, exist_ok=True)       # 専用の導入先（担当が検証用に入れる場所）
        trusted = [_mel_path(app_dir)] + [_mel_path(m) for m in extra]
        _harden_prefs(os.path.join(app_dir, version), trusted)
        os.makedirs(os.path.dirname(_session_file(token)), exist_ok=True)
    except Exception:
        _unreserve_port(port)
        raise
    scripts = config.MAYA_SCRIPTS.replace("\\", "/")
    mel = ('python("import sys; p=r\'{s}\'; sys.path.append(p) if p not in sys.path else None; '
           'import plsmcp_maya; plsmcp_maya.start(port={port})")').format(s=scripts, port=port)

    def _join(name, *paths):
        cur = [p for p in (user_env.get(name) or os.environ.get(name, "")).split(";") if p]
        return ";".join([p for p in paths if os.path.isdir(p)] + cur)
    base_env = {k.upper(): v for k, v in os.environ.items()}
    base_env.update(user_env)                      # Path / PATH の重複と標準変数の欠落を防ぐ
    engine = config.VP2_DEVICE or ("VirtualDeviceDx11" if (_pref_engine(user_dir, version) or "").startswith("DirectX")
                                   else None)
    if engine:
        base_env["MAYA_VP2_DEVICE_OVERRIDE"] = engine     # 人の設定が DirectX 11 なら確実に DirectX 11 で開く
    gpu_mb = _gpu_memory_env(base_env)                    # 0.3.7: テクスチャが 512 MB に収まるよう縮むのを防ぐ
    env = dict(base_env, PLSMCP_PORT=str(port), PLSMCP_DEDICATED="1", PLSMCP_LABEL=str(label)[:80],
               PLSMCP_LEASE_TOKEN=token, PLSMCP_PORT_MOVE="1", PLSMCP_SESSION_FILE=_session_file(token),
               PLSMCP_PORT_RANGE="{}-{}".format(lo, hi), PLSMCP_LEASE_TTL=str(float(ttl_minutes) * 60.0),
               MAYA_APP_DIR=app_dir,
               MAYA_UI_LANGUAGE=config.MAYA_UI_LANGUAGE or os.environ.get("MAYA_UI_LANGUAGE") or "en_US",
               PLSMCP_TRUSTED_PATHS=";".join(trusted), PLSMCP_MODULE_PATHS=";".join(extra),
               PLSMCP_DEDICATED_OFFICIAL_MCP=config.DEDICATED_OFFICIAL_MCP,
               # 0.3.6: 検証したい版 → 専用の導入先 → 人の導入版 の順（同名のモジュールは先に見つけた方を読む）
               MAYA_MODULE_PATH=_join("MAYA_MODULE_PATH", *(extra + own_modules + [
                                      os.path.join(user_dir, version, "modules"), os.path.join(user_dir, "modules")])),
               MAYA_SCRIPT_PATH=_join("MAYA_SCRIPT_PATH", os.path.join(user_dir, version, "scripts"),
                                      os.path.join(user_dir, "scripts")),
               MAYA_PLUG_IN_PATH=_join("MAYA_PLUG_IN_PATH", os.path.join(user_dir, version, "plug-ins"),
                                       os.path.join(user_dir, "plug-ins")))
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    proc = subprocess.Popen([exe, "-command", mel], env=env, creationflags=flags, close_fds=True)
    _LAUNCHED[token] = proc.pid
    try:
        with open(os.path.join(app_dir, APP_DIR_MARKER), "w", encoding="utf-8") as f:
            json.dump({"pid": proc.pid, "port": port, "label": str(label)[:80], "time": time.time()}, f,
                      ensure_ascii=False)
    except OSError:
        pass
    return {"session": token, "port": port, "pid": proc.pid, "exe": exe, "version": version, "status": "starting",
            "prefs": app_dir, "viewport": engine or "（人の設定のまま）",
            "gpu_memory_mb": gpu_mb or base_env.get("MAYA_OGS_GPU_MINIMUM_MEMORY") or "（Maya の測定のまま）",
            "modules": own_modules[1], "module_paths": extra, "trusted": trusted,
            "note": ("起動中（数分かかる）。maya_ping(session=...) が alive を返すまで待ってから使う。"
                     "人のプリファレンスは写しを使うので書き換えない。終わったら maya_release / maya_quit_dedicated")}


@forward("system", read_only=True, idempotent=True)
def maya_info() -> dict[str, Any]:
    """Maya バージョン・シーン名・単位・上軸・fps・レンダラ・ロード済みプラグイン。最初に呼ぶ。"""


@forward("system", read_only=True, idempotent=True)
def maya_command_help(command_name: str) -> dict[str, Any]:
    """maya.cmds コマンドのフラグ一覧。使い方が不確かなコマンドを推測で使う前に確認する。"""


@forward("system", read_only=True, idempotent=True)
def maya_node_type_info(node_type: str, attr_limit: int = 300) -> dict[str, Any]:
    """ノードタイプの継承関係と属性名一覧。"""


@forward("system", read_only=True, idempotent=True)
def maya_search_commands(keyword: str, limit: int = 40) -> dict[str, Any]:
    """maya.cmds のコマンド名を部分一致検索。名前を推測で書く前に実在を確かめる。"""


@forward("system", read_only=True, idempotent=True)
def maya_list_commands(pattern: Optional[str] = None, limit: int = 300) -> dict[str, Any]:
    """このリスナーが持つ全コマンド(plugins/ で追加されたスタジオ固有コマンドを含む)。
    MCPツールとして公開されていないものは maya_call で呼べる。"""


@forward("system")
def maya_call(command_name: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """MCPツール未公開のコマンド(plugins/ 追加分など)を呼ぶ。引数検査と Undo は通常ツールと同じ。"""


@forward("system", read_only=True, idempotent=True)
def maya_recent_output(limit: int = 50,
                       kinds: Annotated[Optional[list[str]], Field(
                           description='["error","warning","info","result","display"] のいずれか')] = None) -> dict[str, Any]:
    """Maya スクリプトエディタの直近出力。ユーザーの手作業や他ツールが出したエラーもここで読める。"""


@forward("system")
def maya_safe_session(enable: bool = True) -> dict[str, Any]:
    """作業中の自動保存を止め、Undo を有効化する(タイムアウトと巻き戻し不能の予防)。"""


@forward("system", idempotent=True)
def maya_reload_plugins() -> dict[str, Any]:
    """Maya 側 plugins/ フォルダを読み直す。"""


@forward("system", idempotent=True)
def maya_load_plugin(plugin: Annotated[str, Field(description="例: fbxmaya, objExport, AbcImport, AbcExport, mayaUsdPlugin, mtoa")]) -> dict[str, Any]:
    """プラグインをロードする。"""


# =========================================================================== host build（0.3.8）
MAYA_IMAGES = ("maya.exe", "mayabatch.exe")


def _maya_processes():
    u"""動いている Maya（maya.exe / mayabatch.exe）の [(pid, 名前)]。"""
    if os.name != "nt":
        return []
    import csv
    import io
    found = []
    for image in MAYA_IMAGES:
        try:
            out = subprocess.run(["tasklist", "/FO", "CSV", "/NH", "/FI", "IMAGENAME eq " + image],
                                 capture_output=True, timeout=30,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        for row in csv.reader(io.StringIO(out.decode("cp932", "replace"))):
            if len(row) >= 2 and row[0].lower() == image:
                try:
                    found.append((int(row[1]), row[0]))
                except ValueError:
                    pass
    return found


def _host_build_gate(session=None):
    u"""ビルドを始めてよいか。人の Maya（専用でない Maya）が動いていれば始めない。
    専用 Maya は、使用権が空いている物・呼んだ担当の物なら閉じる。ほかの担当が使用中なら始めない。
    戻り値: (始めてよいか, 閉じる専用 Maya の [(port, pid, lease の札)], 理由の dict)"""
    procs = _maya_processes()
    if not procs:
        return True, [], {}
    sessions = {s.get("pid"): s for s in (bridge.scan() or []) if s.get("pid")}
    tid = _token_id(session) if session else None
    human, busy, close = [], [], []
    for pid, image in procs:
        s = sessions.get(pid)
        if not s or not s.get("dedicated"):
            human.append({"pid": pid, "image": image, "port": (s or {}).get("port")})
            continue
        lease = s.get("lease") or {}
        if not lease.get("token_id"):
            close.append((s.get("port"), pid, None))
        elif lease["token_id"] == tid:
            close.append((s.get("port"), pid, session))
        else:
            busy.append({"pid": pid, "port": s.get("port"), "label": lease.get("label")})
    if human:
        return False, [], {"reason": u"人の Maya（専用でない Maya）が動いています。閉じてもらってから、もう一度呼んでください"
                                     u"（こちらからは閉じません）", "human_maya": human}
    if busy:
        return False, [], {"reason": u"ほかの担当が使用中の専用 Maya があります: " + u"、".join(
            u"{}（ポート {}）".format(b["label"], b["port"]) for b in busy), "busy_dedicated": busy}
    return True, close, {}


def _close_for_build(close):
    u"""ビルドの前に専用 Maya を閉じる（未保存の変更は捨てる）。閉じなければプロセスごと終了する。"""
    closed = []
    for port, pid, lease in close:
        how = "quit"
        try:
            bridge_for_port(port).call("session_quit_dedicated", {"discard_unsaved": True}, 30, lease)
        except Exception:
            how = "kill"
        if not _wait_pid_exit(pid, 60.0):
            _kill_pid(pid)
            how = "kill"
            _wait_pid_exit(pid, 20.0)
        if lease:
            _cleanup_session(lease, pid)
        closed.append({"port": port, "pid": pid, "how": how, "gone": not _pid_alive(pid)})
    return closed


def _who(session):
    if not session:
        return u"（session なし）"
    try:
        info = bridge_for_port(_session_port(session)).ping(timeout=3.0)
        info = info.get("result", info)
        return u"{}（札 {}）".format((info.get("lease") or {}).get("label") or "?", _token_id(session))
    except Exception:
        return u"（札 {}）".format(_token_id(session))


if "system" in GROUPS:
    from . import hostbuild

    @mcp.tool(name=tool_name("host_build_list"), annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True))
    async def host_build_list() -> dict[str, Any]:
        """Maya の外（Windows の上）で回せるビルドの一覧（名前・スクリプトのフルパス・説明・許している引数）。
        一覧は設定ファイルで人が決める。探す順: PLSMCP_HOST_BUILDS → 利用者ごとの置き場
        （Windows: %LOCALAPPDATA%\\PLsTools\\PLsMayaMCP\\host_builds.json）→ <REPO>\\host_builds.json。"""
        builds, path = hostbuild.load_builds()
        return {"config": path, "config_exists": os.path.isfile(path),
                "searched": [{"where": w, "path": p, "exists": os.path.isfile(p)}
                             for w, p in hostbuild.config_candidates()],
                "builds": [{"name": b["name"], "script": b["script"], "description": b["description"],
                            "args": b["args"], "script_exists": os.path.isfile(b["script"]),
                            "running": (hostbuild.running_job(b["name"]) or {}).get("job")} for b in builds.values()]}

    @mcp.tool(name=tool_name("host_build_start"), annotations=ToolAnnotations(destructiveHint=True, openWorldHint=True))
    async def host_build_start(name: str, args: Optional[dict[str, Any]] = None,
                               session: SessionArg = None) -> dict[str, Any]:
        """一覧にあるビルドのスクリプトを Windows の上で始めて、すぐ job を返す（待たない。host_build_status で状態を読む）。
        args は設定で許した引数だけ（例 {"-Versions": "2027"}）。同じビルドが走っていれば、その job を返す。
        設定で maya_closed=false の項目は Maya の確認をしない（Maya を閉じなくてよい作業）。それ以外は、
        人の Maya が動いている時は始めない（閉じてもらう）。専用 Maya は、使用権が空いている物と、
        session を渡した担当の物を閉じてから始める。ほかの担当が使用中の専用 Maya がある時は始めない。"""
        builds, path = hostbuild.load_builds()
        b = builds.get(name)
        if not b:
            raise RuntimeError(u"一覧に無いビルドです: {}（一覧: {}。設定ファイル: {}）".format(
                name, ", ".join(sorted(builds)) or u"なし", path))
        try:
            argv = hostbuild.build_argv(b, args)
        except ValueError as e:
            raise RuntimeError(str(e)) from None
        if not os.path.isfile(b["script"]):
            raise RuntimeError(u"スクリプトがありません: {}".format(b["script"]))
        cur = hostbuild.running_job(name)
        if cur:
            return {"started": False, "already_running": True, "job": cur["job"], "log": cur["log"],
                    "note": u"同じビルドが走っています。host_build_status で状態を読んでください"}
        ok, close, why = (await anyio.to_thread.run_sync(functools.partial(_host_build_gate, session))
                          if b.get("maya_closed", True) else (True, [], {}))
        if not ok:
            why["started"] = False
            return why
        closed = await anyio.to_thread.run_sync(functools.partial(_close_for_build, close)) if close else []
        if any(not c["gone"] for c in closed):
            return {"started": False, "closed": closed, "reason": u"閉じきれなかった専用 Maya があります"}
        who = _who(session)
        job = await anyio.to_thread.run_sync(functools.partial(hostbuild.start_job, b, argv, who))
        return {"started": not job.get("already_running"), "job": job["job"], "log": job["log"],
                "command": subprocess.list2cmdline(job["cmd"]), "closed_dedicated": closed, "who": who,
                "note": u"ビルドは数分かかります。host_build_status(job) で状態と出力の終わりを読む"}

    @mcp.tool(name=tool_name("host_build_status"), annotations=ToolAnnotations(readOnlyHint=True))
    async def host_build_status(job: str, tail: int = 40) -> dict[str, Any]:
        """ビルドの状態（starting／running／done／failed／stopped／timeout／lost）・終了コード・
        出力の終わりの tail 行・RESULT などの要約行・全部の出力を入れたログのフルパス。"""
        try:
            return await anyio.to_thread.run_sync(functools.partial(hostbuild.status, job, max(0, min(int(tail), 400))))
        except ValueError as e:
            raise RuntimeError(str(e)) from None

    @mcp.tool(name=tool_name("host_build_stop"), annotations=ToolAnnotations(destructiveHint=True))
    async def host_build_stop(job: str, session: SessionArg = None) -> dict[str, Any]:
        """走っているビルドを止める（子のプロセスごと。止めた事と誰が止めたかをログに書く）。"""
        try:
            res = await anyio.to_thread.run_sync(functools.partial(hostbuild.stop_job, job, _who(session)))
        except ValueError as e:
            raise RuntimeError(str(e)) from None
        return {k: res.get(k) for k in ("job", "name", "state", "exit_code", "log", "stopped_by")}


# =========================================================================== scene
@forward("scene", read_only=True, idempotent=True)
def scene_info() -> dict[str, Any]:
    """シーン要約: ファイル・未保存フラグ・種類別ノード数・選択・タイムレンジ。"""


@forward("scene", read_only=True, idempotent=True)
def scene_list_nodes(node_type: Optional[str] = None, pattern: str = "*", dag_only: bool = False,
                     long_names: bool = False, limit: int = 200, offset: int = 0) -> dict[str, Any]:
    """ノード一覧(ページング)。node_type 例: mesh, joint, transform, camera, file。"""


@forward("scene", read_only=True, idempotent=True)
def scene_hierarchy(root: Optional[str] = None, depth: int = 3, include_shapes: bool = False,
                    limit: int = 500) -> dict[str, Any]:
    """DAG 階層ツリー。root 省略でシーン全体(デフォルトカメラ除く)。"""


class _Confirm(BaseModel):
    discard_unsaved: bool


async def _with_unsaved_confirm(ctx, method, params, what, session=None):
    """未保存の変更があるときは、クライアントが対応していれば in-band で確認を取る
    (GG_MayaMCP の elicitation 方式)。未対応なら force フラグを促して止まる。"""
    try:
        return await call(method, params, timeout=300, session=session)
    except RuntimeError as e:
        if "未保存の変更があります" not in str(e):
            raise
        try:
            res = await ctx.elicit(
                message="Maya シーンに未保存の変更があります。破棄して{}を続行しますか？".format(what),
                schema=_Confirm)
        except Exception:
            raise RuntimeError(str(e) + "\n(このクライアントは確認ダイアログに対応していません)") from None
        if isinstance(res, AcceptedElicitation) and res.data.discard_unsaved:
            return await call(method, dict(params, force=True), timeout=300, session=session)
        raise RuntimeError("ユーザーが未保存の変更の破棄を承認しませんでした。scene_save で保存してから再実行してください") from None


if "scene" in GROUPS:
    @mcp.tool(name=tool_name("scene_new"), annotations=ToolAnnotations(destructiveHint=True))
    async def scene_new(ctx: Context, force: bool = False, session: SessionArg = None) -> dict[str, Any]:
        """新規シーン。未保存の変更があれば確認を取る(force=true は破棄が明示された時のみ)。"""
        return await _with_unsaved_confirm(ctx, "scene_new", {"force": force}, "新規シーン作成", session)

    @mcp.tool(name=tool_name("scene_open"), annotations=ToolAnnotations(destructiveHint=True))
    async def scene_open(ctx: Context, path: str, force: bool = False, session: SessionArg = None) -> dict[str, Any]:
        """シーンを開く。未保存の変更があれば確認を取る。"""
        try:
            safety.check_path(path)
        except PermissionError as e:
            raise RuntimeError(str(e)) from None
        return await _with_unsaved_confirm(ctx, "scene_open", {"path": path, "force": force}, "シーンを開く操作",
                                           session)


@forward("scene", path_params=("path",), timeout=300)
def scene_save(path: Optional[str] = None) -> dict[str, Any]:
    """シーン保存(.ma/.mb)。path 省略で上書き保存。"""


@forward("scene", path_params=("path",), timeout=600)
def scene_import(path: str, namespace: Optional[str] = None, group_name: Optional[str] = None) -> dict[str, Any]:
    """FBX/OBJ/ABC/USD(Z)/MA/MB を読み込み、新規トップノードを返す。"""


@forward("scene", path_params=("path",), timeout=600)
def scene_export(path: str, nodes: Optional[list[str]] = None, overwrite: bool = False) -> dict[str, Any]:
    """拡張子で形式判定して書き出し(.fbx .obj .abc .usd .ma .mb)。nodes 指定で選択書き出し。"""


@forward("scene", read_only=True, idempotent=True)
def scene_missing_files() -> dict[str, Any]:
    """テクスチャ・リファレンス・キャッシュ・音声のリンク切れ一覧。"""


@forward("scene", idempotent=True)
def scene_snapshot(name: str = "default") -> dict[str, Any]:
    """現在の全トランスフォームの状態を記録。変更前に呼ぶ。"""


@forward("scene", read_only=True, idempotent=True)
def scene_compare_snapshot(name: str = "default", limit: int = 200) -> dict[str, Any]:
    """スナップショットとの差分(追加/削除/変更ノード)。意図しない変更がないか確認する。"""


# =========================================================================== nodes / selection
@forward("nodes")
def node_create(
    kind: Annotated[str, Field(description="cube/sphere/cylinder/plane/cone/torus/pipe/prism/locator/joint/camera/group/"
                                           "nurbsCircle/directionalLight/pointLight/spotLight/areaLight/ambientLight/"
                                           "aiSkyDomeLight/aiAreaLight/任意のノードタイプ")],
    name: Optional[str] = None, parent: Optional[str] = None,
    translate: Optional[Vec3] = None, rotate: Optional[Vec3] = None, scale: Optional[Vec3] = None,
    options: Annotated[Optional[dict[str, Any]], Field(description="作成コマンドへ渡す追加フラグ 例 {'width':2,'subdivisionsX':4}")] = None,
) -> dict[str, Any]:
    """ノード作成。戻り値の node(フルパス)を以降の操作に使う。"""


@forward("nodes", destructive=True)
def node_delete(nodes: Nodes) -> dict[str, Any]:
    """ノード削除(Undo可)。"""


@forward("nodes")
def node_duplicate(node: str, name: Optional[str] = None, instance: bool = False,
                   upstream_graph: bool = False, count: int = 1) -> dict[str, Any]:
    """複製/インスタンス。"""


@forward("nodes")
def node_rename(node: str, new_name: str) -> dict[str, Any]:
    """リネーム。"""


@forward("nodes")
def node_parent(nodes: Nodes, parent: Optional[str] = None, keep_world_transform: bool = True) -> dict[str, Any]:
    """親子付け。parent 省略でワールド直下へ。"""


@forward("nodes", read_only=True, idempotent=True)
def node_get_transform(node: str, space: Literal["world", "object"] = "world") -> dict[str, Any]:
    """移動・回転・スケール・ピボット・行列。"""


@forward("nodes", idempotent=True)
def node_set_transform(node: str, translate: Optional[Vec3] = None, rotate: Optional[Vec3] = None,
                       scale: Optional[Vec3] = None, space: Literal["world", "object"] = "world",
                       relative: bool = False) -> dict[str, Any]:
    """トランスフォーム設定。設定後の値を返す。"""


@forward("nodes")
def node_freeze_transform(nodes: Nodes, translate: bool = True, rotate: bool = True, scale: bool = True) -> dict[str, Any]:
    """フリーズトランスフォーム。"""


@forward("nodes", idempotent=True)
def node_center_pivot(nodes: Nodes) -> dict[str, Any]:
    """ピボットを中心へ。"""


@forward("nodes", read_only=True, idempotent=True)
def node_info(node: str) -> dict[str, Any]:
    """ノード詳細: 型・継承・親子・シェイプ・ヒストリ・ユーザー属性・ロック・リファレンス有無・bbox。"""


@forward("nodes", read_only=True, idempotent=True)
def selection_get(long_names: bool = False, include_components: bool = True) -> dict[str, Any]:
    """現在の選択(ユーザーが Maya で選んだものを受け取る入口)。"""


@forward("nodes", idempotent=True)
def selection_set(items: Optional[list[str]] = None, add: bool = False, clear: bool = False) -> dict[str, Any]:
    """選択を設定。コンポーネント(pCube1.f[0:3])可。"""


# =========================================================================== attrs
@forward("attrs", read_only=True, idempotent=True)
def attr_list(node: str, keyable_only: bool = True, user_defined: bool = False, pattern: Optional[str] = None,
              with_values: bool = True, limit: int = 200, offset: int = 0) -> dict[str, Any]:
    """属性一覧(値つき)。pattern はワイルドカード(例 'translate*')。"""


@forward("attrs", read_only=True, idempotent=True)
def attr_get(node: str, attr: str) -> dict[str, Any]:
    """属性値・型・ロック・入力接続・enum 選択肢。"""


@forward("attrs", idempotent=True)
def attr_set(node: str, attr: str, value: Any, unlock: bool = False) -> dict[str, Any]:
    """属性設定。double3 は [x,y,z]、enum は名前でも可。入力接続がある属性は拒否。"""


@forward("attrs")
def attr_add(node: str, name: str,
             attr_type: Literal["double", "float", "long", "bool", "enum", "string", "double3", "float3",
                                "message", "matrix"] = "double",
             default: Any = None, min_value: Optional[float] = None, max_value: Optional[float] = None,
             keyable: bool = True, enum_names: Optional[list[str]] = None) -> dict[str, Any]:
    """カスタム属性追加。"""


@forward("attrs", idempotent=True)
def attr_connect(source: str, destination: str, force: bool = False) -> dict[str, Any]:
    """'node.attr' → 'node.attr' を接続。"""


@forward("attrs", idempotent=True)
def attr_disconnect(source: str, destination: str) -> dict[str, Any]:
    """接続を切断。"""


@forward("attrs", read_only=True, idempotent=True)
def attr_connections(node: str, attr: Optional[str] = None, direction: Literal["in", "out", "both"] = "both",
                     limit: int = 200) -> dict[str, Any]:
    """接続一覧。"""


# =========================================================================== refs
@forward("refs", read_only=True, idempotent=True)
def reference_list(limit: int = 200) -> dict[str, Any]:
    """リファレンス一覧(パス・名前空間・ロード状態・リンク切れ)。"""


@forward("refs", path_params=("path",), timeout=300)
def reference_create(path: str, namespace: Optional[str] = None) -> dict[str, Any]:
    """ファイルをリファレンスとして読み込む。"""


@forward("refs", timeout=300)
def reference_set_loaded(reference: str, loaded: bool = True) -> dict[str, Any]:
    """リファレンスのロード / アンロード(重いシーンの軽量化)。"""


@forward("refs", path_params=("path",), timeout=300)
def reference_replace(reference: str, path: str) -> dict[str, Any]:
    """リファレンス先ファイルを差し替える(リンク切れ修復・バージョン差し替え)。"""


@forward("refs", read_only=True, idempotent=True)
def namespace_list(root: str = ":", recursive: bool = True) -> dict[str, Any]:
    """名前空間の一覧とノード数。"""


# =========================================================================== curve
@forward("curve")
def curve_create(shape: Literal["circle", "square", "cube", "diamond", "arrow", "custom"] = "circle",
                 name: Optional[str] = None, degree: int = 1, scale: float = 1.0,
                 normal: Optional[Vec3] = None, points: Optional[list[Vec3]] = None,
                 translate: Optional[Vec3] = None) -> dict[str, Any]:
    """リグ用コントローラ等の NURBS カーブを作る。"""


@forward("curve", read_only=True, idempotent=True)
def curve_info(curve: str) -> dict[str, Any]:
    """カーブのスパン・次数・CV・長さ。"""


# =========================================================================== mesh
@forward("mesh", read_only=True, idempotent=True)
def mesh_info(mesh: str) -> dict[str, Any]:
    """頂点/面/三角数、UVセット、bbox、non-manifold・lamina 数(検品用)。"""


@forward("mesh")
def mesh_extrude(components: list[str], local_translate_z: float = 0.1, divisions: int = 1,
                 keep_faces_together: bool = True) -> dict[str, Any]:
    """フェース押し出し。components 例 ['pCube1.f[1]']。"""


@forward("mesh")
def mesh_bevel(targets: list[str], fraction: float = 0.2, segments: int = 1, chamfer: bool = True) -> dict[str, Any]:
    """ベベル。メッシュ名またはエッジ成分。"""


@forward("mesh")
def mesh_smooth(mesh: str, divisions: int = 1) -> dict[str, Any]:
    """スムース(分割)。"""


@forward("mesh")
def mesh_combine(meshes: list[str], name: Optional[str] = None, merge_uv_sets: bool = True) -> dict[str, Any]:
    """結合。"""


@forward("mesh")
def mesh_separate(mesh: str) -> dict[str, Any]:
    """シェル単位で分離。"""


@forward("mesh")
def mesh_boolean(mesh_a: str, mesh_b: str, operation: Literal["union", "difference", "intersection"] = "difference",
                 name: Optional[str] = None) -> dict[str, Any]:
    """ブーリアン。"""


@forward("mesh")
def mesh_mirror(mesh: str, axis: Literal["x", "y", "z"] = "x",
                direction: Literal["negative", "positive"] = "negative", merge: bool = True) -> dict[str, Any]:
    """ミラー(ワールド軸)。"""


@forward("mesh", destructive=True)
def mesh_reduce(mesh: str, percentage: float = 50.0, keep_border: bool = True,
                keep_uv_border: bool = True) -> dict[str, Any]:
    """ポリゴンリダクション(AI生成/スキャンモデルの軽量化)。"""


@forward("mesh")
def mesh_cleanup(meshes: list[str], merge_distance: float = 0.0001, delete_history: bool = True,
                 conform_normals: bool = True) -> dict[str, Any]:
    """頂点マージ・法線統一・ヒストリ削除。結果の mesh_info を返す。"""


@forward("mesh")
def mesh_auto_uv(mesh: str, method: Literal["automatic", "planar", "camera"] = "automatic", planes: int = 6,
                 unfold: bool = True, layout: bool = True) -> dict[str, Any]:
    """自動UV(投影→Unfold→Layout)。"""


# =========================================================================== material
@forward("material", read_only=True, idempotent=True)
def material_list(limit: int = 200) -> dict[str, Any]:
    """シェーディンググループとシェーダ・割当先一覧。"""


@forward("material")
def material_create(name: str = "mcpMaterial", shader_type: str = "standardSurface",
                    base_color: Optional[Vec3] = None, roughness: Optional[float] = None,
                    metalness: Optional[float] = None) -> dict[str, Any]:
    """シェーダ+SG 作成。shader_type: standardSurface/openPBRSurface/lambert/blinn/aiStandardSurface。"""


@forward("material", idempotent=True)
def material_assign(material: str, targets: list[str]) -> dict[str, Any]:
    """割当(オブジェクト/フェース)。"""


@forward("material", idempotent=True)
def material_set_params(material: str, params: Annotated[dict[str, Any], Field(
        description="スロット名(base_color/roughness/metalness/emission_color/emission/opacity/specular)または実属性名 → 値")]) -> dict[str, Any]:
    """シェーダパラメータ設定。"""


@forward("material", path_params=("path",))
def material_set_texture(material: str,
                         slot: Annotated[str, Field(description="base_color/roughness/metalness/normal/emission_color/opacity/実属性名")],
                         path: str, color_space: Optional[str] = None,
                         uv_tiling: Optional[list[float]] = None) -> dict[str, Any]:
    """テクスチャ接続(file+place2d。normal は bump2d tangent space、スカラーは Raw)。"""


@forward("material", path_params=("path",))
def light_create_hdri(path: str, name: str = "mcpSkyDome", intensity: float = 1.0) -> dict[str, Any]:
    """HDRI ドームライト(Arnold aiSkyDomeLight)。"""


# =========================================================================== anim
@forward("anim")
def anim_set_key(node: str, attributes: Optional[list[str]] = None, time: Optional[float] = None,
                 value: Optional[float] = None) -> dict[str, Any]:
    """キー設定。value 指定時は attributes を1つに。"""


@forward("anim", read_only=True, idempotent=True)
def anim_get_keys(node: str, attribute: Optional[str] = None, limit: int = 500) -> dict[str, Any]:
    """キー一覧(時間・値・接線)。"""


@forward("anim", destructive=True)
def anim_delete_keys(node: str, attribute: Optional[str] = None, start: Optional[float] = None,
                     end: Optional[float] = None) -> dict[str, Any]:
    """キー削除(範囲指定可)。"""


@forward("anim", idempotent=True)
def anim_set_time_range(start: Optional[float] = None, end: Optional[float] = None,
                        anim_start: Optional[float] = None, anim_end: Optional[float] = None,
                        fps: Optional[int] = None) -> dict[str, Any]:
    """再生範囲・アニメーション範囲・fps 設定。"""


@forward("anim", idempotent=True)
def anim_set_current_time(frame: float) -> dict[str, Any]:
    """現在フレーム移動。"""


@forward("anim", idempotent=True)
def anim_set_tangents(node: str,
                      in_type: Literal["auto", "spline", "linear", "flat", "stepped", "clamped", "plateau"] = "auto",
                      out_type: Literal["auto", "spline", "linear", "flat", "stepped", "clamped", "plateau"] = "auto",
                      attribute: Optional[str] = None, start: Optional[float] = None,
                      end: Optional[float] = None) -> dict[str, Any]:
    """接線タイプ変更。"""


@forward("anim", timeout=900)
def anim_bake(nodes: Nodes, start: Optional[float] = None, end: Optional[float] = None,
              attributes: Optional[list[str]] = None, simulation: bool = True, sample: float = 1.0) -> dict[str, Any]:
    """ベイク(コンストレイント/シミュレーション結果をキー化)。"""


# =========================================================================== rig
@forward("rig")
def rig_create_joint_chain(positions: list[Vec3], prefix: str = "jnt", parent: Optional[str] = None,
                           orient: str = "xyz", secondary_axis: str = "yup") -> dict[str, Any]:
    """ワールド座標列からジョイントチェーン作成+ジョイントオリエント。"""


@forward("rig")
def rig_ik_handle(start_joint: str, end_joint: str,
                  solver: Literal["ikRPsolver", "ikSCsolver", "ikSplineSolver"] = "ikRPsolver",
                  name: Optional[str] = None, curve: Optional[str] = None) -> dict[str, Any]:
    """IKハンドル作成。"""


@forward("rig")
def rig_constraint(kind: Literal["parent", "point", "orient", "scale", "aim", "poleVector"], drivers: Nodes,
                   driven: str, maintain_offset: bool = True, aim_vector: Optional[Vec3] = None,
                   up_vector: Optional[Vec3] = None, world_up_type: Optional[str] = None,
                   world_up_object: Optional[str] = None, skip_translate: Optional[list[str]] = None,
                   skip_rotate: Optional[list[str]] = None) -> dict[str, Any]:
    """コンストレイント作成。"""


@forward("rig", timeout=600)
def rig_skin_bind(joints: Nodes, mesh: str, max_influences: int = 4,
                  bind_method: Literal["closest_distance", "closest_hierarchy", "heat_map", "geodesic_voxel"] = "closest_distance",
                  skin_method: Literal["linear", "dual_quaternion", "blend"] = "linear",
                  normalize: bool = True, name: Optional[str] = None) -> dict[str, Any]:
    """スキンバインド。"""


@forward("rig", read_only=True, idempotent=True)
def rig_skin_info(mesh: str, sample_vertices: Optional[list[int]] = None) -> dict[str, Any]:
    """skinCluster 情報。sample_vertices で頂点ウェイトを取得。"""


@forward("rig", timeout=600)
def rig_skin_copy_weights(source_mesh: str, target_meshes: list[str],
                          surface_association: str = "closestPoint",
                          influence_association: list[str] = ["label", "closestJoint", "oneToOne"]) -> dict[str, Any]:  # noqa: B006
    """ウェイトコピー(両方バインド済みであること)。"""


@forward("rig")
def deformer_create(kind: Literal["blendShape", "cluster", "lattice", "bend", "twist", "wave", "sine", "squash",
                                  "flare", "wrap", "deltaMush", "tension", "proximityWrap"],
                    targets: Nodes, name: Optional[str] = None,
                    options: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """デフォーマ作成。blendShape は [ターゲット..., ベース]、wrap は [対象..., ドライバ]。"""


# =========================================================================== viewport
if "viewport" in GROUPS:
    @mcp.tool(name=tool_name("viewport_capture"), annotations=ToolAnnotations(readOnlyHint=True))
    async def viewport_capture(width: int = 960, height: int = 540, camera: Optional[str] = None,
                               frame: Optional[float] = None,
                               display: Optional[Literal["wireframe", "smooth", "textured"]] = None,
                               session: SessionArg = None):
        """ビューポートを画像で取得(AIが結果を見て判断するための視覚フィードバック)。"""
        res = await call("viewport_capture", {"width": width, "height": height, "camera": camera,
                                              "frame": frame, "display": display}, timeout=120, session=session)
        path = res["path"]
        try:
            with open(path, "rb") as f:
                data = f.read()
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
        return [Image(data=data, format="png"), json.dumps({k: v for k, v in res.items() if k != "path"})]


@forward("viewport", idempotent=True)
def viewport_frame(nodes: Optional[list[str]] = None, camera: Optional[str] = None,
                   all_objects: bool = False) -> dict[str, Any]:
    """ビューをノードにフィット。"""


@forward("viewport")
def camera_look_at(camera: str, target: str, distance: Optional[float] = None,
                   position: Optional[Vec3] = None) -> dict[str, Any]:
    """カメラを配置して対象へ向ける。"""


# =========================================================================== verify
@forward("verify", read_only=True, idempotent=True)
def measure_bbox(nodes: Nodes) -> dict[str, Any]:
    """ワールド bbox(min/max/size/center)。"""


@forward("verify", read_only=True, idempotent=True)
def measure_distance(node_a: str, node_b: str,
                     mode: Literal["pivot", "bbox_center", "bbox_gap"] = "pivot") -> dict[str, Any]:
    """距離計測。bbox_gap は軸ごとの隙間(負=重なり)。"""


@forward("verify", read_only=True, idempotent=True)
def assert_checks(checks: Annotated[list[dict[str, Any]], Field(description=(
        "検証条件の配列。type: exists/not_exists/attr_equals/bbox_size/bbox_min_y_gte/distance_lte/count/parent_is。"
        "例 {'type':'attr_equals','node':'pCube1','attr':'translateY','value':2,'tol':0.001}"))]) -> dict[str, Any]:
    """決定論的アサーション。作業完了を報告する前に必ず実行し all_passed を確認する。"""


# =========================================================================== history
@forward("history")
def history_undo(steps: int = 1) -> dict[str, Any]:
    """Undo。ツール1回=1ステップ。"""


@forward("history")
def history_redo(steps: int = 1) -> dict[str, Any]:
    """Redo。"""


@forward("history", read_only=True, idempotent=True)
def history_status() -> dict[str, Any]:
    """Undo キューの状態。"""


# =========================================================================== approved scripts
@forward("scripts", read_only=True, idempotent=True)
def script_list_approved() -> dict[str, Any]:
    """承認済みスクリプト(スタジオが置いた .py)の一覧と main() の引数。静的解析のみで実行はしない。"""


@forward("scripts", timeout=600)
def script_run_approved(name: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """承認済みスクリプトの main(**params) を実行する。任意コード実行の許可は不要。
    定型作業はその場限りのコードではなくこちらを使う。"""


@forward("scripts", read_only=True, idempotent=True)
def script_permissions() -> dict[str, Any]:
    """コード実行まわりの許可状態(なぜ実行できないかを自分で確認するため)。"""


# =========================================================================== script (opt-in)
if "script" in GROUPS:
    @mcp.tool(name=tool_name("script_write_module"), annotations=ToolAnnotations(destructiveHint=True))
    async def script_write_module(name: str, code: str, overwrite: bool = False,
                                  session: SessionArg = None) -> dict[str, Any]:
        """コードを .py ファイルとして保存する(実行はしない)。保存後 script_run_approved で実行できる。
        その場限りの exec より、ファイルに残す方が差分確認・再利用ができて安全。"""
        try:
            safety.check_python(code)
        except safety.UnsafeCode as e:
            raise RuntimeError(str(e)) from None
        return await call("script_write_module", {"name": name, "code": code, "overwrite": overwrite},
                          session=session)

    @mcp.tool(name=tool_name("script_exec_python"),
              annotations=ToolAnnotations(destructiveHint=True, openWorldHint=True))
    async def script_exec_python(code: str, session: SessionArg = None) -> dict[str, Any]:
        """【最終手段】Maya内で Python 実行。cmds/mel/om が使用可。変数 result の値を返す。
        専用ツールで実現できる操作には使わない。危険な import/ファイル削除等は静的検査で拒否される。"""
        try:
            safety.check_python(code)
        except safety.UnsafeCode as e:
            raise RuntimeError(str(e)) from None
        return await call("script_exec_python", {"code": code}, timeout=300, session=session)

    @mcp.tool(name=tool_name("script_exec_mel"),
              annotations=ToolAnnotations(destructiveHint=True, openWorldHint=True))
    async def script_exec_mel(code: str, session: SessionArg = None) -> dict[str, Any]:
        """【最終手段】Maya内で MEL 実行。"""
        try:
            safety.check_mel(code)
        except safety.UnsafeCode as e:
            raise RuntimeError(str(e)) from None
        return await call("script_exec_mel", {"code": code}, timeout=300, session=session)


# =========================================================================== resources / prompts
@mcp.resource("maya://scene/info", mime_type="application/json")
async def res_scene_info() -> str:
    """現在のシーン要約(scene_info と同じ)。"""
    return json.dumps(await call("scene_info"), ensure_ascii=False)


@mcp.resource("maya://selection", mime_type="application/json")
async def res_selection() -> str:
    """現在の選択。"""
    return json.dumps(await call("selection_get"), ensure_ascii=False)


@mcp.resource("maya://output/recent", mime_type="application/json")
async def res_output() -> str:
    """Maya スクリプトエディタの直近出力。"""
    return json.dumps(await call("maya_recent_output", {"limit": 50}), ensure_ascii=False)


@mcp.prompt()
def maya_task(goal: str) -> str:
    """Maya作業を『把握→計画→実行→検証』の手順で進めさせるプロンプト。"""
    return (
        "目標: {}\n\n"
        "1. maya_info と scene_info で環境を把握し、前提(単位/上軸/既存ノード)を1行で述べる。\n"
        "2. 手順を箇条書きで計画し、破壊的操作があればユーザーに確認する。\n"
        "3. scene_snapshot を取ってから実行する。\n"
        "4. scene_compare_snapshot と assert_checks で目標を数値で検証する。\n"
        "5. viewport_capture で見た目を確認し、結果と未達事項を報告する。".format(goal)
    )


# =========================================================================== external (opt-in)
if "external" in GROUPS:
    from . import external
    external.register(mcp, call)


def main():
    mcp.run()


if __name__ == "__main__":
    main()
