from fastapi import APIRouter

from app.api import actors, auth, favorites, files, health, libraries, media, playback, scan, settings, tasks, library_tools

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router, tags=["health"])
api_router.include_router(auth.router)
api_router.include_router(files.router, prefix="/files", tags=["files"])
api_router.include_router(libraries.router, prefix="/libraries", tags=["libraries"])
api_router.include_router(library_tools.router, prefix="/libraries", tags=["libraries"])
api_router.include_router(media.router, prefix="/media", tags=["media"])
api_router.include_router(actors.router)
api_router.include_router(favorites.router)
api_router.include_router(playback.router, tags=["playback"])
api_router.include_router(scan.router, tags=["scan"])
api_router.include_router(tasks.router, tags=["tasks"])
api_router.include_router(settings.router, prefix="/settings", tags=["settings"])
