"""Shared route dependencies, path param patterns, and error response metadata."""
from fastapi import Depends
from fastapi import Path as PathParam

from ttsapi import library
from ttsapi.models import ErrorResponse

AudioId = PathParam(..., pattern=r"^[0-9A-Za-z-]+$")
WorkId = PathParam(..., pattern=r"^w-[0-9a-f]+$")
BlindId = PathParam(..., pattern=r"^b-[0-9a-f]+$")
ERRORS = {code: {"model": ErrorResponse} for code in (400, 403, 404, 409, 500, 503)}


def owned():
    """会写资料库的请求在入口判归属（在改内存、入队之前）：未选资料库 409 library_not_selected，
    不是本机管理 409 library_not_owned。"""
    library.current().check_owner()


OWNED = [Depends(owned)]
