"""Secure media serving routes for public/blurred thumbnails and private originals."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import RedirectResponse

from app.api.deps import get_repos, get_settings_dep, require_owner_item
from app.config import Settings
from app.models.item import ItemRecord
from app.repositories.base import RepositoryBundle

router = APIRouter(prefix="/api/media", tags=["media"])


@router.get("/{item_id}/public")
def get_public_image(
    item_id: str,
    repos: Annotated[RepositoryBundle, Depends(get_repos)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> Response:
    """Serve the compressed public (or blurred ID-card) image for an item."""
    item = repos.items.get(item_id)
    if item is None or not item.public_image_key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Public image not found.")

    signed = repos.media.get_signed_url(
        item.public_image_key, ttl_seconds=settings.signed_url_ttl_seconds
    )
    if signed:
        return RedirectResponse(url=signed, status_code=status.HTTP_307_TEMPORARY_REDIRECT)

    data = repos.media.get_bytes(item.public_image_key)
    if data is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Public image missing.")
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=300"},
    )


@router.get("/{item_id}/original")
def get_original_image(
    item: Annotated[ItemRecord, Depends(require_owner_item)],
    repos: Annotated[RepositoryBundle, Depends(get_repos)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> Response:
    """Serve the unblurred private original image strictly to the token holder."""
    if not item.original_image_key:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Original image not found."
        )

    signed = repos.media.get_signed_url(
        item.original_image_key, ttl_seconds=settings.signed_url_ttl_seconds
    )
    if signed:
        return RedirectResponse(url=signed, status_code=status.HTTP_307_TEMPORARY_REDIRECT)

    data = repos.media.get_bytes(item.original_image_key)
    if data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Original image missing."
        )
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, no-store"},
    )
