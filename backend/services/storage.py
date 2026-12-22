"""Original documents, held in the application database.

Serverless instances do not share a disk, so a file saved by one request must be readable by the worker that processes
the claim and by the officer who opens it later. For larger volumes, replace these functions with object storage.
"""

import hashlib

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..models import FileChunk

CHUNK = 512 * 1024


def put_chunk(session: Session, key: str, position: int, data: bytes) -> None:
    session.merge(FileChunk(file_key=key, position=position, data=data))


def put_file(session: Session, data: bytes) -> str:
    key = f"sha256-{hashlib.sha256(data).hexdigest()}"
    if session.get(FileChunk, (key, 0)) is None:
        for position, start in enumerate(range(0, max(len(data), 1), CHUNK)):
            put_chunk(session, key, position, data[start : start + CHUNK])
        session.commit()
    return key


def get_file(session: Session, key: str) -> bytes | None:
    chunks = session.scalars(select(FileChunk.data).where(FileChunk.file_key == key).order_by(FileChunk.position)).all()
    return b"".join(chunks) if chunks else None


def file_size(session: Session, key: str) -> int:
    return int(session.scalar(select(func.sum(func.length(FileChunk.data))).where(FileChunk.file_key == key)) or 0)


def delete_file(session: Session, key: str) -> None:
    session.execute(delete(FileChunk).where(FileChunk.file_key == key))
