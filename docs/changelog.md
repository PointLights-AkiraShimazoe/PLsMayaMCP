# 変更履歴

[← ドキュメント一覧](README.md)

## 0.3.11（2026-12-18）

- `host_build_*` の一覧（`host_builds.json`）を探す場所に、利用者ごとの置き場を足した。探す順は `PLSMCP_HOST_BUILDS` → 利用者ごとの置き場（Windows: `%LOCALAPPDATA%\PLsTools\PLsMayaMCP\host_builds.json`）→ `<REPO>\host_builds.json`。PLsMayaMCP を版ごとのフォルダへ入れ直すと `<REPO>` が変わり、一覧が空になっていた
- `host_build_list` が、探した場所と有無（`searched`）も返す

## 0.3.10（2026-12-14）

PLs Voice2Key を AI から操作するコマンドを同梱した（`plugins/voice2key.py`、`maya_call` で呼ぶ）。説明は [voice2key.md](voice2key.md)。

- 人物登録: `voice2key_character_create` / `voice2key_character_link` / `voice2key_character_select` / `voice2key_characters` / `voice2key_set_project`
- コントローラーとポーズ: `voice2key_controllers_add` / `voice2key_controllers_remove` / `voice2key_rest_capture` / `voice2key_pose_register` / `voice2key_pose_apply` / `voice2key_pose_remove_slot` / `voice2key_options_set` / `voice2key_registration`
- 解析とキー: `voice2key_analyze` / `voice2key_analysis_state` / `voice2key_events` / `voice2key_event_set` / `voice2key_blink_generate` / `voice2key_auto_keys` / `voice2key_live` / `voice2key_live_merge`
- 状態: `voice2key_status` / `voice2key_open_panel`
- 登録の変更は Voice2Key の取り消し（Maya の Undo）に載る。読み取り専用（版管理の共有フォルダ）の登録ファイルには、確認画面を出さずにエラーで止まる
- Voice2Key が入っていない Maya でも読み込める（`voice2key_status` が `installed: false` を返す）

## 0.3.9（2026-12-04）

Autodesk の公式 Maya MCP Server（Maya 2027.3 以降、テックプレビュー）と同じ PC で使う時の対応。

