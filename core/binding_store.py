"""User bindings and atomic JSON persistence for the local stores."""

import asyncio
import json
import os
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from .models import PlayerBinding, Region


def _read_json(path: Path) -> dict[str, Any]:
    """Treat missing or malformed data as empty, not filesystem errors."""
    try:
        with path.open(encoding="utf-8-sig") as stream:
            data = json.load(stream)
    except (FileNotFoundError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name: str | None = None
    try:
        with NamedTemporaryFile(
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            mode="w",
            encoding="utf-8",
            delete=False,
        ) as stream:
            temp_name = stream.name
            json.dump(data, stream, ensure_ascii=False, default=asdict, allow_nan=False)
            stream.flush()
        os.replace(temp_name, path)
    finally:
        if temp_name is not None:
            Path(temp_name).unlink(missing_ok=True)


async def _save_json(path: Path, data: object) -> None:
    # A cancelled caller must not release the store lock while a worker can
    # still overwrite a later commit.
    write = asyncio.create_task(asyncio.to_thread(_write_json, path, data))
    try:
        await asyncio.shield(write)
    except asyncio.CancelledError:
        await write
        raise


def _read_bindings(path: Path) -> dict[str, PlayerBinding]:
    bindings: dict[str, PlayerBinding] = {}
    for user_id, row in _read_json(path).items():
        if not isinstance(row, dict) or row.get("user_id") != user_id:
            continue
        if type(row.get("account_id")) is not int:
            continue
        nickname = row.get("nickname")
        bound_at = row.get("bound_at")
        if not isinstance(nickname, str) or not isinstance(bound_at, str):
            continue
        try:
            region = Region(row.get("region"))
        except ValueError:
            continue
        bindings[user_id] = PlayerBinding(
            user_id=user_id,
            region=region,
            account_id=row["account_id"],
            nickname=nickname,
            bound_at=bound_at,
        )
    return bindings


class BindingStore:
    """Serialize read-modify-write operations for one binding file."""

    def __init__(self, file_path: Path) -> None:
        self._path = file_path
        self._lock = asyncio.Lock()
        self._bindings: dict[str, PlayerBinding] | None = None

    async def load(self) -> None:
        async with self._lock:
            self._bindings = await asyncio.to_thread(_read_bindings, self._path)

    async def _current(self) -> dict[str, PlayerBinding]:
        if self._bindings is None:
            self._bindings = await asyncio.to_thread(_read_bindings, self._path)
        return self._bindings

    async def _commit(self, updated: dict[str, PlayerBinding]) -> None:
        # Reload from disk on the next operation if the save is interrupted.
        self._bindings = None
        await _save_json(self._path, updated)
        self._bindings = updated

    async def get(self, user_id: str) -> PlayerBinding | None:
        async with self._lock:
            bindings = await self._current()
            return bindings.get(user_id)

    async def set(self, binding: PlayerBinding) -> None:
        async with self._lock:
            bindings = await self._current()
            await self._commit({**bindings, binding.user_id: binding})

    async def remove(self, user_id: str) -> bool:
        async with self._lock:
            bindings = await self._current()
            if user_id not in bindings:
                return False
            updated = bindings.copy()
            del updated[user_id]
            await self._commit(updated)
            return True
