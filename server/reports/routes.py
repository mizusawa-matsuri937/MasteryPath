from typing import Annotated

from fastapi import APIRouter, Query, Response

from server.context import ApiError, Current
from server.inputs import Input, ObjectId

from . import advice, statistics
from .windows import Window, scopes

router = APIRouter(prefix="/reports")


class Selection(Input):
    scopeId: ObjectId
    start: str
    end: str

    def span(self, session: Current) -> Window:
        return Window.dates(self.start, self.end, session.services.clock())


QuerySelection = Annotated[Selection, Query()]


@router.get("/scopes")
def available(session: Current):
    with session.transaction() as (db, learner):
        return scopes(db, learner, session.services.clock())


@router.get("/personal")
def personal(query: QuerySelection, session: Current):
    with session.transaction() as (db, learner):
        return statistics.personal(db, learner, query.scopeId, query.span(session))


@router.get("/classroom")
def classroom(query: QuerySelection, session: Current):
    with session.transaction() as (db, learner):
        return statistics.classroom(db, learner, query.scopeId, query.span(session))


@router.post("/personal/advice")
def learner_advice(query: Selection, session: Current):
    return advice.advise(
        session, query.scopeId, query.span(session), statistics.personal, classroom=False
    )


@router.post("/classroom/advice")
def instructor_advice(query: Selection, session: Current):
    return advice.advise(
        session, query.scopeId, query.span(session), statistics.classroom, classroom=True
    )


@router.get("/personal.pdf")
def download(query: QuerySelection, session: Current):
    from .pdf import render_personal

    span = query.span(session)
    with session.transaction() as (db, learner):
        report = statistics.personal(db, learner, query.scopeId, span)
    data = render_personal(report)
    with session.transaction() as (db, learner):
        if statistics.personal(db, learner, query.scopeId, span) != report:
            raise ApiError(409, "REPORT_CHANGED", "报告内容已变化，请重新查询。")
    filename = f"masterypath-{report['start']}-{report['end']}.pdf"
    return Response(
        data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
