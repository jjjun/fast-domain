# BaseModelAuto 完全ガイド

**このドキュメントについて**: `fast_domain.repom` の `BaseModelAuto` によるスキーマ自動生成機能の完全ガイドです。SQLAlchemy モデルから Pydantic スキーマを自動生成し、FastAPI での開発を効率化します。

`BaseModelAuto` はもともと repom パッケージにありましたが、FastAPI/Pydantic に依存する
Web 層の責務のため repom から `fast_domain.repom` へ移管されました
（[repom bridge layer](README.md) 参照）。repom に残る `BaseModel` は引き続き
`repom.models` からインポートします。`@response_field` や `get_create_schema()` などの
スキーマ自動生成 API は `BaseModelAuto` にだけあり、`BaseModel` にはありません。
自動生成を使うモデルは `BaseModelAuto` を継承してください。

## 📚 目次

1. [概要](#概要)
2. [BaseModelAuto: Create/Update スキーマ自動生成](#basemodelauto-createupdate-スキーマ自動生成)
3. [Response スキーマ & @response_field デコレータ](#response-スキーマ--response_field-デコレータ)
4. [前方参照の解決](#前方参照の解決)
5. [スキーマ生成ルール詳細](#スキーマ生成ルール詳細)
6. [複合主キー対応](#複合主キー対応)
7. [技術詳細: 内部実装](#技術詳細-内部実装)
8. [FastAPI 統合例](#fastapi-統合例)
9. [ベストプラクティス](#ベストプラクティス)
10. [トラブルシューティング](#トラブルシューティング)

---

## 概要

`fast_domain.repom` では、SQLAlchemy モデルから FastAPI の Pydantic スキーマを自動生成する機能を提供しています。

### このガイドで学べること

- ✅ SQLAlchemy モデルから Pydantic スキーマを自動生成
- ✅ Create/Update/Response スキーマの生成方法
- ✅ @response_field デコレータの使い方
- ✅ 前方参照の解決方法
- ✅ FastAPI での実装パターン
- ✅ トラブルシューティングと解決方法

### 主な機能

1. **BaseModelAuto**: Column の `info` メタデータから Create/Update スキーマを自動生成
2. **@response_field デコレータ**: `to_dict()` メソッドの追加フィールドを宣言し、Response スキーマを自動生成

### コード削減効果

**従来の手動定義**:
```python
# 手動で定義する場合（77行）
class TimeActivityCreate(BaseModel):
    name: str = Field(description='活動名（重複不可）', max_length=100)
    color: str = Field(description='カラーコード（例: #FF5733）', max_length=7)
    sort_order: int = Field(default=0, description='表示順序')
    is_active: bool = Field(default=True, description='有効/無効フラグ')

class TimeActivityUpdate(BaseModel):
    name: Optional[str] = Field(default=None, description='活動名（重複不可）', max_length=100)
    color: Optional[str] = Field(default=None, description='カラーコード（例: #FF5733）', max_length=7)
    sort_order: Optional[int] = Field(default=None, description='表示順序')
    is_active: Optional[bool] = Field(default=None, description='有効/無効フラグ')
```

**BaseModelAuto 使用**:
```python
# 自動生成（2行）
TimeActivityCreate = TimeActivityModel.get_create_schema()
TimeActivityUpdate = TimeActivityModel.get_update_schema()
```

**削減効果**: 77% のコード削減（77行 → 18行）

---

## BaseModelAuto: Create/Update スキーマ自動生成

### 基本的な使い方

```python
from fast_domain.repom import BaseModelAuto
from sqlalchemy import String, Integer, Boolean
from sqlalchemy.orm import Mapped, mapped_column

class TimeActivityModel(BaseModelAuto, use_id=True, use_created_at=True, use_updated_at=True):
    __tablename__ = "time_activities"

    name: Mapped[str] = mapped_column(
        String(100), 
        nullable=False, 
        unique=True,
        info={'description': '活動名（重複不可）'}
    )
    color: Mapped[str] = mapped_column(
        String(7), 
        nullable=False,
        info={'description': 'カラーコード（例: #FF5733）'}
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, 
        nullable=False, 
        default=0,
        info={'description': '表示順序'}
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, 
        nullable=False, 
        default=True,
        info={'description': '有効/無効フラグ'}
    )
```

### スキーマ自動生成

```python
# Create スキーマを自動生成
TimeActivityCreate = TimeActivityModel.get_create_schema()

# Update スキーマを自動生成
TimeActivityUpdate = TimeActivityModel.get_update_schema()

# FastAPI で使用
from fastapi import FastAPI
app = FastAPI()

@app.post("/activities/", response_model=TimeActivityResponse)
def create_activity(activity: TimeActivityCreate):
    # ...
```

### 生成されるスキーマの内容

**Create スキーマ** (`TimeActivityCreate`):
```python
# 自動生成される内容（概念的表現）
class TimeActivityCreate(BaseModel):
    name: str = Field(description='活動名（重複不可）', max_length=100)
    color: str = Field(description='カラーコード（例: #FF5733）', max_length=7)
    sort_order: int = Field(default=0, description='表示順序')
    is_active: bool = Field(default=True, description='有効/無効フラグ')
    # id, created_at, updated_at は除外される
```

**Update スキーマ** (`TimeActivityUpdate`):
```python
# 自動生成される内容（概念的表現）
class TimeActivityUpdate(BaseModel):
    name: Optional[str] = Field(default=None, description='活動名（重複不可）', max_length=100)
    color: Optional[str] = Field(default=None, description='カラーコード（例: #FF5733）', max_length=7)
    sort_order: Optional[int] = Field(default=None, description='表示順序')
    is_active: Optional[bool] = Field(default=None, description='有効/無効フラグ')
    # すべてのフィールドが Optional になる
```

### Column.info メタデータのオプション

| キー | 型 | 説明 |
|------|----|----|
| `description` | str | フィールドの説明（Field の description に使用） |
| `in_create` | bool | Create スキーマに含めるか（デフォルト: auto） |
| `in_update` | bool | Update スキーマに含めるか（デフォルト: auto） |
| `in_response` | bool | Response スキーマに含めるか（通常 True、`sensitive_fields` は False） |
| `server_managed` | bool | `True` の場合、Create/Update スキーマから除外 |
| `required_on_create` | bool | Create スキーマで必須にするか（下記参照） |

**Create スキーマの必須判定**: `info` に `create_required` / `required_on_create` /
`required` のいずれかがあれば（この順に最初に見つかったキーを採用）、その真偽値が
そのまま必須かどうかになります。どれも無い場合は、クライアント側 `default`・
`server_default` が無く `nullable=False` のカラムだけが必須になります。必須でない
フィールドは、定数の `default` があればその値、なければ `Optional[...]`（デフォルト
`None`）になります。Update スキーマは常に全フィールドが `Optional` です。

```python
# nullable なカラムでも Create で必須にする
email: Mapped[Optional[str]] = mapped_column(String(255), info={'required_on_create': True})

# NOT NULL でも Create では省略可能にする（アプリ側で補完する場合など）
nickname: Mapped[str] = mapped_column(String(100), info={'required_on_create': False})
```

### 自動除外ルール

以下のフィールドは自動的に除外されます：

1. **サーバー管理カラム（Create/Update のみ）**: mapper のすべての主キー、`created_at`,
   `updated_at`, `deleted_at`、および `info={'server_managed': True}` のカラム
   - この除外ルールは Response スキーマには適用されません
2. **明示的除外**: `info={'in_create': False}` または `info={'in_update': False}`

自然キーなど、クライアントから主キーを受け取る必要がある場合は、該当カラムに
`info={'in_create': True}` を指定すると Create スキーマに含められます。Response スキーマは
モデルの `sensitive_fields` をデフォルトで除外し、`info={'in_response': True}` で個別に含められます。

**主キーではない外部キー（`*_id`）は通常除外されません**。関連を指定するため Create/Update/Response
スキーマに含まれます。Response では `sensitive_fields` の指定により除外される場合があります。
センシティブな外部キーは `sensitive_fields` または `info={'in_response': False}` で Response
から除外し、Create/Update では対応する `in_*` を `False` にして明示的に除外してください。

### カスタム除外

```python
# 特定のフィールドを除外
UserCreateCustom = UserModel.get_create_schema(
    exclude_fields=['password_hash', 'internal_notes']
)
```

`exclude_fields` は `get_create_schema()` / `get_update_schema()` で使えます
（`get_response_schema()` にはありません。Response から外したいカラムは
`info={'in_response': False}` を指定します）。

### スキーマ名と validator_mixin

`get_create_schema()` / `get_update_schema()` は `schema_name`（省略時は
`{モデル名から "Model" を除いた名前}Create` / `...Update`）と、Pydantic の
バリデータを持つ `validator_mixin` を受け取ります。`validator_mixin` は生成される
スキーマの基底クラスに `(pydantic.BaseModel, validator_mixin)` として加えられます。

```python
from pydantic import field_validator

class EmailValidatorMixin:
    @field_validator('email', check_fields=False)
    @classmethod
    def lower_email(cls, value):
        return value.lower() if value else value

UserCreate = UserModel.get_create_schema(
    schema_name="UserCreateWithValidation",
    validator_mixin=EmailValidatorMixin,
)
```

スキーマは `(schema_name, validator_mixin, exclude_fields)` の組み合わせごとに
キャッシュされます。

---

## Response スキーマ & @response_field デコレータ

### 基本的な使い方

```python
from fast_domain.repom import BaseModelAuto
from sqlalchemy import String, Integer, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from typing import Optional

class VoiceScriptLineModel(BaseModelAuto):
    __tablename__ = "voice_script_lines"
    
    # ... カラム定義
    scene_id: Mapped[int] = mapped_column(Integer, ForeignKey('scenes.id'))
    notes: Mapped[Optional[str]] = mapped_column(String(500))
    character_name: Mapped[Optional[str]] = mapped_column(String(100))
    
    @property
    def text(self) -> str | None:
        """最新の Log のテキストを返す"""
        log = self.latest_log
        return log.text if log else None
    
    @property
    def has_voice(self) -> bool:
        """音声が生成済みかどうか"""
        return self.asset_item_id is not None

    @BaseModelAuto.response_field(
        text=str | None,
        has_voice=bool,
        latest_job=dict | None,
        logs="List[VoiceScriptLineLogResponse]"  # 前方参照
    )
    def to_dict(self):
        data = super().to_dict()
        data.update({
            "text": self.text,
            "has_voice": self.has_voice,
            "latest_job": self.latest_job,
            "logs": [log.to_dict() for log in self.logs],
        })
        return data
```

### Response スキーマ生成

```python
# Response スキーマを自動生成
VoiceScriptLineResponse = VoiceScriptLineModel.get_response_schema()

# 前方参照を解決
VoiceScriptLineLogResponse = VoiceScriptLineLogModel.get_response_schema()
VoiceScriptLineResponse = VoiceScriptLineModel.get_response_schema(
    forward_refs={
        'VoiceScriptLineLogResponse': VoiceScriptLineLogResponse
    }
)
```

### 生成されるスキーマの内容

```python
# 自動生成される内容（概念的表現）
class VoiceScriptLineResponse(BaseModel):
    # SQLAlchemy カラムから自動取得
    id: int
    scene_id: int
    notes: Optional[str] = None
    character_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    
    # @response_field で宣言された追加フィールド
    text: str | None
    has_voice: bool
    latest_job: dict | None
    logs: List[VoiceScriptLineLogResponse]
```

Response スキーマでは nullable なカラムだけが `Optional[...]` になります。
`BaseModel` が追加する `created_at` / `updated_at` は `nullable=False` のため、ここでは
必須の `datetime` フィールドです。

### パフォーマンス最適化

1. **スキーマキャッシュ**: 生成されたスキーマは自動的にキャッシュされる
2. **メタデータのみ**: デコレータは型情報を保存するだけ（実行時影響なし）
3. **遅延評価**: スキーマは必要になった時点で生成される

```python
# 初回はスキーマ生成
schema1 = MyModel.get_response_schema()  # 生成処理

# 2回目以降はキャッシュから取得
schema2 = MyModel.get_response_schema()  # キャッシュ取得（高速）
```

---

## 前方参照の解決

### 問題: 循環参照やまだ定義されていないクラスへの参照

```python
# ❌ これはエラーになる
class ReviewModel(BaseModelAuto):
    @BaseModelAuto.response_field(
        related_books=List[BookResponse]  # BookResponse がまだ定義されていない
    )
    def to_dict(self):
        ...
```

### 解決法: 文字列型アノテーションと forward_refs

**重要**: 標準型（`List`, `Dict`, `Optional`）は自動解決されるため、カスタム型のみ指定してください。

```python
# ✅ 正しい実装
class ReviewModel(BaseModelAuto):
    @BaseModelAuto.response_field(
        tags=List[str],                        # 標準型：自動解決
        related_books="List[BookResponse]",    # カスタム型：文字列で指定
        parent_item="ParentItemResponse | None"
    )
    def to_dict(self):
        return {
            "tags": ["fiction", "mystery"],
            "related_books": [book.to_dict() for book in self.books],
            "parent_item": self.parent.to_dict() if self.parent else None
        }

# スキーマ生成（カスタム型のみ指定）
BookResponse = BookModel.get_response_schema()
ParentItemResponse = ParentItemModel.get_response_schema()

ResponseSchema = ReviewModel.get_response_schema(
    forward_refs={
        'BookResponse': BookResponse,
        'ParentItemResponse': ParentItemResponse
    }
)
```

### エラーハンドリング

前方参照が解決できない場合、`SchemaGenerationError` 例外が発生し、具体的な解決策を含むエラーメッセージが表示されます。

```python
from fast_domain.repom import SchemaGenerationError

try:
    schema = Task.get_response_schema(forward_refs={})
except SchemaGenerationError as e:
    print(e)
    # エラーメッセージに未定義型と解決方法が含まれる
```

---

## スキーマ生成ルール詳細

### デフォルトの包含/除外ルール

| フィールド種類 | Create | Update | Response | 理由 |
|---------------|--------|--------|----------|------|
| 主キー | ❌（`in_create=True` で opt-in） | ❌（`in_update=True` で opt-in） | ✅ | デフォルトでサーバー管理 |
| `created_at`, `updated_at`, `deleted_at` | ❌ | ❌ | ✅ | サーバー管理 |
| `server_managed=True` | ❌ | ❌ | ✅ | `Column.info` でサーバー管理を指定 |
| `sensitive_fields` | ✅ | ✅ | ❌（`in_response=True` で opt-in） | レスポンスでの情報露出を防ぐ |
| 外部キー (`*_id`) | ✅ | ✅ | ✅ | 関連を指定するため必要 |
| 通常カラム | ✅ | ✅ | ✅ | ユーザーデータ |
| `@property` | ❌ | ❌ | ❌ | データベースに存在しない |
| `@response_field` | ❌ | ❌ | ✅ | Response 専用の追加フィールド |

### Column.info による制御

```python
from sqlalchemy.orm import Mapped, mapped_column
from typing import Optional

class UserModel(BaseModelAuto):
    __tablename__ = "users"
    
    # Create にのみ含める（パスワード設定）
    password: Mapped[str] = mapped_column(
        String(255),
        info={
            'in_create': True,
            'in_update': False,  # パスワード変更は別エンドポイント
            'in_response': False  # レスポンスには含めない
        }
    )
    
    # Update にのみ含める
    profile_image_url: Mapped[Optional[str]] = mapped_column(
        String(500),
        info={
            'in_create': False,  # 初回は空でOK
            'in_update': True,   # 後で更新可能
            'in_response': True
        }
    )

    # Response にのみ含める（計算フィールド）
    @BaseModelAuto.response_field(
        full_name=str,
        is_premium=bool
    )
    def to_dict(self):
        data = super().to_dict()
        data.update({
            'full_name': f"{self.first_name} {self.last_name}",
            'is_premium': self.subscription_tier == 'premium'
        })
        return data
```

### SQLAlchemy Enum の Literal 変換

`Enum` 型のカラムは自動的に `typing.Literal` に展開され、Swagger UI でも選択肢付きで表示されます（Create/Update/Response すべてのスキーマで有効）。

```python
from enum import Enum as PyEnum
from sqlalchemy import Enum as SQLAEnum

class PublishStatus(str, PyEnum):
    DRAFT = "draft"
    PUBLIC = "public"

class ArticleModel(BaseModelAuto):
    __tablename__ = "articles"

    status: Mapped[PublishStatus] = mapped_column(
        SQLAEnum(PublishStatus),
        nullable=False,
        info={'description': '公開状態'}
    )

# 生成されるスキーマ例（response）
ArticleResponse = ArticleModel.get_response_schema()
assert ArticleResponse.model_fields['status'].annotation == Literal["draft", "public"]
```

**効果**

- API ドキュメントで許可される値が明示される
- Swagger UI でドロップダウンが表示され、入力ミスを防止
- Enum 定義を単一箇所に集約しつつ、Pydantic のバリデーションを活用

---

## 複合主キー対応

### use_id=False（複合主キー）

複合主キーを使用する場合は `use_id=False` を指定します。

```python
from sqlalchemy.orm import Mapped, mapped_column
from datetime import date, time

class TimeBlockModel(BaseModelAuto, use_id=False, use_created_at=True, use_updated_at=True):
    __tablename__ = "time_blocks"
    
    date: Mapped[date] = mapped_column(Date, primary_key=True, info={'description': '日付'})
    start_time: Mapped[time] = mapped_column(Time, primary_key=True, info={'description': '開始時刻'})
    activity_id: Mapped[int] = mapped_column(Integer, ForeignKey('time_activities.id'))
```

### クラスフラグ

`BaseModelAuto`（継承元の repom `BaseModel`）がクラス定義時に受け取るキーワードは
次の 4 つだけです。これ以外（例: `use_composite_pk`）を渡すと `TypeError` になります。

| フラグ | デフォルト | 説明 |
|---|---|---|
| `use_id` | `True` | 自動採番の `id` カラムを追加する。複合主キー・カスタム主キーのモデルは `False` にする |
| `use_uuid` | `False` | `id` を `VARCHAR(36)` の UUID 主キーにする（`use_id` は自動的に `False`。`use_id=True` との同時指定はエラー） |
| `use_created_at` | `False` | `created_at` カラムを追加する |
| `use_updated_at` | `False` | `updated_at` カラムを追加する |

同じ名前のクラス属性（`use_id = False` など）でも指定でき、指定が無ければ親クラスの値を継承します。

---

## 技術詳細: 内部実装

### スキーマ生成フロー

1. **デコレータ実行** (インポート時): `@response_field` が型情報を `to_dict._response_fields` に保存
2. **スキーマ生成** (実行時): `get_response_schema()` を呼び出し
3. **フィールド収集**: SQLAlchemy カラム + `@response_field` の追加フィールド
4. **Pydantic スキーマ作成**: `create_model()` で生成
5. **前方参照解決**: `forward_refs` が指定されている場合、`model_rebuild()` を実行
6. **キャッシュ**: 生成されたスキーマをキャッシュ

### キャッシュ機構

キャッシュは `BaseModelAuto` のクラス変数（全モデルで共有）で、モデルクラスをキーにした
`WeakKeyDictionary` です。値は「スキーマ生成引数のタプル → 生成済みスキーマ」の辞書です。

```python
# キャッシュ辞書
BaseModelAuto._create_schemas:   WeakKeyDictionary[type, Dict[tuple, Type[Any]]]
BaseModelAuto._update_schemas:   WeakKeyDictionary[type, Dict[tuple, Type[Any]]]
BaseModelAuto._response_schemas: WeakKeyDictionary[type, Dict[tuple, Type[Any]]]

# キャッシュキー（モデルクラスごとの辞書の中のキー）
# Create / Update: (schema_name, validator_mixin, tuple(sorted(exclude_fields)))
# Response:        (schema_name, tuple(sorted(forward_refs.keys())))
```

### グローバルレジストリ

- **`_EXTRA_FIELDS_REGISTRY`**: `WeakKeyDictionary[type, Dict[str, Any]]`
- メモリリーク防止のため `WeakKeyDictionary` を使用
- モデルクラスが参照されなくなると自動的にクリーンアップ
- `@response_field` で宣言された追加フィールドは、初回の `get_response_schema()` 呼び出し時に
  このレジストリへ登録されます。`Model.get_extra_fields_debug()` で、そのモデルに登録済みの
  追加フィールド（フィールド名 → 型）を確認できます（デバッグ用）

```python
VoiceScriptLineModel.get_response_schema(forward_refs={...})
VoiceScriptLineModel.get_extra_fields_debug()
# {'text': str | None, 'has_voice': bool, 'latest_job': dict | None,
#  'logs': 'List[VoiceScriptLineLogResponse]'}
```

`get_response_schema()` を呼ぶ前は空の辞書を返します。

---

## FastAPI 統合例

### 基本的なCRUD エンドポイント

```python
from fastapi import FastAPI, Depends, HTTPException
from sqlalchemy.orm import Session

from repom.database import get_db_session
from your_project.models import TimeActivityModel

app = FastAPI()

# モジュールレベルでスキーマを生成（推奨）
TimeActivityResponse = TimeActivityModel.get_response_schema()
TimeActivityCreate = TimeActivityModel.get_create_schema()
TimeActivityUpdate = TimeActivityModel.get_update_schema()

@app.get("/activities/", response_model=list[TimeActivityResponse])
def list_activities(session: Session = Depends(get_db_session)):
    activities = session.query(TimeActivityModel).all()
    return [activity.to_dict() for activity in activities]

@app.post("/activities/", response_model=TimeActivityResponse, status_code=201)
def create_activity(
    activity: TimeActivityCreate,
    session: Session = Depends(get_db_session),
):
    db_activity = TimeActivityModel(**activity.model_dump())
    session.add(db_activity)
    session.commit()
    session.refresh(db_activity)
    return db_activity.to_dict()

@app.patch("/activities/{activity_id}", response_model=TimeActivityResponse)
def update_activity(
    activity_id: int,
    updates: TimeActivityUpdate,
    session: Session = Depends(get_db_session),
):
    activity = session.get(TimeActivityModel, activity_id)
    if not activity:
        raise HTTPException(status_code=404, detail="Activity not found")

    activity.update_from_dict(
        updates.model_dump(exclude_unset=True),
        allowed_fields={"name", "color", "sort_order", "is_active"},
    )
    session.commit()
    session.refresh(activity)
    return activity.to_dict()
```

### スキーマ生成のタイミング

**推奨**: モジュールインポート時に生成

```python
# ✅ 推奨: モジュールレベル
MyModelResponse = MyModel.get_response_schema()

@app.get("/items", response_model=MyModelResponse)
def get_items():
    ...
```

**非推奨**: リクエストごとに生成

```python
# ❌ 非推奨: リクエストごと
@app.get("/items")
def get_items():
    MyModelResponse = MyModel.get_response_schema()  # 遅い
    ...
```

---

## ベストプラクティス

### 1. Column.info を必ず指定

```python
from sqlalchemy.orm import Mapped, mapped_column

# ✅ 推奨
name: Mapped[str] = mapped_column(
    String(100), 
    nullable=False,
    info={'description': '活動名（重複不可、最大100文字）'}
)
```

### 2. 具体的な型アノテーション

```python
# ✅ 推奨
@BaseModelAuto.response_field(
    items="List[ItemResponse]",
    metadata="Dict[str, Any]"
)

# ❌ 避ける
@BaseModelAuto.response_field(
    items=Any,
    metadata=Any
)
```

### 3. モジュールレベルでスキーマ生成

```python
# ✅ 推奨: アプリケーション起動時に生成
UserResponse = UserModel.get_response_schema()
PostResponse = PostModel.get_response_schema()
```

---

## トラブルシューティング

### 前方参照エラー

**エラー**: `NameError: name 'SomeResponse' is not defined`

**解決法**:
```python
# 文字列で型を指定し、forward_refs で解決
@BaseModelAuto.response_field(related="List[SomeResponse]")
def to_dict(self):
    ...

schema = MyModel.get_response_schema(
    forward_refs={'SomeResponse': SomeResponse}
)
```

### 複合主キーモデルの既定の並び順

`repo.find()` に `order_by` と Repository の `default_order_by` のどちらも指定しない場合、
repom は主キー列すべてを昇順にした `ORDER BY` を付けます。複合主キーでも結果の並び順は
主キー列で決まります。

別の既定順が必要な場合は、Repository に `allowed_order_columns` と `default_order_by` を設定します。
```python
class TimeBlockRepository(BaseRepository[TimeBlockModel]):
    allowed_order_columns = ["date", "start_time"]
    default_order_by = "date:asc"
```

### スキーマキャッシュクリア

キャッシュは全モデルで共有される `WeakKeyDictionary` なので、`.clear()` は他のモデルの
キャッシュも消します。対象モデルの分だけ消す場合は `pop()` を使います。

```python
# 開発中にスキーマが更新されない場合（MyModel の分だけ削除）
MyModel._response_schemas.pop(MyModel, None)
MyModel._create_schemas.pop(MyModel, None)
MyModel._update_schemas.pop(MyModel, None)
```

### 循環インポートの回避

```python
# ❌ 避ける: 循環インポート
from models.b import BModel

# ✅ 推奨: 文字列参照
@BaseModelAuto.response_field(b_items="List[BResponse]")
def to_dict(self):
    ...
```

---

## 関連ドキュメント

- **repom bridge layer 概要**: [README.md](README.md)
- **BaseRepository & FilterParams**: [../repository_pattern_guide.md](../repository_pattern_guide.md)
- **order_by / FilterParams の FastAPI 統合**: [order_by_and_filter_params_guide.md](order_by_and_filter_params_guide.md)
- **Soft Delete Guide**: `submod/repom/docs/guides/model/soft_delete_guide.md`

---

**作成日**: 2025-11-15
**最終更新**: 2026-09-29（実装との差分を修正し、`info` キー・`validator_mixin` などを追記）
**バージョン**: 統合版 v1.1 (実装整合性チェック完了)
