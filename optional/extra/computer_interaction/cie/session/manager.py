"""Session manager (spec part 2.7).

Logical sessions only: CIE does not create virtual desktops. Physical desktop
access is coordinated through the ResourceLockManager, not through sessions.
"""

from __future__ import annotations

import threading
import time
from typing import Optional

from ..errors import CIEError
from ..contracts import CIESession, SessionState, new_id


class SessionNotFoundError(CIEError):
    code = "SESSION_NOT_FOUND"


class SessionManager:
    def __init__(self) -> None:
        self._sessions: dict[str, CIESession] = {}
        self._lock = threading.RLock()

    def create(self, creator: str, goal: str = "", metadata: Optional[dict] = None) -> CIESession:
        session = CIESession(
            session_id=new_id("ses"),
            creator=creator,
            goal=goal,
            state=SessionState.ACTIVE,
            metadata=metadata or {},
        )
        with self._lock:
            self._sessions[session.session_id] = session
        return session

    def get(self, session_id: str) -> CIESession:
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None:
            raise SessionNotFoundError(f"Unknown session: {session_id}")
        return session

    def list(self, state: Optional[SessionState] = None) -> list[CIESession]:
        with self._lock:
            sessions = list(self._sessions.values())
        if state is not None:
            sessions = [s for s in sessions if s.state is state]
        return sessions

    def set_state(self, session_id: str, state: SessionState) -> CIESession:
        session = self.get(session_id)
        with self._lock:
            session.state = state
            session.touch()
        return session

    def pause(self, session_id: str) -> CIESession:
        return self.set_state(session_id, SessionState.PAUSED)

    def resume(self, session_id: str) -> CIESession:
        return self.set_state(session_id, SessionState.ACTIVE)

    def close(self, session_id: str, state: SessionState = SessionState.COMPLETED) -> CIESession:
        return self.set_state(session_id, state)

    def record_action(self, session_id: str, result) -> None:
        try:
            session = self.get(session_id)
        except SessionNotFoundError:
            return
        with self._lock:
            session.action_history.append(result)
            session.touch()