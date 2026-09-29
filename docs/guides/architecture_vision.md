# Fast Domain - Architecture Vision

Fast Domain の最終的なゴールと設計思想を記述します。

---

## 🎯 プロジェクトのゴール

Fast Domain は、ドメイン駆動設計（DDD）の思想を取り入れた**モジュラーなFastAPIフレームワーク**です。開発環境で試しているサービスのドメイン部分を簡単に、最速で公開し、将来的にマイクロサービスとして独立させることを目指します。

---

## 📦 Goal 1: プラガブルなドメインコンポーネント管理

> **ステータス: 未実装のビジョン。** `src/domains/` 配下のディレクトリを検出して読み込む仕組みは
> 現状ありません。ルーターは `config.router_paths` と feature declaration
> （`config.get_router_paths()` の解決結果）からだけ読み込まれ、対象 package は
> `config.allowed_package_prefixes`（既定 `{"fast_domain."}`）の範囲内である必要があります。
> 現行の追加手順は [feature declaration guide](./feature/feature_declaration_guide.md) と
> [config_hook.md](./config_hook.md) を参照してください。

### ターゲット構造

各ドメインは独立したコンポーネントとして管理されます：

```
src/domains/{domain_name}/
├── __init__.py                     # 公開API定義（重要）
├── README.md                       # クイックリファレンス
├── models/                         # データモデル（SQLAlchemy ORM）
├── repositories/                   # データアクセス層
├── services/                       # ビジネスロジック層
└── api/                            # APIルーティング（FastAPI）
```

**複数ドメインの例**:

```
src/domains/
├── user/
│   ├── __init__.py
│   ├── models/
│   ├── repositories/
│   ├── services/
│   └── api/
├── product/
│   ├── __init__.py
│   ├── models/
│   ├── repositories/
│   ├── services/
│   └── api/
└── order/
    ├── __init__.py
    ├── models/
    ├── repositories/
    ├── services/
    └── api/
```

### 設計原則

#### 1. **簡単な追加・削除**

各ドメインコンポーネントは疎結合で、以下が容易に行えます：

- ✅ 新しいドメインの追加（ディレクトリを作成するだけ）
- ✅ 既存ドメインの削除（ディレクトリを削除するだけ）
- ✅ ドメイン間の依存を最小化

**例：新しいドメインを追加**
```bash
# 1. ディレクトリ作成
mkdir -p src/domains/notification/{models,repositories,services,api}

# 2. ルーターを定義
# src/domains/notification/api/router.py

# 3. （ビジョン）Fast Domainが自動検出して読み込む ← 未実装。現状は router_paths への登録が必要
uv run invoke server
```

#### 2. **サービスとしての独立化**

ドメインが運用可能な状態になったら、そのまま独立したマイクロサービスとして切り出せます：

**Before（モノリス）:**
```
src/domains/
├── user/
├── product/
└── order/       ← これをマイクロサービス化
```

**After（マイクロサービス）:**
```
order-service/              # 独立したプロジェクト
├── src/
│   └── order/             # 同じ構造をそのまま移行
│       ├── models/
│       ├── repositories/
│       ├── services/
│       └── api/
└── pyproject.toml
```

**移行の容易さ**:
- ディレクトリをコピーするだけ
- import文を少し調整するだけ
- ドメインロジックは一切変更不要

#### 3. **段階的な成長**

プロジェクトの成長に合わせて段階的に構造を変化させられます：

```
【開発初期】
モノリス（全ドメインを1つのプロジェクトで管理）
    ↓
【中規模】
ドメインごとに独立（境界を明確化）
    ↓
【運用段階】
マイクロサービス化（必要なドメインのみ独立）
```

---

## 🤖 Goal 2: OpenAPIスキーマの自動生成

> **ステータス:** Create / Update / Response スキーマの生成は実装済みです
> （`fast_domain.repom.BaseModelAuto`）。CRUD エンドポイントの自動生成は未実装のビジョンです。

### 目的

クライアント側（フロントエンド、モバイルアプリ）との連携を効率化するため、**基本的なCRUD操作のスキーマを自動生成**します。

### 自動生成の範囲

#### 基本的なCRUD

以下のような定型的な操作では、スキーマを手動で書く必要がありません：

```python
# models/user.py
from sqlalchemy import Column, String
from fast_domain.repom import BaseModelAuto

class User(BaseModelAuto, use_id=True):  # use_id=True で id カラムが自動追加される
    __tablename__ = "users"
    
    name = Column(String(100), nullable=False)
    email = Column(String(255), unique=True)
```

