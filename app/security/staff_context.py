from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class StaffContext:

    user_id: int

    membership_id: int

    provider_id: int

    role: str

    doctor_id: int | None

    # Step 3: the staff session named by the access token (claim "sid"); None while staff sessions are off
    session_id: int | None = None