- 専用 Maya では公式の Maya MCP Server を開かないようにした（プリファレンスの写しで `mcpBridgeEnabled` を 0 にし、保存された接続の札も空にする。起動時に開いてしまった時は閉じる）。開いたままだと、公式 MCP のクライアントが使用権を通らずに専用 Maya を操作でき、スクリプトの承認の画面（答える人がいない）でメインスレッドが止まるため。人のプリファレンスは変えない。`PLSMCP_DEDICATED_OFFICIAL_MCP=keep` で止めないこともできる
- `maya_info` に `official_mcp`（公式 MCP がその Maya で開いているか）を足した
- ステータスラインの状態表示を「PLs プラグ」に変えた（停止＝灰の抜けたプラグ／空き＝緑／使用中＝橙）。**クリックでリスナーの開始・停止**ができる。AI が作業中・使用権がある時に停止しようとすると確認を出す（既定は取消）。Maya を開いた時点で、待ち受けの有無にかかわらずプラグを出す（モジュールの `userSetup.py`）
- リスナーを止める時、処理中の呼び出しを途中で切らない（`plsmcp_maya.stop(if_idle=True)` は使用中なら止めずに False を返す）
- 使い分けの説明を [multi-maya.md](multi-maya.md#公式の-maya-mcp-server-と一緒に使う) に足した

## 0.3.8（2026-11-28）

- 2026-11-30 追記: `host_builds.json` の項目に `"maya_closed": false` を書くと、Maya を閉じなくてよい作業として、Maya の確認をせずに始める

ビルドのスクリプトを、AI が PC の上で回せるようにした。

- `host_build_list` / `host_build_start` / `host_build_status` / `host_build_stop` を追加（Maya の外、MCP サーバ側で動く）
- 回せるのは設定ファイル（`PLSMCP_HOST_BUILDS`、既定 `<REPO>\host_builds.json`）に書いたスクリプトだけ。引数も設定で許した物だけ（並びは渡せない）
- 人の Maya が動いている時は始めない（PID とポートを返す。閉じない）。専用 Maya は使用権が空いている物と呼んだ担当の物を閉じてから始める。ほかの担当が使用中なら始めない
- 待たない形で始め、`host_build_status` で状態・終了コード・出力の終わり・`RESULT:` などの要約行を読む。同じビルドは二重に走らせない
- 見張り役のプロセスが出力を全部ログ（`PLSMCP_HOST_BUILD_LOGS`、既定 `<REPO>\_host_build_logs`）に書く。誰が・いつ・何を回したかもログの先頭に書く。窓は出さず、標準入力は空。時間切れ（既定 30 分）で止める

## 0.3.7（2026-11-21）

専用 Maya の GPU メモリが 512 MB と見なされ、テクスチャが縮む問題への対応。

- 原因: Maya が GPU メモリを測れず（測った値は 64 MB 未満）、最低値の 512 MB を使っていた。`MAYA_VP2_DEVICE_OVERRIDE`（DirectX 11 の指定）とプリファレンスの写しは関係なかった（外しても 512 MB）。OS が Maya に許す GPU メモリは 31 GB 以上あり、ジョブや優先度の制限も無い
- `maya_launch` が PC の GPU の専用メモリを DXGI で測り、`MAYA_OGS_GPU_MINIMUM_MEMORY` に渡す。利用者の指定があれば触らない。`PLSMCP_GPU_MEMORY_MB` で値を決める／`0` で止める。戻り値に `gpu_memory_mb`

## 0.3.6（2026-11-18）

専用 Maya がプラグインの確認で止まる／外から閉じられない問題への対応。

- 専用 Maya の写しで、Maya の安全確認を「確認」→「拒否」に変える。信頼されていない場所のプラグインは止まらずにエラーで返る。安全確認そのものは有効のまま
- 写しのフォルダ（専用の導入先を含む）と `module_paths` を信頼済みの場所に足す
- `maya_quit_dedicated(force=true)`: 応答しない専用 Maya をプロセスごと終了する。使用権の札を持っている担当だけ
- `maya_launch(module_paths=[...])`: 検証したい版を、利用者の導入版より先に読む。専用の導入先も利用者の導入版より先に探す
- `module_paths` のパッケージは、起動時に検証版へ固定する（`sys.meta_path`）。人のワークスペースのパネル復元が人の導入版の場所を `sys.path` の先頭に入れても、検証版が読まれる
- Maya 側に `plsmcp_maya.dedicated`（`trust_path` / `prefer_dev` / `prefer_modules`）を追加
- 写し（`s-*`）の片付け: 閉じた時にその写しを消す（終了直後に使用中のファイルが残る時はやり直す）。起動のたびに、使っていた Maya が終わった写しを消す（0.3.5 以前の写しは従来の 2 日）

## 公開準備（2026-11-18）

- `LICENSE`（MIT）、`THIRD_PARTY_NOTICES.md`、`licenses/`（Archify の Apache-2.0・NOTICE・旧 MIT、JetBrains Mono の OFL 1.1）を追加
- Archify 2.16.0 で作った図 3 枚の先頭に権利表記を追加。`server/pyproject.toml` に `license` と `authors` を追加
- 図の記録から作者 PC のパスを除去。コードの動作は変更なし

## 0.3.5（2026-11-14）

- `maya_launch` に `version` 引数を追加。専用 Maya の版を選べるようにした（省略時は従来どおり一番新しい版）
- 入っていない版・プリファレンスが無い版を指定した時は、起動せずに理由と起動できる版の一覧を返す
- 確認: 2024（Python 3.10 / PySide2）・2025・2026（PySide6）で起動、リスナーとプラグインの読み込み、`maya_ping` alive。2023 は開発元の PC で Autodesk のライセンス認証で止まり未確認
- コード図: [専用起動の流れ](diagrams/dedicated-launch.html) / [構成](diagrams/dedicated-launch-architecture.html)

## セットアップ一式（2026-11-14）

- `setup.bat` / `install.py` を追加。置き場所からパスを求め、依存の解決、Maya のモジュール定義、Claude Desktop・Claude Code・Codex への登録、診断までを 1 本で行う
- AI 向けのインストール手順書を追加
- コード図: [セットアップの流れ](diagrams/setup.html) / [構成](diagrams/setup-architecture.html)

## 0.3.4（2026-11-13）

- 任意コード実行を、人の Maya・専用 Maya とも既定で有効にした（止める時は `PLSMCP_EXEC=0`）
- 旧 `PLSMCP_ALLOW_EXEC` / `PLSMCP_DEDICATED_ALLOW_EXEC` を廃止
- 静的検査を、実作業で支障が出た 2 点だけ緩めた（`importlib.reload`、`cmds.rename` などのノード操作）

## 0.3.3（2026-11-11）

- 専用 Maya の任意コード実行を既定で有効にした

## 0.3.2（2026-11-09）

- 同時起動の対策: 起動ごとに別のプリファレンスフォルダを使う。専用 Maya は指定ポートを取れなければ範囲内の別の空きへ移り、実際のポートを知らせる

## 0.3.1（2026-11-09）

- ポートの予約（複数のサーバ・担当が同時に起動しても同じポートを選ばない）
- 応答した Maya が、その `session` で起動した Maya かを照合する（他人の Maya を自分のものと取り違えない）

## 0.3.0（2026-11-08）

- 複数 Maya・複数担当: 使用権（lease）、`maya_claim` / `maya_release` / `maya_launch` / `maya_quit_dedicated`
- 専用 Maya を、人のプリファレンスの写しで起動
- リスナーは 7890〜7899 の空きで起動
- ステータスラインの状態アイコン

## 2026-11-12

- 専用 Maya の起動で、Windows の標準の環境変数（`CommonProgramFiles` など）が欠ける問題を修正（[記録](diagrams/README.md)）

## 0.2.0

- Blender 向け MCP と既存の Maya 向け MCP の設計を統合した最初の版
