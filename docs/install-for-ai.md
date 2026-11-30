# AI 向けインストール手順書

**この文書は、利用者から PLsMayaMCP のインストールを頼まれた AI（Claude・Codex など）が読むための手順書です。** 上から順に進めると、インストールから動作確認まで終わります。人が自分で進める場合も同じ手順で構いません。人向けのかんたんな手順は [install.md](install.md) にあります。

![セットアップの進め方](setup-flow.svg)

図に入れていない条件:

- AI が Windows のコマンドを実行できる場合（Claude Code など）は、2 も AI が行います
- setup.bat が Claude Desktop を再起動した場合、3 は不要です
- 4 でレポートが NG の時は 5 へ進まず、「うまくいかない時」の表で直します

---

## はじめに決めること

**自分は、この PC で Windows のコマンドを実行できるか** を確かめます。

| 状況 | 進め方 |
|---|---|
| 実行できる（Claude Code・Codex など、PowerShell や cmd を動かせる） | 1〜7 を自分で行う |
| 実行できない（チャットだけ、ファイルの読み書きだけ） | 1〜3 は利用者に操作を頼み、4 から自分で行う |

前提として要るもの（足りなければ利用者に伝えて止まる）:

- Windows 10 / 11
- Maya 2024〜2027 がインストール済みで、**一度は起動して終了してある**こと（プリファレンスが作られている）
- インターネット接続（初回だけ。uv と Python の部品を取得します）
- AI クライアントのどれか: Claude Desktop / Claude Code / Codex
- `uv` と Python は不要です（無ければ setup.bat が入れます）

---

## 1. リポジトリを取得する

置き場所の条件: **英数字だけのパス**、**OneDrive の同期対象の外**、**置いたあと動かさない**（動かしたら 2 をやり直す）。
推奨: `C:\Tools\PLsMayaMCP`

すでに利用者が置いてある場合は、その場所を使います。`setup.bat` と `install.py` があるフォルダが正しい場所です。ZIP を展開しただけだと `PLsMayaMCP-main` の中にもう 1 段フォルダがあることがあるので、確かめてください。

git を使える場合:

```powershell
git clone https://github.com/PointLights-AkiraShimazoe/PLsMayaMCP.git C:\Tools\PLsMayaMCP
```

リポジトリが非公開に戻っている時は、GitHub のサインインを求められます（利用者に行ってもらいます。アクセス権が無ければ取得できません）。
git が使えない、または GitHub にアクセスできない場合は、利用者にこう頼みます。

> GitHub の PLsMayaMCP のページで［Code］→［Download ZIP］を押し、ZIP を右クリック →［プロパティ］→［許可する］にチェックしてから展開して、`C:\Tools\PLsMayaMCP` という名前で置いてください。置けたら教えてください。

以降、置いた場所を `<REPO>` と書きます。

---

## 2. setup.bat を実行する

### コマンドを実行できる場合

```powershell
& "<REPO>\setup.bat" --no-restart
```

bash から呼ぶ時は `cmd.exe //c "<REPO>\\setup.bat" --no-restart`。

- 必ず何かオプションを付けて呼びます（オプションなしはダブルクリック用で、最後にキー入力を待ちます）
- `--no-restart` は、Claude Desktop を止めずに登録だけ行います。再起動は 3 で利用者に頼みます
- 利用者の了承がある時は `--yes` で再起動まで任せられます。このセットアップが Claude Desktop の中から実行されている場合は、自分を止めないよう自動で見送ります
- 先に何も変えずに状態だけ見たい時は `--check`

### コマンドを実行できない場合

利用者にこう伝えます。

> エクスプローラーで `<REPO>` を開き、`setup.bat` をダブルクリックしてください。
> 「Windows によって PC が保護されました」と出たら［詳細情報］→［実行］を押してください。
> 途中で「Claude Desktop を再起動しますか」と聞かれたら Enter を押してください（この画面は一度閉じて開き直されます。会話は残ります）。
> 黒い画面に「結果:」の行が出たら、この会話に戻って「終わった」と伝えてください。

### setup.bat がすること

何度実行しても同じ結果になります。書き換える前に控え（`.bak_日時`）を残します。

| 順 | 内容 | 書き込む場所 |
|---|---|---|
| 1 | `uv` が無ければ入れ、サーバの依存を解決する | `<REPO>\server\.venv` |
| 2 | Maya を探し、モジュール定義を書く | `ドキュメント\maya\modules\PLsMayaMCP.mod` |
| 3 | Claude Desktop に `plsmaya` を登録する | `claude_desktop_config.json`（既知の置き場所を全て確認） |
| 4 | Claude Code に登録する（`claude` コマンドがある時だけ） | ユーザー設定（`--scope user`） |
| 5 | Codex に登録する（`~/.codex` がある時だけ） | `~/.codex/config.toml` |
| 6 | 結果を残す | `<REPO>\setup_report.txt` |

---

## 3. AI クライアントを起動し直す

MCP サーバの一覧は、クライアントの起動時に読み込まれます。

- **Claude Desktop**: 完全に終了して起動し直す（ウィンドウを閉じるだけでは残ります。タスクトレイのアイコンからも終了）。setup.bat が再起動した場合は不要
- **Claude Code**: 新しいセッションを始めるか、`/mcp` で再接続する
- **Codex**: 起動し直す

自分が今動いているクライアントを再起動すると、この会話は一度途切れます。利用者に「再起動したら、この会話に戻って続きを頼んでください」と伝えてから頼みます。

---

## 4. レポートを確認する

`<REPO>\setup_report.txt` を開き、最後の `結果:` の行を見ます（コマンドを実行できる場合は、2 の直後に読んで構いません）。

