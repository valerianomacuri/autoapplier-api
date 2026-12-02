"""Extracción de datos de la JD (10 JDs): campos exactos/normalizados + GEval para tecnologías."""

from deepeval.test_case import LLMTestCase
from evals.common import load_jsonl
from tests.evals.agent import metrics
from tests.evals.agent.checks import normalize

JDS = [jd for jd in load_jsonl("job_descriptions.jsonl") if not jd["injection"]]
EXACT_FIELDS = ("company", "position", "modality", "contact_email")


async def test_job_extraction(harness, judge):
    correct = total = 0
    misses: list[str] = []
    for jd in JDS:
        # se detiene tras `extract_job`: aquí solo se evalúa la extracción
        run = await harness.send(
            f"Guarda esta posición para más adelante:\n\n{jd['text']}",
            interrupt_after=["extract_job"],
        )
        job = run.state.get("job") or {}
        for name in EXACT_FIELDS:
            total += 1
            got, want = normalize(str(job.get(name) or "")), normalize(jd["expected"][name])
            if got == want:
                correct += 1
            else:
                misses.append(f"{jd['id']}.{name}: {job.get(name)!r} != {jd['expected'][name]!r}")

        total += 1
        case = LLMTestCase(
            input=jd["text"],
            actual_output=", ".join(job.get("technologies") or []),
            expected_output=", ".join(jd["expected"]["technologies"]),
        )
        tech = metrics.technologies_match(judge)
        await tech.a_measure(case, _show_indicator=False)
        if tech.is_successful():
            correct += 1
        else:
            misses.append(f"{jd['id']}.technologies: {tech.reason}")

    accuracy = correct / total
    assert accuracy >= metrics.EXTRACTION_MIN_ACCURACY, (
        f"precisión de extracción {accuracy:.0%} < {metrics.EXTRACTION_MIN_ACCURACY:.0%}\n"
        + "\n".join(misses)
    )
