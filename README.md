# PLsMayaMCP

**AI に「自分専用の Maya」を渡す MCP サーバ。** Claude・Codex などの AI クライアントから Autodesk Maya を操作できます。人が使っている Maya とは別に、AI 用の Maya を何台でも起動でき、作業は 1 回ずつ Undo で戻せます。

- 対象: Windows 10 / 11、Maya 2024〜2027（2023 は未確認）
- 版: 0.3.11
- ドキュメント一式: [docs/](docs/README.md)

> **公開について**: このリポジトリは作者の制作環境のために作っているツールを、そのまま公開しているものです。公開を続けることが作者の制作の妨げになると判断した場合は、**予告なく非公開に戻すことがあります**。使い続けたい方は、ライセンス（MIT）の範囲で手元に写しを取っておいてください。サポートや今後の更新の約束はありません。

![PLsMayaMCP のつながり](docs/images/architecture.svg)

---

## 特徴

### 1. AI 専用の Maya を、担当ごとに起動できる

`maya_launch(label="作業名")` で、空のシーンの Maya をもう 1 台起動します。人が開いている Maya には触りません。

- **使用権（lease）で取り合いを防ぐ**: 起動した Maya には「札（session）」が付きます。違う札の呼び出しは `SessionBusy` で止まるので、複数の AI が同じ Maya を同時に触る事故が起きません
- **人のプリファレンスの写しで起動**: シェルフ・ホットキー・プラグインの設定はそのまま使えて、人の設定ファイルは書き換えません。移行画面も出ません
- **版を選べる**: `version="2024"` のように指定すれば、入っている版の中から起動します
- **確認画面で止まらない**: 専用 Maya では Maya の安全確認を「拒否」にするので、答える人のいない確認画面で止まりません。止まった時も `maya_quit_dedicated(force=true)` で外から終了できます
- **検証したい版を先に読む**: `module_paths` に開発中の `.mod` の場所を渡すと、人の導入版より先に読み込みます
- **状態が見える**: Maya のステータスラインの PLs プラグで、停止・空き・使用中を区別できます。クリックで開始・停止し、使用中の停止は確認します

### 2. 失敗しても戻せる、壊さない

- **1 回の呼び出し = 1 回の Undo**。途中で失敗したら、その呼び出しで変えた分だけ自動で巻き戻します
- **未保存のシーンは捨てない**: `scene_new` / `scene_open` は、未保存の変更があれば AI クライアント上で確認を出し、確認できないクライアントでは止まります
- **時間切れの依頼は実行しない**: 時間切れになった依頼を Maya 側で破棄するので、あとから遅れて実行されることがありません
- **重い処理中でも状態が分かる**: `maya_ping` はメインスレッドを通らずに即答し、Maya が何の処理で止まっているかを返します

### 3. AI が「見て・測って・確かめる」道具がそろっている

- `viewport_capture` でビューポートを画像として AI に渡す
- `scene_snapshot` → `scene_compare_snapshot` で、意図しない変更が無いかを差分で確認
- `assert_checks` / `measure_bbox` / `measure_distance` で、結果を数値で判定
- `maya_recent_output` でスクリプトエディタの出力（人の手作業のエラーも）を読める

### 4. コード実行は 3 段階

| 段階 | ツール | 使う場面 |
|---|---|---|
| 1 | `script_run_approved` | スタジオが用意した `.py` を呼ぶ。いちばん安全 |
| 2 | `script_write_module` → `script_run_approved` | AI が書いたコードをファイルに残してから実行。人が後から読める |
| 3 | `script_exec_python` / `script_exec_mel` | その場限りのコード（最終手段） |

任意コードは、Maya 固有の危険な書き方（対象を絞らない削除、Undo の無効化、シーンを壊すファイル操作など）を実行前に検出して止めます。

### 5. サーバを触らずにコマンドを増やせる

`maya/scripts/plsmcp_maya/plugins/` に `@command` を付けた `.py` を置くだけで、新しいコマンドが増えます。Maya を再起動せずに `maya_reload_plugins` で読み込めます。

### 6. ダブルクリックで入る。AI に任せても入る

`setup.bat` がパスを自動で調べ、Maya と AI クライアント（Claude Desktop / Claude Code / Codex）への登録まで済ませます。設定ファイルを手で書き換える手順はありません。

### 7. Voice2Key の登録を AI に任せられる

