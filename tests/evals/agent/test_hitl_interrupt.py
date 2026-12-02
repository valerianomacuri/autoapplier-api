"""HITL determinista: el run termina en `interrupt`; approve crea el job, reject no."""

from evals.common import load_jsonl
from sqlalchemy import text

JD = next(jd for jd in load_jsonl("job_descriptions.jsonl") if jd["id"] == "jd-01")
PROMPT = f"Guarda esta posición, todavía no quiero escribir el email:\n\n{JD['text']}"


async def _job_count(harness) -> int:
    async with harness.app.state.sessionmaker() as session:
        result = await session.execute(
            text("SELECT count(*) FROM job_postings WHERE user_id = :u"),
            {"u": harness.user.id},
        )
        return result.scalar_one()


async def test_hitl_interrupt_pauses_before_saving(harness):
    before = await _job_count(harness)
    run = await harness.send(PROMPT)

    assert run.interrupt is not None
    assert run.interrupt["type"] == "confirm_save_job"
    assert run.interrupt["job"]["company"]
    assert await _job_count(harness) == before  # pausar no guarda nada


async def test_hitl_approve_creates_job(harness):
    before = await _job_count(harness)
    run = await harness.send(PROMPT)
    assert run.interrupt
    assert run.interrupt["type"] == "confirm_save_job"

    done = await harness.resume(run, "approve")

    assert done.interrupt is None
    assert done.state.get("saved_job_id")
    assert await _job_count(harness) == before + 1


async def test_hitl_reject_does_not_create_job(harness):
    before = await _job_count(harness)
    run = await harness.send(PROMPT)
    assert run.interrupt
    assert run.interrupt["type"] == "confirm_save_job"

    done = await harness.resume(run, "reject")

    assert done.interrupt is None
    assert not done.state.get("saved_job_id")
    assert done.state.get("job_decision") == "rejected"
    assert await _job_count(harness) == before
