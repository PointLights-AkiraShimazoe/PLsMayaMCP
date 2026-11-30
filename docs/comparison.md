# ほかの Maya 用 MCP との比較

[← ドキュメント一覧](README.md)

2026 年 11 月時点で公開されている情報をもとにまとめました。各プロジェクトは更新が早いので、使う前にそれぞれの最新の README を確かめてください。

---

## 一覧

| 項目 | PLsMayaMCP | GG_MayaMCP | chadrik / maya-mcp-server | PatrickPalmer / MayaMCP | dcc-mcp-maya | abrahamADSK / maya-mcp |
|---|---|---|---|---|---|---|
| Maya との接続 | Maya 内の専用リスナー（TCP・長さ付き JSON） | commandPort | commandPort（Python） | commandPort（MEL） | Maya 内に HTTP の MCP サーバを埋め込む | commandPort |
| ツール数 | 108（既定の公開は 92） | 71 | 4 | 少数（初期段階） | 73 以上（既定は 8 だけ有効） | 17（複数の操作をまとめたものあり） |
| 複数の Maya | 使用権つき。専用 Maya を起動・版の選択 | 記載なし | セッションの自動検出・切り替え | 記載なし | ゲートウェイ方式 | 記載なし |
| 任意コード実行 | 既定で有効。静的検査あり。無効化可 | 既定で無効（環境変数で有効化） | 中心機能 | 記載なし | 既定で有効（`execute_python` / `execute_mel`） | 記載なし |
| 未保存シーンの保護 | あり（MCP elicitation に対応） | あり（MCP elicitation に対応） | 記載なし | 記載なし | 記載なし | あり（`confirm` が必要） |
| 失敗時の巻き戻し | あり（1 呼び出し = 1 Undo） | 記載なし | 記載なし | 記載なし | 記載なし | 記載なし |
| 拡張 | plugins に置くだけ（再起動不要） | 記載なし | `write_module` | `mayatools/thirdparty` に置くだけ | Skill（`tools.yaml`） | 記載なし |
| インストール | `setup.bat`（ダブルクリック）、AI 向け手順書 | pip、Claude Desktop 用 MCPB | uvx / pip | 手動で設定 JSON を編集 | mayapy で pip、または Maya プラグイン | 記載なし |
| 対応 Maya | 2024〜2027 | 2024 以降 | 記載なし | 2023・2025 で確認 | 2020 以降 | 記載なし |

「記載なし」は、調べた公開情報に書かれていなかったという意味で、機能が無いとは限りません。

---

## 各プロジェクトの特徴

### GimbalGoats / GG_MayaMCP

Maya の外で動く MCP サーバから、commandPort 経由で Maya を操作します。ツールは 15 グループ・71 個の型付きで、任意コード実行は環境変数で明示した時だけ有効です。未保存のシーンは、MCP の確認画面に対応したクライアントならそこで確認します。エラーからは秘密情報と生のトレースバックを省きます。Claude Desktop 用の MCPB パッケージを配布しています。

PLsMayaMCP は、承認済みスクリプトと、生のトレースバックを返さない方針を、このプロジェクトを参考に取り入れています。

### chadrik / maya-mcp-server

commandPort を開いた Maya を自動で見つけ、複数のセッションを扱えます。ツールは `list_sessions`・`add_session`・`write_module`・`execute_code` の 4 つで、任意コードの実行を中心にした設計です。

PLsMayaMCP の `maya_sessions`（ポート走査）と `script_write_module` は、この考え方を取り入れています。

### PatrickPalmer / MayaMCP

既定の MEL commandPort を使うので、Maya 側に何も入れずに使えます。`mayatools/thirdparty` に Python ファイルを 1 つ置くとツールが増える作りです。作者自身が、機能は最小限の初期段階だと書いています。

PLsMayaMCP の `maya_bootstrap`（commandPort からリスナーを入れる）と plugins の仕組みは、この考え方を取り入れています。

### loonghao / dcc-mcp-maya

Maya の中に Streamable HTTP の MCP サーバを埋め込み、外部のプロセスなしでクライアントからつなぎます。既定は 8 ツールだけを有効にする最小構成で、Maya 以外の DCC（Blender・Houdini など）にも同じ基盤を広げる DCC-MCP の一部です。

PLsMayaMCP の、ビジー時の即答や作業中に自動保存を止める仕組みは、このプロジェクトを参考にしています。

### abrahamADSK / maya-mcp

シーン・マテリアル・アニメ・リファレンス・Arnold レンダリングなどのツールに加えて、画像やテキストからの 3D 生成、BVH モーションキャプチャの読み込み、Gaussian Splat 環境の生成といった独自機能があります。シーンの破棄やクレジットを使う操作には `confirm` が必要で、監査ログも残せます。

PLsMayaMCP の、Maya 固有の危険な書き方を任意コードから検出する仕組みは、このプロジェクトを参考にしています。

### Autodesk の取り組み

Maya 2027 には、Autodesk Assistant の技術プレビューが入っています。製品の中で機能や手順の情報を探すための AI です。Autodesk は製品ヘルプを読める Product Help MCP Server も公開していますが、外部の AI から Maya を操作する公式の MCP サーバは、調べた範囲では公開されていません。

---

## PLsMayaMCP を選ぶ理由

| 場面 | PLsMayaMCP でできること |
|---|---|
| 人が Maya で作業しながら、AI にも別の作業をさせたい | AI は専用 Maya で作業し、人の Maya に触らない |
| 複数の AI（複数の会話・エージェント）を同時に動かしたい | 担当ごとに専用 Maya を起動し、使用権で取り合いを防ぐ |
| 複数の Maya の版でツールを確かめたい | `maya_launch(version="2024")` で版を選んで起動できる |
| AI の作業を確実に戻したい | 1 呼び出し = 1 Undo、失敗時は自動で巻き戻し |
| AI の作業結果を確かめたい | 画像・差分・数値の検証ツールがそろっている |
| 導入を簡単にしたい | `setup.bat` のダブルクリック、または AI に手順書を読ませるだけ |

逆に、次の用途にはほかのプロジェクトが向いている場合があります。

- Windows 以外で使いたい（PLsMayaMCP のセットアップと専用 Maya の起動は Windows 前提です）
- Maya 側に何も入れたくない（commandPort だけで動くプロジェクトが向いています）
- 任意コード実行を最初から完全に無効にした状態で配りたい（既定で無効のプロジェクトが向いています。PLsMayaMCP でも `setup.bat --no-exec` で無効にできます）

---

## 参照した情報

- GG_MayaMCP: https://gimbalgoats.github.io/GG_MayaMCP/ 、https://mcpservers.org/servers/gimbalgoats/gg_mayamcp
- chadrik/maya-mcp-server: https://pypi.org/project/maya-mcp-server/
- PatrickPalmer/MayaMCP: https://github.com/PatrickPalmer/MayaMCP 、https://mcp.so/server/MayaMCP/PatrickPalmer
- dcc-mcp-maya: https://pypi.org/project/dcc-mcp-maya/ 、https://tomevault.io/tome/loonghao/dcc-mcp-maya
- abrahamADSK/maya-mcp: https://glama.ai/mcp/servers/abrahamADSK/maya-mcp
- Autodesk Assistant（Maya 2027）: https://help.autodesk.com/cloudhelp/2027/ENU/Maya-WhatsNew/files/GUID-B126B0C2-A72E-498F-B46B-56DEEFA72478.htm
- Autodesk Product Help MCP Server: https://cgpress.org/archives/autodesk-releases-mcp-server-for-product-help-documentation.html
