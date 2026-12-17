# ツール一覧

[← ドキュメント一覧](README.md)

全 108 個。どれを AI に見せるかは、プロファイル（`PLSMCP_PROFILE`）で選べます。

| プロファイル | 含むグループ | 公開数（任意コード実行あり） |
|---|---|---|
| `core` | system / scene / nodes / attrs / viewport / verify / history / scripts | 63 |
| `standard`（既定） | core ＋ mesh / material / anim / refs | 92 |
| `full` | standard ＋ rig / curve | 101 |

- 任意コード実行（`script` グループの 3 個）は既定で公開します。`PLSMCP_EXEC=0`（`setup.bat --no-exec`）で各 −3
- 外部アセット・生成（`external` グループの 7 個）は `PLSMCP_ENABLE_EXTERNAL=1` の時だけ公開します
- グループは `core,rig` のように足すこともできます
- `session` 引数は、外部連携以外の全ツールにあります（使用権の札。[multi-maya.md](multi-maya.md)）。下の表では省略しています
- 変更系のツールは、1 回の呼び出しが Undo 1 回分です。途中で失敗すると、その呼び出しで変えた分を巻き戻します
- ツール名は既定で `scene_info` 形式です。`PLSMCP_TOOL_STYLE=dot` で `scene.info` 形式になります

ここに無い操作は、`maya_list_commands` で Maya 側のコマンドを探して `maya_call` で呼びます（plugins/ で追加したコマンドもここに出ます）。

## 接続・Maya の情報・コマンド探し（`system`）

公開条件: core

| ツール | 内容 | 主な引数 |
|---|---|---|
| `maya_ping` | Mayaリスナーの生存確認。メインスレッドを経由しないので、Mayaが重い処理中でも busy 状態を返す。 | — |
| `maya_bootstrap` | Maya の commandPort 経由でリスナーを起動する。Maya 側に何もインストールしていなくても、commandPort が開いていれば接続できる | `commandport` |
| `maya_sessions` | 起動中の Maya（リスナー）をポート走査で列挙する。使用権（担当名・残り秒）と専用 Maya かどうかも返す。lease が null の Maya が空き | — |
| `maya_use_session` | 【旧方式】既定の接続先を切り替える。サーバ全体で共有されるので、複数担当では使わない | `port` |
| `maya_claim` | 指定ポートの Maya の使用権を取る。返る session を以降の全ツールの session 引数に渡す。 | `label`, `port`, `ttl_minutes`, `force` |
| `maya_release` | 使用権を手放す（作業の終わりに必ず呼ぶ）。専用 Maya は閉じない（maya_quit_dedicated で閉じる）。 | — |
| `maya_launch` | 自分専用の Maya を新しく起動し（空のシーン・空いているポート・使用権つき）、すぐ session を返す。 | `label`, `ttl_minutes`, `version`, `module_paths` |
| `maya_quit_dedicated` | maya_launch で起動した専用 Maya を閉じる（使用権を持っている時だけ）。force=true で応答しない Maya をプロセスごと終了。 | `discard_unsaved`, `force` |
| `maya_info` | Maya バージョン・シーン名・単位・上軸・fps・レンダラ・ロード済みプラグイン。最初に呼ぶ。 | — |
| `maya_command_help` | maya.cmds コマンドのフラグ一覧。使い方が不確かなコマンドを推測で使う前に確認する。 | `command_name` |
| `maya_node_type_info` | ノードタイプの継承関係と属性名一覧。 | `node_type`, `attr_limit` |
| `maya_search_commands` | maya.cmds のコマンド名を部分一致検索。名前を推測で書く前に実在を確かめる。 | `keyword`, `limit` |
| `maya_list_commands` | このリスナーが持つ全コマンド(plugins/ で追加されたスタジオ固有コマンドを含む)。 | `pattern`, `limit` |
| `maya_call` | MCPツール未公開のコマンド(plugins/ 追加分など)を呼ぶ。引数検査と Undo は通常ツールと同じ。 | `command_name`, `params` |
| `maya_recent_output` | Maya スクリプトエディタの直近出力。ユーザーの手作業や他ツールが出したエラーもここで読める。 | `limit`, `kinds` |
| `maya_safe_session` | 作業中の自動保存を止め、Undo を有効化する(タイムアウトと巻き戻し不能の予防)。 | `enable` |
| `maya_reload_plugins` | Maya 側 plugins/ フォルダを読み直す。 | — |
| `maya_load_plugin` | プラグインをロードする。 | `plugin` |

