"""開発支援タスク"""
from invoke import task
from repom.scripts.list_models import list_models as _list_models_impl
from repom.scripts.debug_repository_queries import debug_repository_queries
from repom.scripts.repom_info import display_config as _display_repom_info
from fast_domain.scripts.fast_domain_info import display_config as _display_fast_domain_info
from typing import Type, Optional
from repom import BaseRepository
import importlib


def _exec_list_models():
    """読み込まれるモデル一覧の確認（実装部分）"""
    _list_models_impl()


@task
def list_models(c):
    """読み込まれるモデル一覧の確認"""
    _exec_list_models()


def _exec_repom_info():
    """repom 設定情報の表示（実装部分）"""
    _display_repom_info()


def _exec_fast_domain_info():
    """fast-domain 設定情報の表示（実装部分）"""
    _display_fast_domain_info()


@task
def repom_info(c):
    """repom 設定情報を表示"""
    _exec_repom_info()


@task
def fast_domain_info(c):
    """fast-domain 設定情報を表示"""
    _exec_fast_domain_info()


def _import_repository_class(fqcn: str) -> Type[BaseRepository]:
    """完全修飾クラス名からリポジトリクラスをインポート

    Args:
        fqcn: 完全修飾クラス名 (例: "fast_domain.invoke.repository.TaskLogRepository")

    Returns:
        Type[BaseRepository]: リポジトリクラス

    Raises:
        ValueError: インポートに失敗した場合
    """
    try:
        module_path, class_name = fqcn.rsplit('.', 1)
        module = importlib.import_module(module_path)
        repo_class = getattr(module, class_name)

        # BaseRepository のサブクラスか確認
        if not issubclass(repo_class, BaseRepository):
            raise ValueError(f"{class_name} is not a subclass of BaseRepository")

        return repo_class
    except (ValueError, AttributeError, ImportError) as e:
        raise ValueError(f"Failed to import repository class '{fqcn}': {e}")


def _exec_debug_repository(repo_class: Optional[Type[BaseRepository]]):
    """リポジトリのパフォーマンスを調査（実装部分）"""
    if repo_class is None:
        print()
        print("=" * 70)
        print("⚠️  使い方ガイド")
        print("=" * 70)
        print()
        print("--repo パラメータでリポジトリを指定してください:")
        print()
        print("   poetry run invoke dev.debug-repository \\")
        print('     --repo="fast_domain.invoke.repository.TaskLogRepository"')
        print()
        print("=" * 70)
        return

    debug_repository_queries(repo_class)


@task
def debug_repository(c, repo=None):
    """リポジトリのパフォーマンスを調査（find/to_dict のクエリログ表示）

    Args:
        repo: 完全修飾クラス名 (例: "fast_domain.invoke.repository.TaskLogRepository")
    """
    if repo:
        try:
            repo_class = _import_repository_class(repo)
            print(f"✅ Repository loaded: {repo}")
            print()
        except ValueError as e:
            print(f"❌ Error: {e}")
            print()
            print("例:")
            print('  poetry run invoke dev.debug-repository --repo="fast_domain.invoke.repository.TaskLogRepository"')
            return
    else:
        repo_class = None

    _exec_debug_repository(repo_class)
