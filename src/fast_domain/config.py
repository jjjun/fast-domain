from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, List, Set

try:
    from _.ConfigHook import get_config_from_hook, Config
except ImportError:
    from fast_domain.config_hook import get_config_from_hook, Config


@dataclass
class FastDomainConfig(Config):
    package_name: str = field(default="fast_domain", init=False)

    # ルーティング定義ファイルを配置するディレクトリパス（Pythonパッケージ名）
    # 例: 'src.routes', 'src.api', ['src.routes', 'myapp.api']
    # 指定されたパッケージ配下の .py ファイルから router を自動的に読み込む
    router_paths: str | list[str] | None = field(default=None)

    # モデル自動インポート設定
    _model_locations: Optional[List[str]] = field(default=None, init=False, repr=False)
    _model_excluded_dirs: Optional[Set[str]] = field(default=None, init=False, repr=False)
    _allowed_package_prefixes: Set[str] = field(default_factory=lambda: {'fast_domain.'}, init=False, repr=False)
    _model_import_strict: bool = field(default=False, init=False, repr=False)

    _server_port: int = field(default=8110)

    _upload_path: str = field(default=None, init=False, repr=False)
    _upload_ani_video_path: str = field(default=None, init=False, repr=False)
    _upload_ani_wiki_path: str = field(default=None, init=False, repr=False)
    _upload_general_path: str = field(default=None, init=False, repr=False)

    def init(self) -> None:
        super().init()
        if self.auto_create_dirs:
            self._ensure_path_exists([
                self.upload_path,
                self.upload_ani_video_path,
                self.upload_ani_wiki_path,
                self.upload_general_path,
            ])

    @property
    def server_port(self) -> Optional[str]:
        """サーバーポート"""
        return self._get_or_default(
            '_server_port',
            str(self._server_port) if self._server_port else None,
        )

    @server_port.setter
    def server_port(self, value: Optional[int]):
        try:
            candidate = int(value)
        except (TypeError, ValueError) as exc:  # pragma: no cover - defensive branch
            raise ValueError("Server port must be an integer") from exc

        if not (0 < candidate < 65536):
            raise ValueError("Server port must be between 1 and 65535")

        self._server_port = value

    @property
    def upload_path(self) -> Optional[str]:
        """アップロードファイルの保存先ディレクトリ"""
        return self._get_or_default(
            '_upload_path',
            str(Path(self.data_path) / "uploads") if self.data_path else None,
        )

    @upload_path.setter
    def upload_path(self, value: Optional[str]):
        self._upload_path = value

    @property
    def upload_ani_video_path(self) -> Optional[str]:
        """アニメ動画アップロードファイルの保存先ディレクトリ"""
        return self._get_or_default(
            '_upload_ani_video_path',
            str(Path(self.upload_path) / "ani_video") if self.upload_path else None,
        )

    @upload_ani_video_path.setter
    def upload_ani_video_path(self, value: Optional[str]):
        self._upload_ani_video_path = value

    @property
    def upload_ani_wiki_path(self) -> Optional[str]:
        """アニメWikiアップロードファイルの保存先ディレクトリ"""
        return self._get_or_default(
            '_upload_ani_wiki_path',
            str(Path(self.upload_path) / "ani_wiki") if self.upload_path else None,
        )

    @upload_ani_wiki_path.setter
    def upload_ani_wiki_path(self, value: Optional[str]):
        self._upload_ani_wiki_path = value

    @property
    def upload_general_path(self) -> Optional[str]:
        """一般アップロードファイルの保存先ディレクトリ"""
        return self._get_or_default(
            '_upload_general_path',
            str(Path(self.upload_path) / "general") if self.upload_path else None,
        )

    @upload_general_path.setter
    def upload_general_path(self, value: Optional[str]):
        self._upload_general_path = value

    @property
    def model_locations(self) -> Optional[List[str]]:
        """モデルをインポートするパッケージ名のリスト"""
        return self._model_locations

    @model_locations.setter
    def model_locations(self, value: Optional[List[str]]):
        self._model_locations = value

    @property
    def model_excluded_dirs(self) -> Optional[Set[str]]:
        """モデル検索時に除外するディレクトリ名のセット"""
        return self._model_excluded_dirs

    @model_excluded_dirs.setter
    def model_excluded_dirs(self, value: Optional[Set[str]]):
        self._model_excluded_dirs = value

    @property
    def allowed_package_prefixes(self) -> Set[str]:
        """インポートを許可するパッケージのプレフィックスのセット（セキュリティ対策）"""
        return self._allowed_package_prefixes

    @allowed_package_prefixes.setter
    def allowed_package_prefixes(self, value: Set[str]):
        self._allowed_package_prefixes = value

    @property
    def model_import_strict(self) -> bool:
        """モデルインポート失敗時に例外を送出するか（デフォルト: False = 警告のみ）"""
        return self._model_import_strict

    @model_import_strict.setter
    def model_import_strict(self, value: bool):
        self._model_import_strict = value

    def get_router_paths(self) -> list[str]:
        """設定されているすべてのルーターパスをリストで取得

        Returns:
            ルーターパス（Pythonパッケージ名）のリスト
        """
        if not self.router_paths:
            return []

        if isinstance(self.router_paths, str):
            if ',' in self.router_paths:
                return [s.strip() for s in self.router_paths.split(',') if s.strip()]
            return [self.router_paths]
        return list(self.router_paths)

    def add_router_path(self, path: str) -> None:
        """ルーターパスを追加

        Args:
            path: 追加するルーターパス（Pythonパッケージ名、例: 'src.routes'）

        Example:
            config.add_router_path('src.routes')
            config.add_router_path('myapp.api')
        """
        if not self.router_paths:
            self.router_paths = [path]
            return

        if isinstance(self.router_paths, str):
            if ',' in self.router_paths:
                self.router_paths = [s.strip() for s in self.router_paths.split(',')]
            else:
                self.router_paths = [self.router_paths]

        if path not in self.router_paths:
            self.router_paths.append(path)


config = FastDomainConfig()

config.root_path = str(Path(__file__).parent.parent.parent)

# hook
config = get_config_from_hook(config)

config.init()

# モデルをロード(ルーター読み込み前に必要)
# repom の utility.load_models を使用
try:
    from repom.utility import load_models
    load_models()
except ImportError:
    # repom がインストールされていない場合は何もしない
    pass
