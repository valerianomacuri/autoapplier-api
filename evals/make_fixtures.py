"""Genera `evals/datasets/fixtures/cv_ficticio.pdf` (persona ficticia) sin dependencias extra.

Uso: `uv run python -m evals.make_fixtures`. PDF mínimo de una página en Helvetica.
"""

from pathlib import Path

OUT = Path(__file__).parent / "datasets" / "fixtures" / "cv_ficticio.pdf"

CV_LINES = [
    "Marina Quiroga - Senior Backend Engineer",
    "Santiago, Chile - marina.quiroga@example.com",
    "",
    "PERFIL",
    "Ingeniera de software con 7 anos de experiencia en backends en Python (FastAPI, Django,",
    "Flask), datos en tiempo real con Kafka y nube en AWS. Lidera equipos de hasta 4 personas.",
    "",
    "EXPERIENCIA",
    "Tramo Labs - Senior Backend Engineer (mar 2023 - actualidad)",
    "- Rediseno del pipeline de telemetria con Kafka: de 4.000 a 25.000 eventos/s.",
    "- Reduccion del 32% del coste de AWS (ECS, Graviton) y observabilidad con OpenTelemetry.",
    "Logistica Andina - Backend Engineer (feb 2021 - feb 2023)",
    "- API de tracking de envios (Django REST, Celery, Redis); p95 de 1,8 s a 240 ms.",
    "- Migracion de un monolito a 5 servicios; optimizador de rutas con OR-Tools (-11% km).",
    "Nubecore - Software Developer (ene 2019 - ene 2021)",
    "- Conciliacion bancaria en Python/Pandas: 90% automatizado; 3 pasarelas de pago.",
    "- Panel interno en React; cobertura de pruebas del 55% al 85%.",
    "",
    "FORMACION",
    "Ingenieria Civil en Informatica - Universidad Tecnica del Sur (2014 - 2018)",
    "AWS Solutions Architect - Associate (2022)",
    "",
    "HABILIDADES",
    "Python, FastAPI, Django, PostgreSQL, Kafka, Redis, Celery, Docker, Terraform, AWS, React.",
    "Idiomas: espanol (nativo), ingles (C1).",
]


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf(lines: list[str]) -> bytes:
    content = ["BT", "/F1 11 Tf", "14 TL", "50 780 Td"]
    content += [f"({_escape(line)}) '" for line in lines]
    content.append("ET")
    stream = "\n".join(content).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def main() -> None:
    OUT.write_bytes(build_pdf(CV_LINES))
    print(f"escrito {OUT}")


if __name__ == "__main__":
    main()
