# インストール

[← ドキュメント一覧](README.md)

PLsMayaMCP を入れる方法は 2 つあります。

| 方法 | 向いている人 | 人がすること |
|---|---|---|
| A. 自分でインストール | 誰でも | ZIP の取得・展開、`setup.bat` のダブルクリック |
| B. 自分の AI に任せる | Claude Code・Codex など、PC を操作できる AI を使っている人 | AI に頼まれた操作だけ |

どちらも入る中身は同じです。

---

## 必要なもの

| 項目 | 条件 |
|---|---|
| OS | Windows 10 / 11 |
| Maya | 2024・2025・2026・2027（2023 は未確認）。**一度起動して終了してあること** |
| AI クライアント | Claude Desktop / Claude Code / Codex のどれか（MCP に対応した他のクライアントも、手動登録で使えます） |
| ネットワーク | 初回だけ必要（uv と Python の部品を取得します） |
| Python・uv | 不要（`setup.bat` が用意します） |

Maya を一度起動して終了しておく理由: AI 用の Maya は、利用者のプリファレンスの写しで起動します。プリファレンスがまだ無い版は、移行画面で止まらないよう起動しない作りにしています。

---

## 方法 A：自分でインストールする

![かんたんインストール](images/install-easy.svg)

### 1. ZIP を取得する

GitHub の PLsMayaMCP のページで［Code］→［Download ZIP］を押します。

### 2. 展開して置く

1. ダウンロードした ZIP を右クリック →［プロパティ］
2. 下の方の［セキュリティ: 許可する］にチェックを入れて［OK］
   （これをしないと、展開したファイルを開くたびに警告が出ます）