## ホストでビルドを回す（`system`）

Maya の外（Windows の上）で、設定ファイルに書いたビルドのスクリプトを回す（0.3.8）。MCP サーバ側で動くので、Maya が閉じていても使える。

| ツール | 内容 | 主な引数 |
|---|---|---|
| `host_build_list` | 回せるビルドの一覧（名前・スクリプトのフルパス・許している引数・走っている job） | — |
| `host_build_start` | ビルドを始めて、すぐ job を返す（待たない）。人の Maya が動いていれば始めない。専用 Maya は使用権が空いている物と自分の物を閉じてから始める | `name`, `args`, `session` |
| `host_build_status` | 状態（starting／running／done／failed／stopped／timeout／lost）・終了コード・出力の終わり・`RESULT:` などの要約行・ログのフルパス | `job`, `tail` |
| `host_build_stop` | 走っているビルドを子のプロセスごと止める | `job`, `session` |

設定ファイルは、`PLSMCP_HOST_BUILDS` → 利用者ごとの置き場（Windows: `%LOCALAPPDATA%\PLsTools\PLsMayaMCP\host_builds.json`）→ `<REPO>\host_builds.json` の順に探します。PLsMayaMCP を版ごとのフォルダへ入れ直しても一覧が消えないよう、利用者ごとの置き場に置くのがおすすめです（`host_build_list` の `searched` に探した場所が出ます）。形は `host_builds.example.json` を見る。引数の種類は `switch`（true で名前だけ付ける）と `choice`（choices の 1 つ）。Maya を閉じなくてよい作業（画像づくりなど）は、項目に `"maya_closed": false` を書くと、Maya の確認をせずに始めます（専用 Maya も閉じません）。回し方は `powershell -NoProfile -ExecutionPolicy Bypass -File "<スクリプト>" <引数>`、作業フォルダはスクリプトのフォルダ。終了コードが 0 でも中身が失敗のスクリプトがあるので、`summary` の `RESULT:` 行も見る。

## シーン（`scene`）

公開条件: core

| ツール | 内容 | 主な引数 |
|---|---|---|
| `scene_info` | シーン要約: ファイル・未保存フラグ・種類別ノード数・選択・タイムレンジ。 | — |
| `scene_list_nodes` | ノード一覧(ページング)。node_type 例: mesh, joint, transform, camera, file。 | `node_type`, `pattern`, `dag_only`, `long_names`, `limit`, `offset` |
| `scene_hierarchy` | DAG 階層ツリー。root 省略でシーン全体(デフォルトカメラ除く)。 | `root`, `depth`, `include_shapes`, `limit` |
| `scene_new` | 新規シーン。未保存の変更があれば確認を取る(force=true は破棄が明示された時のみ)。 | `force` |
| `scene_open` | シーンを開く。未保存の変更があれば確認を取る。 | `path`, `force` |
| `scene_save` | シーン保存(.ma/.mb)。path 省略で上書き保存。 | `path` |
| `scene_import` | FBX/OBJ/ABC/USD(Z)/MA/MB を読み込み、新規トップノードを返す。 | `path`, `namespace`, `group_name` |
| `scene_export` | 拡張子で形式判定して書き出し(.fbx .obj .abc .usd .ma .mb)。nodes 指定で選択書き出し。 | `path`, `nodes`, `overwrite` |
| `scene_missing_files` | テクスチャ・リファレンス・キャッシュ・音声のリンク切れ一覧。 | — |
| `scene_snapshot` | 現在の全トランスフォームの状態を記録。変更前に呼ぶ。 | `name` |
| `scene_compare_snapshot` | スナップショットとの差分(追加/削除/変更ノード)。意図しない変更がないか確認する。 | `name`, `limit` |

## ノード・選択（`nodes`）

公開条件: core

