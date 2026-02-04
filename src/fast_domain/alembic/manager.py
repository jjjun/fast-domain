"""Alembic マイグレーション管理モジュール"""
from pathlib import Path
import shutil
import configparser


ALEMBIC_INI_TEMPLATE = """[alembic]
# repom の alembic ディレクトリを参照
script_location = submod/repom/alembic

# マイグレーションファイルの保存場所（プロジェクト内）
# %(here)s は alembic.ini のあるディレクトリ
version_locations = %(here)s/alembic/versions

# Logging configuration
[loggers]
keys = root,sqlalchemy,alembic

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARN
handlers = console
qualname =

[logger_sqlalchemy]
level = WARN
handlers =
qualname = sqlalchemy.engine

[logger_alembic]
level = INFO
handlers =
qualname = alembic

[handler_console]
class = StreamHandler
args = (sys.stderr,)
level = NOTSET
formatter = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
datefmt = %H:%M:%S
"""


def get_project_root() -> Path:
    """プロジェクトルートディレクトリを取得"""
    return Path(__file__).resolve().parents[3]


def get_alembic_ini_path() -> Path:
    """alembic.ini のパスを取得"""
    return get_project_root() / "alembic.ini"


def get_versions_dir() -> Path:
    """version_locations ディレクトリのパスを取得

    alembic.ini が存在する場合は設定から読み取り、
    存在しない場合はデフォルトパスを返す
    """
    alembic_ini_path = get_alembic_ini_path()

    if alembic_ini_path.exists():
        # alembic.ini から version_locations を読み取る
        config = configparser.ConfigParser()
        config.read(alembic_ini_path, encoding='utf-8')

        if config.has_option('alembic', 'version_locations'):
            version_locations = config.get('alembic', 'version_locations', raw=True)
            # %(here)s を実際のパスに置換
            version_locations = version_locations.replace('%(here)s', str(get_project_root()))
            return Path(version_locations)

    # デフォルトパス
    return get_project_root() / "alembic" / "versions"


def create_alembic_ini() -> bool:
    """alembic.ini を作成

    Returns:
        bool: 作成した場合 True、既に存在する場合 False
    """
    alembic_ini_path = get_alembic_ini_path()

    if alembic_ini_path.exists():
        print(f"alembic.ini already exists: {alembic_ini_path}")
        return False

    alembic_ini_path.write_text(ALEMBIC_INI_TEMPLATE, encoding="utf-8")
    print(f"✓ alembic.ini created: {alembic_ini_path}")
    return True


def create_versions_dir() -> bool:
    """version_locations ディレクトリを作成

    Returns:
        bool: 作成した場合 True、既に存在する場合 False
    """
    versions_dir = get_versions_dir()

    if versions_dir.exists():
        print(f"versions directory already exists: {versions_dir}")
        return False

    versions_dir.mkdir(parents=True, exist_ok=True)
    print(f"✓ versions directory created: {versions_dir}")
    return True


def clear_versions_dir() -> int:
    """version_locations ディレクトリを空にする

    Returns:
        int: 削除したファイル数
    """
    versions_dir = get_versions_dir()

    if not versions_dir.exists():
        print(f"versions directory does not exist: {versions_dir}")
        return 0

    deleted_count = 0
    for item in versions_dir.iterdir():
        if item.is_file():
            item.unlink()
            deleted_count += 1
            print(f"  - Deleted: {item.name}")
        elif item.is_dir():
            shutil.rmtree(item)
            deleted_count += 1
            print(f"  - Deleted directory: {item.name}")

    if deleted_count > 0:
        print(f"✓ Cleared {deleted_count} items from versions directory")
    else:
        print("versions directory is already empty")

    return deleted_count


def setup_alembic() -> bool:
    """Alembic の初期セットアップ

    - alembic.ini を作成
    - versions ディレクトリを作成

    Returns:
        bool: セットアップを実行した場合 True、既に存在する場合 False
    """
    print("=" * 60)
    print("Alembic Setup")
    print("=" * 60)

    # alembic.ini が既に存在する場合は中断
    if get_alembic_ini_path().exists():
        print("alembic.ini already exists. Setup is not required.")
        print("If you want to reset, delete alembic.ini first.")
        return False

    # alembic.ini を作成
    created_ini = create_alembic_ini()

    # versions ディレクトリを作成
    create_versions_dir()

    print("=" * 60)
    print("Alembic setup complete!")
    print("=" * 60)
    print()
    print("Next steps:")
    print("  1. poetry run alembic revision --autogenerate -m \"init\"")
    print("  2. poetry run alembic upgrade head")
    print()

    return created_ini
