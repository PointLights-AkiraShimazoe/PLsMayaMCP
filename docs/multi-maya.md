# 専用 Maya と複数担当

[← ドキュメント一覧](README.md)

PLsMayaMCP のいちばんの特徴は、**AI ごとに専用の Maya を起動し、取り合いを使用権（lease）で防ぐ**ことです。人が使っている Maya とも、別の AI が使っている Maya とも作業が混ざりません。

![PLsMayaMCP のつながり](images/architecture.svg)

---

## 専用 Maya を起動する

```text
maya_launch(label="<作業名>", ttl_minutes=30, version=None, module_paths=None)
```

| 引数 | 内容 |
|---|---|
| `label` | 担当の名前。Maya の状態アイコンに出ます。会話やスレッドの名前を入れると、誰が使っているか分かります |
| `ttl_minutes` | 使用権の期限（分）。呼び出すたびに延長されます |
| `version` | Maya の版（`"2024"`、`"Maya2024"` も可）。省略時は `PLSMCP_MAYA_EXE`、それも無ければ入っている中で一番新しい版 |
| `module_paths` | 検証したい版の `.mod` があるフォルダ（複数可）。人の導入版より先に読まれ、信頼済みの場所になる（[検証したい版を先に読む](#検証したい版を先に読む)） |

戻り値の `session` を、**以降の全てのツールの `session` 引数に渡します**。Maya の起動には 1〜5 分かかるので、`maya_ping(session=…)` が `alive: true` を返すまで待ってから使います。

### 起動の中身

1. 7891〜7899 の空きポートを予約する（同時に起動しても同じポートを選ばない）
2. 利用者の `ドキュメント\maya\<版>\prefs` を、起動ごとの別フォルダへ写す（人の設定は書き換えない）
3. 利用者の modules・scripts・plug-ins の場所を引き継ぐ（シェルフやプラグインがそのまま使える）。モジュールは `module_paths` → 専用の導入先 → 利用者の導入版 の順に探す
4. 写しのプリファレンスで、Maya の安全確認を「確認」から「拒否」に変える（[安全確認で止まらない](#安全確認で止まらない)）
5. 利用者のビューポートが DirectX 11 なら、専用 Maya も DirectX 11 で開く。PC の GPU の専用メモリを測って Maya に渡す（[テクスチャが縮まない](#テクスチャが縮まない)）
6. 空のシーンで Maya を起動し、リスナーを立てる。使用権は起動時に渡すので、立ち上がった瞬間から `session` が有効

### 起動できない時

起動せずに、理由と起動できる版の一覧を返します。ポートの予約は残しません。

| 理由 | 返る文の例 |
|---|---|
| 指定した版が入っていない | `Maya 2021 はこの PC に入っていません。入っている版: 2024（起動できる）、2025（起動できる）、…` |
| その版のプリファレンスが無い | `Maya 2026 のプリファレンスが見つかりません（…）。…入っている版: 2024（起動できる）、2026（プリファレンス無し）、…` |
| 版の書き方が違う | `version は Maya の版を 4 桁で指定してください（例 "2024"）` |
| 空きポートが無い | `専用 Maya 用の空きポートがありません（7891〜7899。起動中の予約を含む）` |

プリファレンスが無い版を起動しないのは、プリファレンス移行の画面で Maya が止まり、AI から操作できなくなるのを避けるためです。その版の Maya を一度手で起動して終了すれば使えるようになります。

### 閉じる・手放す

| ツール | 動き |
|---|---|
| `maya_release(session)` | 使用権だけ手放す。Maya は開いたまま（他の担当が使える） |
| `maya_quit_dedicated(session, discard_unsaved=False)` | 専用 Maya を閉じる。未保存の変更がある時は `discard_unsaved=true` が要る。人の Maya は閉じられない |
| `maya_quit_dedicated(session, force=true)` | 応答しない専用 Maya をプロセスごと終了する（確認画面やメインスレッドの停止で、普通に閉じられない時）。未保存の変更は失われる |

`force=true` を使えるのは、その Maya の使用権の札を持っている担当だけです（使用権が空いている時は、その Maya を起動した担当）。他の担当の Maya・人の Maya は終了できません。

### プリファレンスの写しの片付け

起動ごとの写し（`_dedicated_maya_app\s-*`）は、MCP サーバが自動で消します。担当や人が消す必要はありません。

| いつ | 何を |
|---|---|
| `maya_quit_dedicated` で閉じた時 | その Maya の写し（Maya が終わるのを待ってから） |
| `maya_launch` のたび | 使っていた Maya が終わっている写し（Maya を手で閉じた時など）。印の無い古い写し（0.3.5 以前）は 2 日たったもの |

写しに入れた検証用の導入物も一緒に消えます。残したい物は写しの外に置いてください。

---

## テクスチャが縮まない

Maya のビューポートは、使ってよい GPU メモリ（`cmds.ogs(gpuMemoryTotal=True)`）に収まるように、テクスチャを縮めて読みます。Maya が GPU メモリを測れない環境では、この値が最低値の 512 MB になり、4K のテクスチャが何枚もあるシーンで「Viewport textures have been optimized to fit within available GPU ram」と出て、見た目が崩れます（開発元の RTX 5090 で確認。測った値は 64 MB 未満）。

そのため `maya_launch` は、Windows の DXGI で PC の GPU（専用メモリが一番大きいもの）の専用メモリを測り、起動の環境変数 `MAYA_OGS_GPU_MINIMUM_MEMORY` に渡します。

- Maya が正しく測れる環境では、測った値と同じなので何も変わらない
- 利用者や環境が `MAYA_OGS_GPU_MINIMUM_MEMORY` / `MAYA_OGS_GPU_MEMORY_LIMIT` を決めている時は触らない
- 値を決めたい時は `PLSMCP_GPU_MEMORY_MB`、渡したくない時は `PLSMCP_GPU_MEMORY_MB=0`
- `maya_launch` の戻り値の `gpu_memory_mb` に、渡した値が出る

起動後に `cmds.ogs(gpuMemoryTotal=...)` で変えても効きません（読み直すと元の値）。起動の環境変数でだけ効きます。

---

## 安全確認で止まらない

Maya の安全設定（Preferences → Security）が有効だと、信頼されていない場所のプラグインを読み込む時などに確認画面が出ます。専用 Maya では答える人がいないので、確認画面が出るとメインスレッドが止まり、外から閉じることもできなくなります。

そのため専用 Maya の写しでは、安全確認そのものは有効のまま、**「確認」を「拒否」に変えます**。止まらずにエラーで返ります。

| 設定（optionVar） | 人の Maya | 専用 Maya |
|---|---|---|
| `TrustCenterPathAction`（信頼されていない場所のプラグイン） | 人の設定のまま | 2（拒否） |
| `SafeModeDefaultCommandsAction` / `SafeModeDefaultBuiltinAction` / `SafeModeDefaultImportAction`（シーン内のスクリプト） | 人の設定のまま | 2（拒否） |
| `SafeModeUserSetupHashOption`（userSetup が変わった時の確認） | 人の設定のまま | 0（確認しない。userSetup は通常どおり実行） |
| `SafeModeAllowedlistPaths`（信頼済みの場所） | 人の設定のまま | 人の一覧 ＋ 専用の写しのフォルダ ＋ `module_paths` |

信頼済みの場所は、その下の階層も含みます。専用の導入先（`maya_launch` が返す `modules`）に入れたプラグインは、そのまま読み込めます。それ以外の場所のプラグインを読みたい時は、専用 Maya の中で信頼済みに足します。

```python
from plsmcp_maya import dedicated
dedicated.trust_path(r"D:\work\myTool\plug-ins")   # この Maya の間だけ有効
```

プラグインの読み込みが拒否されると、`cmds.loadPlugin` は何も読み込まずに戻り、Script Editor にエラーが出ます（`maya_recent_output` で読めます）。

---

## 検証したい版を先に読む

専用 Maya は利用者の modules も読むので、同じツールが利用者の Maya に入っていると、そちらが使われることがあります。原因は 2 つあります。

- モジュールの探す順: 利用者の modules が先に並んでいた（0.3.6 で、検証版 → 専用の導入先 → 利用者の導入版 の順に変更）
- パネルの復元: 利用者のワークスペースに保存されたパネルの復元スクリプトが、利用者の導入版の場所を `sys.path` の先頭に入れてから `import` する。専用 Maya は利用者のワークスペースを写すので、起動の途中で利用者の導入版が読み込まれる（plsVoice2Key・plsConnScope などで実機確認）

検証したい版を確実に読ませる方法は 2 つです。どちらも、指定したパッケージを「`sys.path` の順に関係なく検証版から読む」ように固定します（`sys.meta_path` に読み込み先を登録）。後からパネルの復元が人の導入版の場所を先頭に入れても、検証版が読まれます。

**起動前に分かっている時（確実）**: `.mod` のあるフォルダを `module_paths` に渡します。そのモジュールの `scripts` にあるパッケージが、起動時に自動で固定されます。

```text
maya_launch(label="<作業名>", module_paths=["D:/work/myTool/module"])
```

**起動後に専用の導入先へ入れた時**: Python の読み込み先を差し替えます。

```python
from plsmcp_maya import dedicated
dedicated.prefer_dev(r"<modules>\myTool\scripts", packages=["myTool"], plugin_dirs=[r"<modules>\myTool\plug-ins"])
```

`prefer_dev` は、検証したい版の `scripts` を `sys.path` の先頭に置き、`packages` を検証版に固定し、別の場所から読み込み済みのものを外します。既に開いているパネルは古いコードのままなので、閉じて開き直してください。

ツール側でできること: パネルの復元スクリプト（`workspaceControl` の `uiScript`）に導入先の絶対パスを書かず、`import myTool` だけにする（場所は Maya のモジュールに任せる）。そうすれば人の Maya でも専用 Maya でも、正しい版が読まれます。

---

## 使用権（lease）の決まり

| 状況 | 結果 |
|---|---|
| 使用権がある Maya へ、同じ札で呼ぶ | 実行される。期限が延びる |
| 使用権がある Maya へ、札なし・違う札で呼ぶ | `SessionBusy` で断られる |
| 自分の札が期限切れ・解放済み・他の札に替わっている | `LeaseLost` で断られる（気づかず他人の Maya を触らない） |
| 使用権が無い Maya | 札なしでも呼べる |

- `maya_ping` と使用権の操作は、使用権に関係なく呼べます
- 使用権はリスナー経由の呼び出しだけの約束です。人が Maya を手で操作するのは妨げません
- 使用中の Maya を `maya_claim(force=true)` で奪えますが、人に確認せずに使わない約束です

### 人の Maya を使う

人が開いている Maya でリスナーを起動してもらってから（[usage.md](usage.md#人が開いている-maya-を使う)）、使用権を取ります。

```text
maya_sessions()                                  → 起動中の Maya を一覧（担当名・空き状況）
maya_claim(label="<作業名>", port=7890)          → session を受け取る
```

`session` を渡さない呼び出しは、`PLSMCP_PORT`（既定 7890）の Maya へ届きます。複数の AI が同時に使う環境では、必ず `session` を渡してください。`maya_use_session` は旧方式で、サーバ全体の既定の接続先を変えてしまうため、複数担当では使いません。

---

## 状態アイコン

Maya のステータスラインにある「PLs」プラグをクリックすると、リスナーの開始・停止を切り替えられます。

| アイコン | 状態 | クリック |
|---|---|---|
| 無彩色・抜けたプラグ | 停止 | 起動 |
| 緑・接続したプラグ | 待受中・空き | 停止 |
| オレンジ・接続したプラグ | 処理中、または担当が使用権を保持中 | 確認して停止（既定は取消） |

マウスを載せると、ポート・担当名・残り時間・最後の操作が分かります。右クリックからも開始・停止と使用権の解放ができます。

---

## 公式の Maya MCP Server と一緒に使う

Maya 2027.3 から、Autodesk の公式の Maya MCP Server（テックプレビュー。［設定］の［MCP］で入れる）が使えます。PLsMayaMCP と同じ PC・同じ Maya で一緒に使えます。

| 項目 | PLsMayaMCP | 公式の Maya MCP Server |
|---|---|---|
| Maya 側の待ち受け | 127.0.0.1 の 7890〜7899 | 既定で 27210〜27219（［設定］の［MCP］で変えられる） |
| AI のクライアントへの登録名 | `plsmaya` | 公式の手順で登録した名前 |

- **待ち受けのポートは重ねない**: 公式の側の範囲を 7890〜7899 に重ねると、`maya_sessions` の走査が公式の側にもつながりに行きます。既定のままなら重なりません。
- **人の Maya**: 両方が同じ Maya を操作できます。どちらもメインスレッドで動くので、公式の側のスクリプトの承認の画面が出ている間は、PLsMayaMCP の呼び出しが待たされることがあります（その時 `maya_ping` は `busy` を返します）。承認の画面に答えると続きます。
- **専用 Maya**: 公式の Maya MCP Server は**開きません**（0.3.9）。人のプリファレンスで入れていても、写しの方で切ります。開いたままだと、公式の側のクライアントが使用権を通らずに専用 Maya を操作でき、承認の画面（答える人がいない）で止まるためです。人のプリファレンスは変えません。専用 Maya でも開きたい時は `PLSMCP_DEDICATED_OFFICIAL_MCP=keep` にします（その時は、公式の側から専用 Maya を操作しないように運用してください）。
- **AI のクライアントの設定**: `setup.bat` は `plsmaya` の項目だけを書き換え、公式の側など、ほかのサーバの項目は残します。
- その Maya で公式の側が開いているかは、`maya_info` の `official_mcp`（`open`）で分かります。

## 版ごとの確認状況（開発元の PC）

| 版 | 専用 Maya の起動 | 備考 |
|---|---|---|
| 2027 | 確認済み | Python 3.13 / PySide6 |
| 2026 | 確認済み | Python 3.11 / PySide6 |
| 2025 | 確認済み | Python 3.11 / PySide6 |
| 2024 | 確認済み | Python 3.10 / PySide2 |
| 2023 | 未確認 | 開発元の PC では Autodesk のライセンス認証で止まったため。PLsMayaMCP 側のコードは Python 3.9 の構文で問題が無いことを確かめています |

確認した内容: 起動、リスナーとプラグインの読み込み、`maya_ping` が `alive`、DirectX 11 で開くこと。