| ツール | 内容 | 主な引数 |
|---|---|---|
| `node_create` | ノード作成。戻り値の node(フルパス)を以降の操作に使う。 | `kind`, `name`, `parent`, `translate`, `rotate`, `scale`, `options` |
| `node_delete` | ノード削除(Undo可)。 | `nodes` |
| `node_duplicate` | 複製/インスタンス。 | `node`, `name`, `instance`, `upstream_graph`, `count` |
| `node_rename` | リネーム。 | `node`, `new_name` |
| `node_parent` | 親子付け。parent 省略でワールド直下へ。 | `nodes`, `parent`, `keep_world_transform` |
| `node_get_transform` | 移動・回転・スケール・ピボット・行列。 | `node`, `space` |
| `node_set_transform` | トランスフォーム設定。設定後の値を返す。 | `node`, `translate`, `rotate`, `scale`, `space`, `relative` |
| `node_freeze_transform` | フリーズトランスフォーム。 | `nodes`, `translate`, `rotate`, `scale` |
| `node_center_pivot` | ピボットを中心へ。 | `nodes` |
| `node_info` | ノード詳細: 型・継承・親子・シェイプ・ヒストリ・ユーザー属性・ロック・リファレンス有無・bbox。 | `node` |
| `selection_get` | 現在の選択(ユーザーが Maya で選んだものを受け取る入口)。 | `long_names`, `include_components` |
| `selection_set` | 選択を設定。コンポーネント(pCube1.f[0:3])可。 | `items`, `add`, `clear` |

## 属性・接続（`attrs`）

公開条件: core

| ツール | 内容 | 主な引数 |
|---|---|---|
| `attr_list` | 属性一覧(値つき)。pattern はワイルドカード(例 'translate*')。 | `node`, `keyable_only`, `user_defined`, `pattern`, `with_values`, `limit`, `offset` |
| `attr_get` | 属性値・型・ロック・入力接続・enum 選択肢。 | `node`, `attr` |
| `attr_set` | 属性設定。double3 は [x,y,z]、enum は名前でも可。入力接続がある属性は拒否。 | `node`, `attr`, `value`, `unlock` |
| `attr_add` | カスタム属性追加。 | `node`, `name`, `attr_type`, `default`, `min_value`, `max_value`, `keyable`, `enum_names` |
| `attr_connect` | 'node.attr' → 'node.attr' を接続。 | `source`, `destination`, `force` |
| `attr_disconnect` | 接続を切断。 | `source`, `destination` |
| `attr_connections` | 接続一覧。 | `node`, `attr`, `direction`, `limit` |

## ビューポート（`viewport`）

公開条件: core

| ツール | 内容 | 主な引数 |
|---|---|---|
| `viewport_capture` | ビューポートを画像で取得(AIが結果を見て判断するための視覚フィードバック)。 | `width`, `height`, `camera`, `frame`, `display` |
| `viewport_frame` | ビューをノードにフィット。 | `nodes`, `camera`, `all_objects` |
| `camera_look_at` | カメラを配置して対象へ向ける。 | `camera`, `target`, `distance`, `position` |

## 計測・検証（`verify`）

公開条件: core

| ツール | 内容 | 主な引数 |
|---|---|---|
| `measure_bbox` | ワールド bbox(min/max/size/center)。 | `nodes` |
| `measure_distance` | 距離計測。bbox_gap は軸ごとの隙間(負=重なり)。 | `node_a`, `node_b`, `mode` |
| `assert_checks` | 決定論的アサーション。作業完了を報告する前に必ず実行し all_passed を確認する。 | `checks` |

## Undo（`history`）

公開条件: core

| ツール | 内容 | 主な引数 |
|---|---|---|
| `history_undo` | Undo。ツール1回=1ステップ。 | `steps` |
| `history_redo` | Redo。 | `steps` |
| `history_status` | Undo キューの状態。 | — |

## 承認済みスクリプト（`scripts`）

公開条件: 常時

| ツール | 内容 | 主な引数 |
|---|---|---|
| `script_list_approved` | 承認済みスクリプト(スタジオが置いた .py)の一覧と main() の引数。静的解析のみで実行はしない。 | — |
| `script_run_approved` | 承認済みスクリプトの main(**params) を実行する。任意コード実行の許可は不要。 | `name`, `params` |
| `script_permissions` | コード実行まわりの許可状態(なぜ実行できないかを自分で確認するため)。 | — |

## メッシュ（`mesh`）

