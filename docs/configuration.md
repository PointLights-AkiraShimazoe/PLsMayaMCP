# 設定（環境変数）

[← ドキュメント一覧](README.md)

ふだんは `setup.bat` が必要な値を書くので、触る必要はありません。変えたい時は `setup.bat` のオプション（[install.md](install.md#setupbat-のオプション)）を使うのが確実です。

## どこに書くか

| 読む側 | 書く場所 |
|---|---|
| MCP サーバ | AI クライアントの MCP 設定の `env`（Claude Desktop の `claude_desktop_config.json`、Codex の `config.toml` の `[mcp_servers.plsmaya.env]` など） |
| 専用 Maya | MCP サーバの環境をそのまま引き継ぐ（サーバ側に書けばよい） |
| 人の Maya | Maya の起動環境（`Maya.env` など） |

表の「Maya 側で読む」とある変数は、人の Maya では Maya の起動環境に書きます。

## 一覧

| 変数 | 既定 | 内容 |
|---|---|---|
| `PLSMCP_PORT` | 7890 | 既定の Maya（`session` なしの宛先）のポート |
| `PLSMCP_TOKEN` | なし | 共有トークン（Maya とサーバの両方に同じ値） |
| `PLSMCP_TIMEOUT` | 60 | 1 呼び出しの既定タイムアウト秒 |
| `PLSMCP_PROFILE` | standard | 公開するツールの範囲。`core` / `standard` / `full`。`core,rig` のように追加も可 |
| `PLSMCP_EXEC` | 1 | 任意コード実行（`script_exec_python` / `script_exec_mel` / `script_write_module`）。サーバの env で 0 にするとツール非公開、Maya の起動環境で 0 にするとその Maya で実行禁止 |
| `PLSMCP_COMMANDPORT` | 7001 | ブートストラップに使う Maya の commandPort |
| `PLSMCP_AUTO_BOOTSTRAP` | 1 | 接続失敗時に commandPort からリスナーの起動を試みる |
| `PLSMCP_SESSION_SCAN` | 9 | `maya_sessions` が走査するポート数（7890〜7899） |
| `PLSMCP_MAYA_EXE` | 最新の Maya | `maya_launch` で `version` を省略した時に使う `maya.exe` |
| `PLSMCP_LAUNCH_PORT_MIN` / `_MAX` | 7891 / 7899 | 専用 Maya に使うポートの範囲 |
| `PLSMCP_LEASE_TTL` | 1800 | 使用権の既定の期限（秒。使うたびに延長） |
| `PLSMCP_USER_MAYA_APP_DIR` | `ドキュメント\maya` | 利用者の Maya のユーザーフォルダ（専用 Maya はここのプリファレンスを写す） |
| `PLSMCP_MAYA_UI_LANGUAGE` | en_US | 専用 Maya の UI 言語 |
| `PLSMCP_VP2_DEVICE` | 自動 | 専用 Maya のビューポートの描画デバイス |
| `PLSMCP_GPU_MEMORY_MB` | 自動 | 専用 Maya に渡す GPU メモリ（MB）。未指定なら PC の GPU の専用メモリを測って `MAYA_OGS_GPU_MINIMUM_MEMORY` に渡す。`0` / `off` で渡さない（[multi-maya.md](multi-maya.md#テクスチャが縮まない)） |
| `PLSMCP_HOST_BUILDS` | 利用者ごとの置き場、無ければ `<REPO>\host_builds.json` | `host_build_*` で回してよいビルドの一覧（[tools.md](tools.md#ホストでビルドを回すsystem)）。`host_builds.example.json` をコピーして作る。利用者ごとの置き場は Windows では `%LOCALAPPDATA%\PLsTools\PLsMayaMCP\host_builds.json`（PLsMayaMCP を入れ直しても消えない） |
| `PLSMCP_DEDICATED_OFFICIAL_MCP` | off | 専用 Maya で Autodesk の公式 Maya MCP Server（2027.3 以降）を止めるか。`off` = 止める、`keep` = 人のプリファレンスのまま（[multi-maya.md](multi-maya.md#公式の-maya-mcp-server-と一緒に使う)） |
| `PLSMCP_HOST_BUILD_LOGS` | `<REPO>\_host_build_logs` | `host_build_*` のログと job の置き場 |
| `PLSMCP_DEDICATED_APP_ROOT` | `<REPO>\_dedicated_maya_app` | 専用 Maya のプリファレンス（写し）の置き場 |
| `PLSMCP_TOOL_STYLE` | underscore | `dot` にすると `scene.info` 形式 |
| `PLSMCP_SCRIPT_DIRS` | `~/plsmcp_scripts` | 承認済みスクリプトの探索先（`;` 区切り。Maya 側で読む） |
| `PLSMCP_PLUGIN_DIRS` | なし | 追加のプラグインフォルダ（`;` 区切り。Maya 側で読む） |
| `PLSMCP_ENABLE_EXTERNAL` | 0 | 1 で PolyHaven / Sketchfab / Rodin を公開 |
| `PLSMCP_ALLOWED_ROOTS` | なし | `;` 区切り。ファイル I/O をこの配下に制限（空なら制限なし） |
| `PLSMCP_DOWNLOAD_DIR` | `%TEMP%\plsmcp_downloads` | 外部アセットの保存先 |
| `SKETCHFAB_API_KEY` / `RODIN_API_KEY` / `FAL_KEY` | なし | 外部連携のキー |
| `PLSMCP_DEBUG` | 0 | Maya 側でトレースバック全文を返す |
| `PLSMCP_HOST` | 127.0.0.1 | サーバが接続する Maya リスナーのホスト |
| `PLSMCP_ALLOW_REMOTE` | なし | Maya 側で読む。1 にした時だけ、リスナーを localhost 以外で待ち受けられる（勧めません） |

`PLSMCP_ALLOW_EXEC` / `PLSMCP_DEDICATED_ALLOW_EXEC` は 0.3.4 で廃止しました（参照しません）。
