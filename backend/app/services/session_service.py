import asyncio
import secrets
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from app.services.transfer_service import InvalidFilenameError, MAX_UPLOAD_SIZE, UploadTooLargeError

class SessionStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED =  "rejected"
    EXPIRED = "expired"
    UPLOADING = "uploading"
    COMPLETED = "completed"
    FAILED = "failed"

class SessionNotFoundError(Exception):
    pass

class InvalidSessionStateError(Exception):
    pass

class TransferRejectedError(Exception):
    pass

class TransferTimeOutError(Exception):
    pass


def validate_upload_metadata(filename: str, size_bytes: int) -> str:
    sanitized = filename.replace("\\", "/")
    sanitized = Path(sanitized).name

    if sanitized in {"", ".", ".."} or "\x00" in sanitized:
        raise InvalidFilenameError("Invalid Filename")
    
    if size_bytes < 0:
        raise ValueError("File size cannot be negative")

    if size_bytes > MAX_UPLOAD_SIZE:
        raise UploadTooLargeError("File exceeds maximum upload size")

    return sanitized


@dataclass
class UploadSession:
    session_id: str
    filename: str
    size_bytes: int
    sender_alias: str = "Unknown Peer"
    status: SessionStatus = SessionStatus.PENDING
    created_at: float = field(default_factory=time.time)
    saved_filename: str | None = None
    uploaded_bytes: int = 0
    error_message: str | None = None
    decision_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "filename": self.filename,
            "size_bytes": self.size_bytes,
            "sender_alias": self.sender_alias,
            "status": self.status.value,
            "created_at": self.created_at,
            "saved_filename": self.saved_filename,
            "uploaded_bytes": self.uploaded_bytes,
            "error_message": self.error_message,
        }


class SessionManager:
    # 2 Phase Upload Session

    def __init__(self,  approval_timeout: float = 60.0):
        self.approval_timeout = approval_timeout
        self._sessions: dict[str, UploadSession] = {}

    def create_session(
            self,
            filename: str,
            size_bytes: int,
            sender_alias: str = "Unknown Peer",
    ) -> UploadSession:
        clean_name = validate_upload_metadata(filename, size_bytes)
        session_id = secrets.token_urlsafe(18)
        session = UploadSession(
            session_id=session_id,
            filename=clean_name,
            size_bytes=size_bytes,
            sender_alias=sender_alias,
            status=SessionStatus.PENDING,
        )
        self._sessions[session_id] = session
        return session

    def get_session(self, session_id: str) -> UploadSession:
        session = self._sessions.get(session_id)
        if not session:
            raise SessionNotFoundError("Upload session not found")
        return session

    def list_pending(self) -> list[dict]:
        return[
            session.to_dict()
            for session in self._sessions.values()
            if session.status == SessionStatus.PENDING
        ]


    async def wait_for_decision(self, session_id: str) -> UploadSession:
        session = self.get_session(session_id)
        try:
            await asyncio.wait_for(
                session.decision_event.wait(), timeout=self.approval_timeout
            )
        except TimeoutError:
            session.status = SessionStatus.EXPIRED
            raise TransferTimeOutError("Receiver did not respond in time")
        return session