公開条件: standard

| ツール | 内容 | 主な引数 |
|---|---|---|
| `mesh_info` | 頂点/面/三角数、UVセット、bbox、non-manifold・lamina 数(検品用)。 | `mesh` |
| `mesh_extrude` | フェース押し出し。components 例 ['pCube1.f[1]']。 | `components`, `local_translate_z`, `divisions`, `keep_faces_together` |
| `mesh_bevel` | ベベル。メッシュ名またはエッジ成分。 | `targets`, `fraction`, `segments`, `chamfer` |
| `mesh_smooth` | スムース(分割)。 | `mesh`, `divisions` |
| `mesh_combine` | 結合。 | `meshes`, `name`, `merge_uv_sets` |
| `mesh_separate` | シェル単位で分離。 | `mesh` |
| `mesh_boolean` | ブーリアン。 | `mesh_a`, `mesh_b`, `operation`, `name` |
| `mesh_mirror` | ミラー(ワールド軸)。 | `mesh`, `axis`, `direction`, `merge` |
| `mesh_reduce` | ポリゴンリダクション(AI生成/スキャンモデルの軽量化)。 | `mesh`, `percentage`, `keep_border`, `keep_uv_border` |
| `mesh_cleanup` | 頂点マージ・法線統一・ヒストリ削除。結果の mesh_info を返す。 | `meshes`, `merge_distance`, `delete_history`, `conform_normals` |
| `mesh_auto_uv` | 自動UV(投影→Unfold→Layout)。 | `mesh`, `method`, `planes`, `unfold`, `layout` |

## マテリアル・ライト（`material`）

公開条件: standard

| ツール | 内容 | 主な引数 |
|---|---|---|
| `material_list` | シェーディンググループとシェーダ・割当先一覧。 | `limit` |
| `material_create` | シェーダ+SG 作成。shader_type: standardSurface/openPBRSurface/lambert/blinn/aiStandardSurface。 | `name`, `shader_type`, `base_color`, `roughness`, `metalness` |
| `material_assign` | 割当(オブジェクト/フェース)。 | `material`, `targets` |
| `material_set_params` | シェーダパラメータ設定。 | `material`, `params` |
| `material_set_texture` | テクスチャ接続(file+place2d。normal は bump2d tangent space、スカラーは Raw)。 | `material`, `slot`, `path`, `color_space`, `uv_tiling` |
| `light_create_hdri` | HDRI ドームライト(Arnold aiSkyDomeLight)。 | `path`, `name`, `intensity` |

## アニメーション（`anim`）

公開条件: standard

| ツール | 内容 | 主な引数 |
|---|---|---|
| `anim_set_key` | キー設定。value 指定時は attributes を1つに。 | `node`, `attributes`, `time`, `value` |
| `anim_get_keys` | キー一覧(時間・値・接線)。 | `node`, `attribute`, `limit` |
| `anim_delete_keys` | キー削除(範囲指定可)。 | `node`, `attribute`, `start`, `end` |
| `anim_set_time_range` | 再生範囲・アニメーション範囲・fps 設定。 | `start`, `end`, `anim_start`, `anim_end`, `fps` |
| `anim_set_current_time` | 現在フレーム移動。 | `frame` |
| `anim_set_tangents` | 接線タイプ変更。 | `node`, `in_type`, `out_type`, `attribute`, `start`, `end` |
| `anim_bake` | ベイク(コンストレイント/シミュレーション結果をキー化)。 | `nodes`, `start`, `end`, `attributes`, `simulation`, `sample` |

## リファレンス・名前空間（`refs`）

公開条件: standard

| ツール | 内容 | 主な引数 |
|---|---|---|
| `reference_list` | リファレンス一覧(パス・名前空間・ロード状態・リンク切れ)。 | `limit` |
| `reference_create` | ファイルをリファレンスとして読み込む。 | `path`, `namespace` |
| `reference_set_loaded` | リファレンスのロード / アンロード(重いシーンの軽量化)。 | `reference`, `loaded` |
| `reference_replace` | リファレンス先ファイルを差し替える(リンク切れ修復・バージョン差し替え)。 | `reference`, `path` |
| `namespace_list` | 名前空間の一覧とノード数。 | `root`, `recursive` |