- `結果: OK` → 5 へ
- `結果: OK（[!!] が n 件…）` → `[!!]` の行を読む。「Claude Desktop を…起動し直す」は 3 で対応済みなら問題ありません。Maya に関する `[!!]` は下の表を参照
- `結果: NG` → `[NG]` の行が原因。下の「うまくいかない時」で直してから 2 をやり直す

あわせて、今の会話のツール一覧に `maya_ping` などの plsmaya のツールが現れていることを確かめます（クライアントによって `mcp__plsmaya__maya_ping` のような前置きが付きます）。現れていなければ 3 ができていません。

---

## 5. 専用 Maya を起動する

確認用の Maya を自分で 1 つ起動します。**利用者が開いている Maya には触りません。**

1. `maya_launch(label="setup-check")` を呼ぶ。返ってきた `session` を控える
2. `maya_ping(session=<session>)` を 15 秒おきに呼び、`alive: true` になるまで待つ（Maya の起動に 1〜5 分かかります）

---

## 6. 往復テストを行う

1. `maya_info(session=<session>)` → Maya の版が返ること
2. `node_create(kind="cube", name="plsmcpCheck", session=<session>)` → `node` が返ること
3. `assert_checks(checks=[{"type":"exists","node":"plsmcpCheck"}], session=<session>)` → `all_passed: true`
4. `viewport_capture(session=<session>)` → 画像が返ること（利用者に見せてもよい）
5. `history_undo(session=<session>)` のあと、`assert_checks(checks=[{"type":"not_exists","node":"plsmcpCheck"}], session=<session>)` → `all_passed: true`
6. `maya_quit_dedicated(session=<session>, discard_unsaved=true)` で閉じる

ここまで通れば、インストールは完了です。

---

## 7. 利用者へ報告する

次の 4 点を短く伝えます。

- インストールが済んだこと、置き場所（`<REPO>`）、確認に使った Maya の版
- **任意コード実行が既定で有効** であること（下の「利用者に確認してから変えること」）
- 利用者が自分で開いた Maya を AI に操作させたい時の方法（[usage.md](usage.md) の「人が開いている Maya を使う」）
- レポートに残った `[!!]` があればその内容

---

## うまくいかない時

| 症状（レポートの行・画面） | 原因と直し方 |
|---|---|
| `[NG] uv が見つかりません` / setup.bat が `uv could not be installed` | ネットワークの制限で自動導入に失敗。https://docs.astral.sh/uv/getting-started/installation/ の手順で入れてから 2 をやり直す |
| `[NG] uv sync に失敗しました` | 上に出ている uv の出力が原因。多くはネットワーク（プロキシ）。つながる状態で 2 をやり直す |
| `[NG] mcp が 1.x ではありません` | `<REPO>\server` で `uv sync` をやり直す。`mcp` を 2.x に上げない（起動できなくなります） |
| `[NG] 設定を読めないので触りません` | その `claude_desktop_config.json` が壊れています。隣の `.bak_日時` から戻すか、利用者に中身を確かめてもらう。**自動では直しません** |
| `[!!] 置き場所に日本語などの非 ASCII 文字があります` | 英数字だけのフォルダへ移して 2 をやり直す |
| `[!!] Maya が見つかりません` | Maya が既定の場所（`C:\Program Files\Autodesk\Maya20xx`）にない。`setup.bat --maya-exe "<maya.exe のフルパス>"` |
| `[!!] Maya 20xx のプリファレンスがありません` | その版の Maya を一度起動して終了してもらう。別の版を使うなら、レポートに出ている `--maya-exe` の行を実行 |
| 3 のあともツールが現れない（Claude Desktop） | ①完全に終了できていない（タスクトレイ）。②読まれている設定ファイルが別の場所。Claude Desktop の［設定］→［開発者］→［設定を編集］で開くファイルのパスを確かめ、`setup.bat --desktop-config "<そのパス>"` |
| ツールはあるが `maya_launch` が失敗する | エラー文に原因が出ます。プリファレンスが無い／空きポートが無い（7891〜7899）／`maya.exe` が見つからない／指定した `version` が入っていない、のどれか。起動できる版の一覧も返ります |
| `maya_ping(session=…)` が 5 分待っても `alive: false` | Maya の画面にダイアログ（ライセンスのサインイン、プラグインの警告など）が出て止まっていないか、利用者に見てもらう。Maya のライセンスに問題がある版は、利用者がその版を一度手で起動してサインインする必要があります |
| `session` なしの `maya_ping` が `alive: false` | 正常です。利用者の Maya でリスナーが動いていないだけです |

---

## 利用者に確認してから変えること

既定のままで動きます。次の 3 つは利用者の判断なので、**聞かずに変えないでください**。

| 項目 | 既定 | 変える時 |
|---|---|---|
| 任意コード実行（`script_exec_python` など 3 ツール） | 有効 | 無効にする: `setup.bat --no-exec` |
| 利用者が開く Maya でのリスナー自動起動 | しない | する: `setup.bat --autostart`（`ドキュメント\maya\scripts\userSetup.py` に追記。全ての版の Maya に効きます） |
| ファイルの読み書きを許すフォルダ | 制限なし | 絞る: `setup.bat --allowed-roots "D:\work;E:\assets"` |

---

## やってはいけないこと

- `claude_desktop_config.json` を PowerShell の `ConvertFrom-Json` / `ConvertTo-Json` で編集しない（読めずに中身を空にした事故があります）。登録は setup.bat に任せる
- `mcp` パッケージを 2.x に上げない
- 利用者が開いている Maya を、許可なく `maya_claim` しない。`session` を付けずに変更系のツールを呼ばない
- `setup.bat` に日本語などの非 ASCII 文字を書き足さない（文字化けで動かなくなります）
