# Voice2Key を AI から使う

[← ドキュメント一覧](README.md)

**PLs Voice2Key** は、音声から口（母音・子音）・感情・瞬きを解析して、Maya のリグにキーを打つツールです。PLsMayaMCP の `plugins/voice2key.py` を使うと、Voice2Key のパネルで人がする操作の多くを AI に任せられます。

Voice2Key の紹介動画: [日本語](https://youtu.be/OAKq6F4K1c0) ／ [English](https://youtu.be/CJkOiPvzfeo)

いちばんの用途は **人物登録** です。コントローラーの登録と、あいうえお・子音・喜怒哀楽・瞬きのポーズの登録を、AI がリグを見ながら進められます。

- 必要なもの: Voice2Key（`plsVoice2Key` モジュール）が入った Maya。入っていない Maya では、`voice2key_status` が `installed: false` を返すだけです
- 呼び方: `maya_call`（`allow_exec` は不要）
- 専用 Maya で使う時: 人の Maya に入っている Voice2Key がそのまま読まれます。登録の保存先は、Voice2Key の設定の「保存先」に従います（未設定ならプリファレンスの写しの中なので、人の登録には書きません）

```json
{"command_name": "voice2key_status", "params": {}}
```

## 流れ

1. `voice2key_status` で、Voice2Key の版・ライセンス・プロジェクト・人物・音源を確かめる
2. `voice2key_character_create` で人物を作り、`namespace` でシーンのリグに結ぶ
3. `voice2key_controllers_add` で、口・感情・瞬きのタブごとに使う属性を登録する
4. リグを動かして `voice2key_pose_register` で各ラベルのポーズを登録する（値を直接渡すこともできる）
5. `voice2key_analyze` → `voice2key_analysis_state` で音源を解析する
6. `voice2key_events` / `voice2key_event_set` で吹き出し（解析結果）を確かめて直す
7. `voice2key_auto_keys` でキーを打つ。`voice2key_live_merge` で BaseAnimation へ統合する

人が結果を見る時は `voice2key_open_panel` でパネルを開きます。

## コマンド

### 状態・人物

| コマンド | 内容 | 主な引数 |
|---|---|---|
| `voice2key_status` | 版・ライセンス・プロジェクト・人物・音源・解析・ライブの状態 | なし |
| `voice2key_open_panel` | Voice2Key のパネルを開く | なし |
| `voice2key_characters` | 登録人物の一覧（namespace・どの種類にコントローラーがあるか） | なし |
| `voice2key_set_project` | 人物登録のプロジェクトを切り替える | `project` |
| `voice2key_character_create` | 人物を登録する | `name`, `project`, `namespace`, `color` |
| `voice2key_character_select` | キー対象の人物を切り替える | `character` |
| `voice2key_character_link` | 人物とリグの namespace を結ぶ（人物リンク） | `character`, `namespace` |

`character` は人物の名前か ID です。省くと、キー対象の人物に効きます。

### コントローラー・ポーズ・設定

| コマンド | 内容 | 主な引数 |
|---|---|---|
| `voice2key_registration` | 登録内容（コントローラー・レスト・ポーズ・設定）。シーンに無い属性も返す | `kind`, `character`, `include_values` |
| `voice2key_controllers_add` | 属性を登録する。`plugs` を省くと選択中のノード（チャンネルボックスで選んだ属性があればそれだけ） | `kind`, `plugs`, `namespace` |
| `voice2key_controllers_remove` | 属性の登録を外す | `kind`, `plugs` |
| `voice2key_rest_capture` | 今のリグの値をレストとして取り込む | `kind` |
| `voice2key_pose_register` | ポーズを登録する。`values` を省くと今のリグの値を取り込む | `kind`, `label`, `slot`, `values`, `name` |
| `voice2key_pose_apply` | 登録したポーズをリグに入れる（キーは打たない） | `kind`, `label`, `slot` |
| `voice2key_pose_remove_slot` | パターンを 1 つ消す | `kind`, `label`, `slot` |
| `voice2key_options_set` | キーの計算の設定を変える | `kind`, `options` |

- `kind`: `lip`（口）/ `emo`（感情）/ `blink`（瞬き）
- `label`:
  - 口 … `A I U E O N`（`あ い う え お ん` でも可）、`AA AE AH AO EH ER IH IY UH UW`、`PP FF TH DD KK CH SS NN RR`、`他`
  - 感情 … `喜 怒 哀 楽 驚 恐 嫌 他`（`Joy` `Anger` なども可）
  - 瞬き … `閉 他`
- `slot`: パターンの番号（0 が既定）。今の数と同じ番号を渡すと、パターンを足します
- `plugs` / `values` のキー: `ノード.属性`。namespace は付けても付けなくても構いません。登録内容は namespace なしで保存されます

### 解析・吹き出し・キー

| コマンド | 内容 | 主な引数 |
|---|---|---|
| `voice2key_analyze` | 音源を解析する（すぐ返る） | `source`, `separation`, `speakers` |
| `voice2key_analysis_state` | 解析の進み具合。`done` で音素・感情の数 | なし |
| `voice2key_events` | 吹き出しの一覧 | `lane`, `start`, `end`, `character` |
| `voice2key_event_set` | 吹き出しを直す（ラベル・パターン・強さ・位置・人物など） | `lane`, `event_id`, `changes` |
| `voice2key_blink_generate` | 瞬きの吹き出しを置き直す | `character`, `start`, `end` |
| `voice2key_auto_keys` | 吹き出しから専用レイヤーへキーを打つ（感情 → 口 → 瞬きの順） | `kinds`, `character`, `start`, `end` |
| `voice2key_live` | ライブ（吹き出しを直すたびにキーへ反映）の開始・停止 | `on`, `kinds` |
| `voice2key_live_merge` | 専用レイヤーを BaseAnimation へ統合する | `kind`, `character` |

## 取り消し・保存

- 人物登録・コントローラー・ポーズ・設定の変更は、パネルでの操作と同じく Maya の Undo で戻せます
- キー（`voice2key_auto_keys`）と統合（`voice2key_live_merge`）は、1 回の呼び出しが 1 回の Undo です
- 吹き出しの修正（`voice2key_event_set`）は、パネルの ↶ で戻せます
- 共有フォルダ（版管理）の読み取り専用の登録ファイルには書きません。確認画面を出さずに、ファイルの場所を添えたエラーで止まります。チェックアウトしてから呼び直してください
- ライセンス（試用期間）が有効でない時は、登録・解析・キーの操作がエラーで止まります
