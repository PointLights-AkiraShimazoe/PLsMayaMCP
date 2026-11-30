# うまくいかない時

[← ドキュメント一覧](README.md)

## まず見るもの

| 見るもの | 場所 | 分かること |
|---|---|---|
| セットアップの結果 | `<REPO>\setup_report.txt` | どの段階で失敗したか（`[NG]` / `[!!]` の行） |
| 診断だけ行う | `<REPO>\setup.bat --check` | 何も書き換えずに、今の状態を確かめる |
| Maya の出力 | AI に `maya_recent_output` を呼ばせる | Maya 側の警告・エラー |
| コード実行の許可 | AI に `script_permissions` を呼ばせる | 任意コードを実行できない理由 |

`setup_report.txt` を AI に見せて「直して」と頼むのが早道です。

---

## インストール

[install.md の「うまくいかない時」](install.md#うまくいかない時) と [install-for-ai.md の「うまくいかない時」](install-for-ai.md#うまくいかない時) を見てください。

---

## 使っている時

| 症状 | 原因と直し方 |
|---|---|
| AI に Maya のツールが出てこない | AI クライアントが再起動されていない。Claude Desktop はタスクトレイからも終了して起動し直す |
| `maya_launch` が失敗する | エラー文に理由と起動できる版の一覧が出ます。[multi-maya.md の「起動できない時」](multi-maya.md#起動できない時) |
| `maya_ping(session=…)` がずっと `alive: false` | Maya の画面でダイアログ（ライセンスのサインイン、プラグインの警告など）が出て止まっていないか確かめる |
| `session` なしの `maya_ping` が `alive: false` | 人の Maya でリスナーが動いていないだけ。人の Maya を使う時は [usage.md](usage.md#人が開いている-maya-を使う) の手順で起動する |
| 専用 Maya でテクスチャが縮む・崩れる（「Viewport textures have been optimized to fit within available GPU ram」） | Maya が GPU メモリを測れず 512 MB と見ている。0.3.7 から `maya_launch` が GPU の専用メモリを渡す。`maya_launch` の戻り値の `gpu_memory_mb` と、専用 Maya の `cmds.ogs(gpuMemoryTotal=True)` を確かめる（[multi-maya.md](multi-maya.md#テクスチャが縮まない)） |
| 専用 Maya が応答しない（`Timeout`、`maya_quit_dedicated` も Timeout） | 確認画面かメインスレッドの停止。`maya_quit_dedicated(session, force=true)` でプロセスごと終了できる（使用権を持っている時だけ）。0.3.6 から安全確認の画面は出ない（[multi-maya.md](multi-maya.md#安全確認で止まらない)） |
| 専用 Maya でプラグインが読み込まれない | 信頼されていない場所のプラグインは拒否される。専用の導入先（`modules`）に入れるか、`dedicated.trust_path()` で足す |
| 専用 Maya で自分の導入版ではなく利用者の導入版が読まれる | `maya_launch(module_paths=[...])` か `dedicated.prefer_dev()`（[multi-maya.md](multi-maya.md#検証したい版を先に読む)） |
| `SessionBusy` が返る | 別の担当がその Maya を使っている。`maya_sessions` で空いている Maya を探すか、`maya_launch` で専用 Maya を起動する |
| `LeaseLost` が返る | 自分の使用権が切れた・解放された。`maya_claim` で取り直すか、`maya_launch` で起動し直す |
| `scene_new` / `scene_open` が止まる | 未保存の変更がある。AI クライアントが確認画面に対応していない場合（Codex など）は、破棄してよい時だけ `force=true` |
| 任意コードが「安全検査で拒否」になる | 検査に引っかかる書き方をしている。返ってきた代わりのツールを使うか、承認済みスクリプトにする（[safety.md](safety.md)） |
| ツールの呼び出しが時間切れになる | 重い処理（大きなシーンの読み込み、ベイクなど）。Codex は `tool_timeout_sec = 300` を設定。`maya_ping` で busy の内容が分かる |
| 新しく置いた plugins のコマンドが見えない | `maya_reload_plugins` を呼ぶ |

---

## サーバ単体の確認

**まず単体で起動できるかを見るのが早い**（何も出ずに待機すれば成功。Ctrl+C で終了）:

```powershell
cd <REPO>\server
uv run plsmaya-mcp
```

MCP Inspector（AI を挟まずに MCP サーバを直接呼べる公式のデバッグツール。Node 22.19 以上）:

```powershell
# ツール一覧
npx @modelcontextprotocol/inspector --cli uv run --directory <REPO>\server plsmaya-mcp --method tools/list
# Maya に届くか
npx @modelcontextprotocol/inspector --cli uv run --directory <REPO>\server plsmaya-mcp --method tools/call --tool-name maya_ping
```

| 症状 | 原因と直し方 |
|---|---|
| `ModuleNotFoundError: No module named 'mcp.server.fastmcp'` | mcp 2.x が入っている。`pyproject.toml` で `mcp>=1.12,<2` に固定しているので、`uv sync` し直す |
| `program not found` / 起動直後に落ちる | 登録の `command` が `.venv` の実行ファイルのフルパスになっているか確かめる（`setup.bat` をやり直す） |
| Codex で起動が時間切れになる | `startup_timeout_sec = 60` を足す |

### commandPort からリスナーを入れる

モジュール定義もリスナーも無い Maya でも、commandPort が開いていれば使えます。Maya で次を実行しておくと、AI の `maya_bootstrap` がリスナーを起動します。

```python
import maya.cmds as cmds
cmds.commandPort(name=":7001", sourceType="mel")
```

---

## テスト

```powershell
cd <REPO>
uv run --directory server --with pytest pytest ..\tests -q
```

モック Maya（`tests/fake_maya`）で動くので、Maya が無い環境でも実行できます。