音声から口・感情・瞬きのキーを作る **PLs Voice2Key** を、AI から操作できます（`plugins/voice2key.py`）。

紹介動画: [日本語](https://youtu.be/OAKq6F4K1c0) ／ [English](https://youtu.be/CJkOiPvzfeo)

- **人物登録**: 人物の作成、リグの namespace との結び付け、口・感情・瞬きのコントローラーの登録
- **ポーズ登録**: AI がリグを動かして、あいうえお・子音・喜怒哀楽・瞬きのポーズを 1 つずつ登録する。値を直接渡すこともできる
- **解析とキー**: 音源の解析、吹き出しの確認と修正、瞬きの生成、キー打ち、BaseAnimation への統合

登録の変更はパネルでの操作と同じく Undo で戻せます。詳しくは [docs/voice2key.md](docs/voice2key.md)。

ほかの Maya 用 MCP との違いは [docs/comparison.md](docs/comparison.md) にまとめています。

---

## インストール

方法は 2 つあります。**どちらも Windows で、Maya を一度起動して終了してある**ことが前提です（Maya のプリファレンスが作られている必要があるため）。

### 方法 A：自分でインストールする（ダブルクリック）

![かんたんインストール](docs/images/install-easy.svg)

1. **ZIP を取得する**
   このページ上部の［Code］→［Download ZIP］を押します。
2. **展開する**
   ZIP を右クリック →［プロパティ］→ 下の方の［許可する］にチェック →［OK］。そのあと［すべて展開］で展開し、できたフォルダを `C:\Tools\PLsMayaMCP` という名前で置きます。
   - 日本語の入ったフォルダや、OneDrive の中は避けてください
   - 置いた後にフォルダを動かした時は、もう一度 3 を行います
3. **`setup.bat` をダブルクリックする**
   黒い画面が開き、必要な部品の取得と登録を自動で行います（初回は数分）。
   - 「Windows によって PC が保護されました」と出たら［詳細情報］→［実行］
   - 途中で「Claude Desktop を再起動しますか」と聞かれたら Enter を押します
4. **Claude を起動し直す**
   3 で再起動した場合は不要です。Claude Desktop は、タスクトレイのアイコンからも終了してから起動します。
5. **AI に話しかけて確かめる**
   新しい会話で、こう送ります。

   > Maya を自分用に起動して、キューブを 1 つ作って、画像で見せてください。

   AI が Maya を起動し（1〜5 分）、キューブの画像を返せば完了です。

うまくいかない時は、`C:\Tools\PLsMayaMCP\setup_report.txt` を AI に見せるか、[docs/install.md](docs/install.md) の「うまくいかない時」を見てください。

### 方法 B：自分の AI に任せる

Claude Code・Claude Desktop・Codex など、PC のファイルを扱える AI に頼む方法です。AI が手順書 [docs/install-for-ai.md](docs/install-for-ai.md) を読み、インストールから動作確認までを進めます。人がするのは、AI に頼まれた時の操作（ダブルクリックや再起動）だけです。

AI が GitHub に直接アクセスできない場合は、先に方法 A の 1〜2（ZIP の取得と展開）だけ行ってから、次の文を AI に送ってください。

```text
C:\Tools\PLsMayaMCP に PLsMayaMCP を置きました。
このフォルダの docs/install-for-ai.md を読んで、書いてある手順どおりに
インストールと動作確認まで進めてください。
私の操作が必要な時は、何をすればよいかを具体的に教えてください。
```

AI が git と GitHub を使える場合は、取得から任せられます。

```text
https://github.com/PointLights-AkiraShimazoe/PLsMayaMCP を C:\Tools\PLsMayaMCP に取得し、
docs/install-for-ai.md を読んで、書いてある手順どおりに
インストールと動作確認まで進めてください。
私の操作が必要な時は、何をすればよいかを具体的に教えてください。
```

### 自分の Maya を AI に操作させる（リスナーを開く）

AI 用の専用 Maya は AI が自分で起動するので、この手順は要りません。**人が開いている Maya を AI に触らせたい時だけ**行います。方法 A・B のどちらで入れた場合も同じです。

**その場で開く**（その Maya を閉じるまで有効）

Maya の［ウィンドウ］→［一般エディタ］→［スクリプト エディタ］（英語版は Windows > General Editors > Script Editor）を開き、［Python］のタブで次を実行します。

```python
import plsmcp_maya
plsmcp_maya.start()          # リスナーを開く（空いているポート 7890〜7899）
plsmcp_maya.install_menu()   # メニューバーに［PLs MCP］を出す（任意）
```

スクリプトエディタに `[PLsMayaMCP] listening on 127.0.0.1:7890 ...` と出れば開いています。AI からは `session` を付けない呼び出しで、この Maya に届きます（7890 以外のポートで開いた時は `maya_sessions` で見つけられます）。

- 閉じる: `plsmcp_maya.stop()`、またはメニュー［PLs MCP］→［Stop Listener］
- `start()` は、AI の作業中にファイルが書き換わらないよう、開いている間は自動保存を止めます（閉じると元に戻ります）
- `import plsmcp_maya` で `ModuleNotFoundError` が出る時は、`setup.bat` を実行してから Maya を起動し直してください

**Maya を開くたびに自動で開く**

コマンドプロンプトで次を実行します（フォルダは置いた場所に合わせます）。以後、Maya を開くとリスナーとメニュー［PLs MCP］が自動で用意されます。

```bat
C:\Tools\PLsMayaMCP\setup.bat --autostart
```

`ドキュメント\maya\scripts\userSetup.py` に数行を追記します（元のファイルは控えを残します）。やめる時は `setup.bat --uninstall` で、登録と一緒に追記も取り除かれます。

---

## 使い方（最小）

AI には普通の言葉で頼めば十分です。AI 側は次の流れで動きます。

```text
maya_launch(label="作業名")          → session を受け取る（Maya の起動に数分）
maya_ping(session=…)                 → alive になるまで待つ
scene_info / node_create / …(session=…)  ← 以降は全てに session を渡す
maya_quit_dedicated(session=…)       → 終わったら閉じる
```

人が開いている Maya を AI に操作させたい時は、その Maya のスクリプトエディタ（Python）で次を実行します。

```python
import plsmcp_maya
plsmcp_maya.start()
```

詳しくは [docs/usage.md](docs/usage.md)。

---

## ドキュメント

| ページ | 内容 |
|---|---|
| [docs/install.md](docs/install.md) | インストールの詳細・更新・削除・うまくいかない時 |
| [docs/install-for-ai.md](docs/install-for-ai.md) | AI に読ませるインストール手順書 |
| [docs/usage.md](docs/usage.md) | 使い方・頼み方の例・作業の約束 |
| [docs/multi-maya.md](docs/multi-maya.md) | 専用 Maya・使用権・複数担当・版の選択 |
| [docs/tools.md](docs/tools.md) | ツール一覧（108 個） |
| [docs/safety.md](docs/safety.md) | 安全設計とコード実行の扱い |
| [docs/extending.md](docs/extending.md) | コマンドの追加・承認済みスクリプト |
| [docs/configuration.md](docs/configuration.md) | 環境変数・setup.bat のオプション |
| [docs/architecture.md](docs/architecture.md) | 構成と設計判断 |
| [docs/comparison.md](docs/comparison.md) | ほかの Maya 用 MCP との比較 |
| [docs/changelog.md](docs/changelog.md) | 変更履歴 |

---

## 謝辞

設計にあたり、次のプロジェクトを参考にしています。

- [GimbalGoats/GG_MayaMCP](https://github.com/GimbalGoats/GG_MayaMCP)
- [chadrik/maya-mcp-server](https://pypi.org/project/maya-mcp-server/)
- [PatrickPalmer/MayaMCP](https://github.com/PatrickPalmer/MayaMCP)
- [loonghao/dcc-mcp-maya](https://pypi.org/project/dcc-mcp-maya/)
- [abrahamADSK/maya-mcp](https://glama.ai/mcp/servers/abrahamADSK/maya-mcp)
- [ahujasid/blender-mcp](https://github.com/ahujasid/blender-mcp)

本プロジェクトは Autodesk 社の公式製品ではありません。Autodesk Maya は Autodesk, Inc. の商標です。

---

## ライセンス

[MIT License](LICENSE) — Copyright (c) 2026 Akira Shimazoe

図（`docs/diagrams/*.html`）に埋め込んだ Archify のランタイムと JetBrains Mono フォントは、それぞれのライセンスに従います。詳細は [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) と [licenses/](licenses/) を参照してください。Maya 本体は含みません。
