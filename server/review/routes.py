from fastapi import APIRouter
from pydantic import Field

from server.assessment.submission import practice
from server.context import Current
from server.inputs import Input

from . import schedule

router = APIRouter()


class Reschedule(Input):
    dueAt: str = Field(max_length=64)


@router.get("/reviews")
def reviews(session: Current):
    with session.transaction() as (db, learner):
        return {"items": schedule.due(db, learner, session.services.clock())}


@router.post("/reviews/{round_id}/practice", status_code=201)
def review_card(round_id: str, session: Current):
    with session.transaction(write=True) as (db, learner):
        return practice(db, learner, round_id, session.services.clock())


@router.post("/reviews/{round_id}/reschedule")
def review_reschedule(round_id: str, data: Reschedule, session: Current):
    with session.transaction(write=True) as (db, learner):
        return schedule.reschedule(
            db, learner, round_id, schedule.parse_instant(data.dueAt), session.services.clock()
        )
