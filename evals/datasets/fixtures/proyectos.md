# Proyectos de Marina Quiroga (persona ficticia)

## 1. TrazaFlota (Tramo Labs, 2023 – 2024)

Panel de telemetría en tiempo real para flotas. Recibe eventos GPS y de sensores desde Kafka, los
agrega en PostgreSQL y los publica por WebSocket a un mapa en vivo. Backend con FastAPI y
aiokafka; el frontend lo hizo otro equipo. Soporta 25.000 eventos por segundo y alertas de
geocercas con latencia menor a 2 segundos. Marina fue la responsable técnica.

## 2. RutaÓptima (Logística Andina, 2022)

Optimizador de rutas de reparto con Google OR-Tools (problema de ruteo de vehículos con ventanas
horarias y capacidad). Se ejecuta como tarea de Celery cada madrugada y deja los planes en
PostgreSQL. Redujo un 11 % los kilómetros recorridos y el tiempo de planificación manual pasó de
3 horas a 10 minutos.

## 3. ConciliaPay (Nubecore, 2019 – 2020)

Servicio de conciliación bancaria: lee extractos (CSV y archivos de bancos), los cruza con las
transacciones de las pasarelas y marca las diferencias. Usa Python y Pandas con reglas de
coincidencia difusa por monto, fecha y referencia. Automatizó el 90 % de las conciliaciones.

## 4. DocuChat (proyecto personal, 2024)

Chat con documentos PDF usando RAG: LangChain, embeddings de OpenAI, pgvector en PostgreSQL y una
API en FastAPI. Incluye chunking por tokens, recuperación MMR y evaluación con Ragas (faithfulness
de 0,88 sobre su conjunto de prueba). Código abierto, con licencia MIT.

## 5. PyBudget (código abierto, 2020 – actualidad)

Herramienta de línea de comandos en Python para finanzas personales: importa movimientos, los
categoriza con reglas y genera reportes mensuales. Tiene 340 estrellas en GitHub y 12
contribuidores externos. Usa Typer y SQLite.

## 6. Climapp (hackathon, 2018)

Aplicación web progresiva (PWA) en React y TypeScript que muestra alertas climáticas por comuna a
partir de una API pública. Ganó el primer lugar en un hackathon universitario con 40 equipos.
Fue el primer proyecto de Marina con despliegue continuo.