**自動生成されるスキーマ**（実装済み）:
```python
# 各メソッドを呼ぶと Column 定義から Pydantic スキーマが生成される
UserCreate = User.get_create_schema()     # POST用スキーマ
UserRead = User.get_response_schema()     # GET用スキーマ
UserUpdate = User.get_update_schema()     # PUT/PATCH用スキーマ
UserList = List[UserRead]     # リスト取得用
```

**自動生成されるエンドポイント**（未実装のビジョン）:

現状はエンドポイントを自動生成せず、手書きのルートに `create_endpoint` などの
CRUD デコレータ（[decorators/README.md](./decorators/README.md)）を付けて処理を共通化します。

```
GET    /users           # リスト取得
GET    /users/{id}      # 単体取得
POST   /users           # 作成
PUT    /users/{id}      # 更新
DELETE /users/{id}      # 削除
```

### クライアント側AI開発との連携

#### OpenAPIスキーマの活用

Fast Domainは標準でOpenAPI 3.1スキーマを生成します：

```bash
# サーバー起動
uv run invoke server

# OpenAPIドキュメント
http://localhost:8110/docs          # Swagger UI
http://localhost:8110/openapi.json  # スキーマJSON
```

#### AI開発での利用

クライアント側のAIエージェント（GitHub Copilot、Cursor AIなど）は、このスキーマを参照して：

1. **型安全なAPIクライアント生成**
   ```typescript
   // 自動生成されたTypeScriptクライアント
   const user = await api.users.get(1);  // User型
   await api.users.create({ name: "Alice", email: "..." });
   ```

2. **リクエスト/レスポンスの自動補完**
   - エンドポイント名
   - パラメータ
   - レスポンス構造

3. **エラーハンドリングの生成**
   ```typescript
   try {
     await api.users.create(userData);
   } catch (error) {
     if (error.status === 400) {
       // バリデーションエラー
     }
   }
   ```

### 手動スキーマとの併用

複雑なビジネスロジックには手動でスキーマを定義できます：

```python
# api/schemas.py
from pydantic import BaseModel, field_validator

class UserCreateWithValidation(BaseModel):
    name: str
    email: str
    
    @field_validator('email')
    @classmethod
    def validate_email(cls, v):
        # カスタムバリデーション
        ...
```

**自動生成の上書き**:
```python
# api/router.py
from .schemas import UserCreateWithValidation

@router.post("/users", response_model=UserRead)
async def create_user(user: UserCreateWithValidation):
    # カスタムスキーマを使用
    ...
```

---

## 🚀 実装ロードマップ

### Phase 1: 基本構造（完了）
- ✅ src/fast_domain パッケージ構造
- ✅ router_paths による自動ルーター検出
- ✅ CONFIG_HOOK による設定カスタマイズ

### Phase 2: ドメインコンポーネント管理（計画中）
- ⏳ src/domains/ 構造のサポート
- ⏳ ドメインごとの独立性確保
- ⏳ ドメイン間依存の管理

### Phase 3: スキーマ自動生成（一部完了）
- ✅ `fast_domain.repom.BaseModelAuto` によるスキーマ自動生成
  （`get_create_schema` / `get_update_schema` / `get_response_schema`）
- ⏳ CRUD エンドポイントの自動生成（未実装。現状は CRUD デコレータで手書きのルートを補助）
- ⏳ OpenAPI スキーマの拡張

### Phase 4: マイクロサービス移行支援（未定）
- ⏳ ドメイン抽出ツール
- ⏳ 依存関係チェッカー
- ⏳ 独立プロジェクトテンプレート生成

---

## 💡 設計思想

### 1. **開発者体験の最大化**

- 最小限の設定で即座に開発開始
- 定型的な作業は自動化
- 柔軟性を失わない拡張性

### 2. **段階的な成長**

- 小さく始めて、必要に応じて拡張
- モノリスからマイクロサービスへの自然な移行
- 既存プロジェクトへの段階的導入

### 3. **AI協働の推進**

- OpenAPIスキーマによるクライアント側AI支援
- 明確な構造でAIエージェントが理解しやすい
- 自動生成により手作業を削減

---

## 📚 関連ドキュメント

- **README.md**: プロジェクト概要
- **docs/guides/**: 実装の使い方と設計背景を統合したガイド

---

**最終更新**: 2026-09-29  
**ステータス**: Vision（実装中）
