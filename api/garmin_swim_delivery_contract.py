"""Public preview and receipt for a direct Garmin send."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from api.backup_contract import BackupStatus
from models.swim_calendar import CalendarModel, LocalDay, Revision, SwimCalendarAssignment
from models.swim_program import Identifier


class GarminSwimRestDraft(CalendarModel):
    import_id: UUID
    revision: Revision


class GarminSwimLastRestTarget(CalendarModel):
    assignment_id: UUID
    checkpoint_id: Revision
    program_id: UUID
    program_revision: Revision
    workout_id: Identifier
    group_id: Identifier
    draft: GarminSwimRestDraft | None


class GarminSwimLastRestError(CalendarModel):
    detail: str
    code: Literal["garmin_last_rest_unspecified"]
    retryable: Literal[False]
    last_rest: GarminSwimLastRestTarget


class GarminSwimLeaf(CalendarModel):
    type: Literal["main", "rest"]
    description: str
    distance_meters: int | None = None
    duration_seconds: int | None = None
    until_lap_press: bool = False
    stroke: str | None = None
    drill: str | None = None
    equipment: str | None = None


class GarminSwimGroup(CalendarModel):
    type: Literal["repeat"]
    repetitions: int
    skip_last_rest: bool
    steps: list[GarminSwimLeaf]


class GarminSwimPreview(CalendarModel):
    preview_id: UUID
    checkpoint_id: Revision
    assignment: SwimCalendarAssignment
    expires_at: datetime
    name: str
    pool_length_meters: int
    schedule_date: LocalDay
    steps: list[GarminSwimLeaf | GarminSwimGroup]
    distance_meters: int
    fixed_rest_count: int
    fixed_rest_seconds: int
    lap_rest_count: int = 0


class GarminSwimReceipt(CalendarModel):
    preview_id: UUID
    assignment_id: UUID
    target_date: LocalDay
    status: Literal["scheduled", "workout_verified", "uploaded_unverified", "uncertain"]
    workout_id: int | None
    workout_url: str | None
    workout_verified: bool
    calendar_verified: bool
    device_verified: Literal[False]


class GarminSwimConfirmed(GarminSwimReceipt):
    backup: BackupStatus


class GarminSwimPreviousDelivery(CalendarModel):
    program_revision: Revision
    name: str


class GarminSwimRead(CalendarModel):
    enabled: bool
    receipt: GarminSwimReceipt | None
    previous_delivery: GarminSwimPreviousDelivery | None
    verification_target_date: LocalDay | None


class GarminSwimDateVerification(CalendarModel):
    status: Literal["confirmed", "original", "unconfirmed", "unavailable", "stale"]