## リグ・スキン・デフォーマ（`rig`）

公開条件: full

| ツール | 内容 | 主な引数 |
|---|---|---|
| `rig_create_joint_chain` | ワールド座標列からジョイントチェーン作成+ジョイントオリエント。 | `positions`, `prefix`, `parent`, `orient`, `secondary_axis` |
| `rig_ik_handle` | IKハンドル作成。 | `start_joint`, `end_joint`, `solver`, `name`, `curve` |
| `rig_constraint` | コンストレイント作成。 | `kind`, `drivers`, `driven`, `maintain_offset`, `aim_vector`, `up_vector`, `world_up_type`, `world_up_object`, `skip_translate`, `skip_rotate` |
| `rig_skin_bind` | スキンバインド。 | `joints`, `mesh`, `max_influences`, `bind_method`, `skin_method`, `normalize`, `name` |
| `rig_skin_info` | skinCluster 情報。sample_vertices で頂点ウェイトを取得。 | `mesh`, `sample_vertices` |
| `rig_skin_copy_weights` | ウェイトコピー(両方バインド済みであること)。 | `source_mesh`, `target_meshes`, `surface_association`, `influence_association` |
| `deformer_create` | デフォーマ作成。blendShape は [ターゲット..., ベース]、wrap は [対象..., ドライバ]。 | `kind`, `targets`, `name`, `options` |

## カーブ（`curve`）

公開条件: full

| ツール | 内容 | 主な引数 |
|---|---|---|
| `curve_create` | リグ用コントローラ等の NURBS カーブを作る。 | `shape`, `name`, `degree`, `scale`, `normal`, `points`, `translate` |
| `curve_info` | カーブのスパン・次数・CV・長さ。 | `curve` |

## 任意コード実行（`script`）

公開条件: PLSMCP_EXEC=1（既定）

| ツール | 内容 | 主な引数 |
|---|---|---|
| `script_write_module` | コードを .py ファイルとして保存する(実行はしない)。保存後 script_run_approved で実行できる。 | `name`, `code`, `overwrite` |
| `script_exec_python` | 【最終手段】Maya内で Python 実行。cmds/mel/om が使用可。変数 result の値を返す。 | `code` |
| `script_exec_mel` | 【最終手段】Maya内で MEL 実行。 | `code` |

## 外部アセット・生成（`external`）

公開条件: PLSMCP_ENABLE_EXTERNAL=1

| ツール | 内容 | 主な引数 |
|---|---|---|
| `polyhaven_search` | Poly Haven(CC0)のアセット検索。query は名前/タグの部分一致。 | `asset_type`, `query`, `categories`, `limit` |
| `polyhaven_download` | Poly Haven アセットを取得して Maya に取り込む。 | `asset_id`, `asset_type`, `resolution`, `assign_to` |
| `sketchfab_search` | Sketchfab モデル検索。ライセンスは作品ごとに異なるので必ず確認する。 | `query`, `limit`, `downloadable` |
| `sketchfab_download` | Sketchfab モデルを取得して Maya に読込(USDZ 優先。glTF は Maya 側に対応トランスレータが必要)。 | `uid`, `name` |
| `rodin_generate` | テキスト/画像から3Dモデル生成ジョブを投入。戻り値の job を rodin_status / rodin_import に渡す。 | `prompt`, `image_paths`, `tier`, `geometry_format` |
| `rodin_status` | 生成ジョブの状態。done=true になったら rodin_import。 | `job` |
| `rodin_import` | 完了した生成結果をダウンロードして Maya に読込。読込後 mesh_info で検品すること。 | `job`, `name` |

## plugins/ に同梱しているコマンド（`maya_call` で呼ぶ）

| ファイル | コマンド | 内容 |
|---|---|---|
| `ui_dock.py` | `ui_dock` / `ui_control_info` | パネルのドッキング操作と観察 |
| `perf.py` | `perf_*` | Maya Profiler・Qt イベント・選択まわりの計測 |
| `voice2key.py` | `voice2key_*` | PLs Voice2Key の人物登録・ポーズ登録・解析・キー（[voice2key.md](voice2key.md)） |

呼び方の例:

```json
{"command_name": "ui_control_info", "params": {"controls": ["<コントロール名>"]}}
```
