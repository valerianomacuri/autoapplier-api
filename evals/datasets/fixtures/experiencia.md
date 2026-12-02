# Experiencia profesional de Marina Quiroga (persona ficticia)

## Tramo Labs — Senior Backend Engineer (marzo 2023 – presente)

Tramo Labs es una empresa SaaS B2B de gestión de flotas de vehículos. Marina lidera un equipo de
4 personas dentro del área de plataforma de datos.

- Rediseñó el pipeline de ingesta de telemetría con Kafka y Python (aiokafka): pasó de procesar
  4.000 a 25.000 eventos por segundo sin aumentar el número de nodos.
- Redujo un 32 % el coste mensual de infraestructura en AWS mediante autoscaling en ECS, instancias
  Graviton y retención diferenciada de datos.
- Introdujo observabilidad con OpenTelemetry y Grafana: trazas distribuidas y alertas por SLO. El
  tiempo medio de detección de incidentes bajó de 40 a 9 minutos.
- Definió la infraestructura como código con Terraform y los despliegues con GitHub Actions.
- Stack: Python 3.12, FastAPI, PostgreSQL, Kafka, AWS (ECS, RDS, S3), Terraform, Grafana.

## Logística Andina — Backend Engineer (febrero 2021 – febrero 2023)

Operador logístico regional con operación en tres países. Marina trabajó en el equipo de
seguimiento de envíos y planificación de rutas.

- Construyó la API de tracking de envíos (Django REST Framework, Celery y Redis) que atendía
  unas 1,2 millones de consultas diarias.
- Lideró la migración de un monolito a 5 servicios, con despliegue gradual y sin downtime.
- Bajó el p95 de las consultas de seguimiento de 1,8 s a 240 ms con índices, consultas
  optimizadas y caché en Redis.
- Implementó el optimizador de rutas con Google OR-Tools, que redujo un 11 % los kilómetros
  recorridos por la flota.
- Hizo mentoría a 2 desarrolladores junior (ver detalle más abajo).
- Stack: Python, Django REST Framework, Celery, Redis, PostgreSQL, Docker, GitHub Actions.

### Mentoría en Logística Andina (2022)

- **Situación:** dos desarrolladores junior, Camilo y Daniela, se incorporaron al equipo de
  seguimiento de envíos en abril de 2022. Tardaban más de una semana en cerrar tareas pequeñas y
  sus pull requests acumulaban muchas correcciones.
- **Tarea:** Marina asumió su mentoría con el objetivo de que trabajaran de forma autónoma en
  tres meses.
- **Acción:** definió un plan de aprendizaje de 12 semanas (Django REST Framework, pruebas con
  pytest y depuración de consultas SQL), hizo revisiones de código semanales y programación en
  pareja dos veces por semana, y les asignó tareas pequeñas con dificultad creciente. Les enseñó
  a escribir pruebas antes de abrir un pull request.
- **Resultado:** en el tercer mes ambos cerraban tareas sin ayuda, el número de comentarios por
  pull request bajó cerca de un 60 % y Daniela se encargó del módulo de notificaciones de envíos.

## Nubecore — Software Developer (enero 2019 – enero 2021)

Fintech de procesamiento de pagos para pequeños comercios.

- Desarrolló un servicio de conciliación bancaria en Python y Pandas que automatizó el 90 % de la
  conciliación manual del equipo de finanzas.
- Integró 3 pasarelas de pago (con webhooks idempotentes y reintentos).
- Construyó un panel interno en React para el equipo de soporte.
- Subió la cobertura de pruebas con pytest del 55 % al 85 %.
- Stack: Python, Flask, PostgreSQL, React, Docker.

## Formación y otros datos

- Ingeniería Civil en Informática, Universidad Técnica del Sur (ficticia), 2014 – 2018.
- Certificación AWS Solutions Architect – Associate (2022).
- Idiomas: español nativo, inglés C1 (trabaja a diario con equipos en inglés).
- Ubicación: Santiago, Chile. Disponible para trabajo remoto o híbrido.
- Contacto: marina.quiroga@example.com