3. 右クリック →［すべて展開］
4. できたフォルダの名前を `PLsMayaMCP` にして、`C:\Tools\` の中へ移します。
   `C:\Tools\PLsMayaMCP\setup.bat` があれば正しい位置です

置き場所の注意:

- 日本語やスペースの入らないフォルダにしてください
- OneDrive の中は避けてください（同期で部品が壊れることがあります）
- 置いたあとにフォルダを動かしたら、もう一度 3 を行ってください

### 3. setup.bat をダブルクリックする

黒い画面が開き、次のことを自動で行います（初回は数分）。

1. 必要な部品（uv と Python の部品）を取得する
2. Maya を探して、Maya に PLsMayaMCP を登録する
3. Claude Desktop・Claude Code・Codex のうち、入っているものに登録する
4. 結果を `setup_report.txt` に残す

途中で出るもの:

- 「Windows によって PC が保護されました」→［詳細情報］→［実行］
- 「Claude Desktop を再起動しますか [Y/n]」→ Enter（会話は消えません）

最後に `結果: OK` と出れば成功です。何かキーを押すと画面が閉じます。

### 4. Claude を起動し直す

3 で再起動した場合は不要です。

- **Claude Desktop**: 画面を閉じるだけでは裏で動き続けます。タスクトレイ（画面右下）の Claude のアイコンを右クリックして終了してから、もう一度起動します
- **Claude Code**: 新しいセッションを始めます
- **Codex**: 起動し直します

### 5. 動作を確かめる

新しい会話で、AI にこう頼みます。

> Maya を自分用に起動して、キューブを 1 つ作って、画像で見せてください。

AI が Maya を起動し（1〜5 分かかります）、キューブの画像を返せば完了です。

---

## 方法 B：自分の AI に任せる

AI が [install-for-ai.md](install-for-ai.md) を読み、インストールと動作確認を進めます。

AI が GitHub にアクセスできない時は、方法 A の 1〜2 を先に行ってから、次の文を AI に送ります。

```text
C:\Tools\PLsMayaMCP に PLsMayaMCP を置きました。
このフォルダの docs/install-for-ai.md を読んで、書いてある手順どおりに
インストールと動作確認まで進めてください。
私の操作が必要な時は、何をすればよいかを具体的に教えてください。
```

AI が git と GitHub を使える時は、取得から任せられます。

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

AI によっては、途中で次のことを頼まれます。

| 頼まれること | 理由 |
|---|---|
| GitHub へのサインイン | リポジトリが非公開に戻っている時だけ |
| `setup.bat` のダブルクリック | AI がコマンドを実行できない場合 |
| Claude Desktop などの再起動 | 新しく登録したツールは、起動し直すまで AI に見えないため |
| Maya の画面の確認 | ライセンスのサインイン画面などで Maya が止まっている時 |

---

## 更新する

git で取得した場合:

```powershell
cd C:\Tools\PLsMayaMCP
git pull
.\setup.bat
```

ZIP で取得した場合: 新しい ZIP を同じ場所へ上書きで展開してから、`setup.bat` をダブルクリックします。

AI に頼む場合は「PLsMayaMCP を更新して」と送れば、AI が同じ手順で進めます。

MCP サーバは次に AI クライアントを起動した時、Maya 側は次に Maya を起動した時から新しいものになります。

---

## 取り消す（アンインストール）

```powershell
C:\Tools\PLsMayaMCP\setup.bat --uninstall
```

Claude Desktop・Claude Code・Codex への登録、Maya のモジュール定義、自動起動の追記を取り除きます（書き換える前に控えを残します）。そのあと `C:\Tools\PLsMayaMCP` フォルダを削除すれば完全に消えます。

---

## うまくいかない時

まず `C:\Tools\PLsMayaMCP\setup_report.txt` を開き、`[NG]` と `[!!]` の行を見ます。AI にこのファイルを見せて「直して」と頼むのが早道です。

| 症状 | 直し方 |
|---|---|
| `setup.bat` の画面がすぐ閉じる | `setup.bat` を、エクスプローラーのアドレス欄に `cmd` と入れて開いた画面から実行すると、メッセージが読めます |
| `uv could not be installed` | 会社のネットワーク制限などで部品を取得できていません。つながる環境で再実行するか、https://docs.astral.sh/uv/getting-started/installation/ の手順で uv を入れてから再実行 |
| `[!!] Maya が見つかりません` | Maya を標準以外の場所に入れている。`setup.bat --maya-exe "D:\Autodesk\Maya2026\bin\maya.exe"` のように場所を指定 |
| `[!!] Maya 20xx のプリファレンスがありません` | その版の Maya を一度起動して、終了してから再実行 |
| `[NG] 設定を読めないので触りません` | Claude Desktop の設定ファイルが壊れています。隣にある `.bak_日時` のファイルで戻すか、AI に見せて相談してください |
| AI に Maya のツールが出てこない | AI クライアントを完全に終了して起動し直す（Claude Desktop はタスクトレイからも終了） |
| AI が Maya を起動したまま応答しない | Maya の画面に、ライセンスのサインインやプラグインの警告が出て止まっていないか確かめる |

さらに詳しい表は [install-for-ai.md の「うまくいかない時」](install-for-ai.md#うまくいかない時) と [troubleshooting.md](troubleshooting.md) にあります。

---

## setup.bat のオプション

| オプション | 内容 |
|---|---|
| （なし） | 通常のセットアップ。終わると画面が開いたままになる（ダブルクリック用） |
| `--check` | 何も書き換えずに診断だけ行う |
| `--yes` | 確認を出さずに進め、Claude Desktop の再起動まで行う |
| `--no-restart` | Claude Desktop を再起動しない |
| `--autostart` | 利用者が開く Maya でリスナーを自動起動する（`ドキュメント\maya\scripts\userSetup.py` に追記） |
| `--uninstall` | 登録・モジュール定義・自動起動の追記を取り除く |
| `--profile core\|standard\|full` | 公開するツールの範囲（既定 standard。[tools.md](tools.md)） |
| `--no-exec` | 任意コード実行のツールを公開しない |
| `--allowed-roots "<a>;<b>"` | ファイルの読み書きを許すフォルダ |
| `--reset-env` | 登録済みの環境変数を引き継がず、既定値（と今回のオプション）で書き直す |
| `--maya-exe "<path>"` | 専用 Maya に使う `maya.exe`（既定は一番新しい Maya） |
| `--maya-app-dir "<path>"` | Maya のユーザーフォルダ（既定は `ドキュメント\maya`） |
| `--desktop-config "<path>"` | Claude Desktop の設定ファイルを直接指定 |
| `--no-desktop` / `--no-claude-code` / `--no-codex` / `--no-maya-module` | その項目を行わない |

既に登録がある時にやり直すと、利用者が変えた環境変数はそのまま残し、置き場所に関わる値と今回指定したオプションだけを更新します（Claude Desktop の場合。Claude Code と Codex は毎回書き直します）。

---

## 手動で登録する場合

`setup.bat` を使えない時、または他の MCP クライアントで使う時だけ。先に `C:\Tools\PLsMayaMCP\server` で `uv sync` を実行して `.venv` を作っておきます。`<REPO>` は実際のパスに置き換え、JSON ではバックスラッシュを 2 つ重ねます。

**Claude Desktop**（`claude_desktop_config.json` の `mcpServers` の中に 1 つ足す）:

```json
"plsmaya": {
  "command": "<REPO>\\server\\.venv\\Scripts\\plsmaya-mcp.exe",
  "args": [],
  "env": {
    "PLSMCP_PORT": "7890",
    "PLSMCP_PROFILE": "standard",
    "PLSMCP_SCRIPT_DIRS": "<REPO>\\approved_scripts"
  }
}
```

`command` は `.venv` の実行ファイルをフルパスで指定します（`uv` 経由だと、PATH が引き継がれず起動に失敗することがあります）。

**Claude Code**:

```powershell
claude mcp add --scope user --transport stdio plsmaya -- "<REPO>\server\.venv\Scripts\plsmaya-mcp.exe"
```

**Codex**（`~/.codex/config.toml`）:

```toml
[mcp_servers.plsmaya]
command = "<REPO>\\server\\.venv\\Scripts\\plsmaya-mcp.exe"
args = []
startup_timeout_sec = 60
tool_timeout_sec = 300
```

**その他の MCP クライアント**: stdio 方式で `<REPO>\server\.venv\Scripts\plsmaya-mcp.exe` を起動するよう登録します。

**Maya**（`ドキュメント\maya\modules\PLsMayaMCP.mod` を作る。区切りは `/`）:

```
+ PLsMayaMCP 0.3.10 <REPO>/maya
```
