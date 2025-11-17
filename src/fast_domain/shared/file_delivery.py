"""Shared router that delivers files stored under the uploads directory."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from fast_domain.file_upload_service import FileUploadConfig

router = APIRouter()


@router.get("/files/{file_path:path}")
async def serve_uploaded_file(file_path: str) -> FileResponse:
    """
    Serve uploaded files located under the configured uploads directory.

    storage_path は uploads/ プレフィックスを含まないため、
    直接 BASE_UPLOAD_DIR と結合して配信する。
    """
    # パストラバーサル対策
    safe_path = file_path.replace("..", "").lstrip("/").replace("\\", "/")

    # storage_path は既に uploads/ を含まないため、直接結合
    full_path = FileUploadConfig.BASE_UPLOAD_DIR / safe_path

    # セキュリティチェック: BASE_UPLOAD_DIR 配下であることを確認
    try:
        full_path.resolve().relative_to(FileUploadConfig.BASE_UPLOAD_DIR.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Access denied") from exc

    if not full_path.exists() or not full_path.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    # キャッシュ制御ヘッダーを設定（CORS環境でのキャッシュ問題を回避）
    headers = {
        "Cache-Control": "public, max-age=3600",  # 1時間キャッシュ（必要に応じて調整）
        "Vary": "Origin",  # Origin ヘッダーによってレスポンスが変わることを示す
    }

    return FileResponse(full_path, headers=headers)


__all__ = ["router", "serve_uploaded_file"]
