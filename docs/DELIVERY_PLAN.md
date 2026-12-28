# Pentice: qué esperan y qué proponemos entregar

Estado: API, persistencia, entrega, simulador y panel implementados localmente. La evidencia final de ejecución se registra en ACCEPTANCE.md. No hay remoto ni publicación.

## Lectura del encargo

El producto principal es una API con lógica de entrega confiable. El front es opcional. La confirmación no puede viajar en la respuesta de creación: debe salir por un canal simulado y ser reconocida por el dispositivo del huésped. No se permite enviar a servicios reales ni usar una base de datos. Los archivos o memoria están permitidos con lecturas/escrituras asíncronas.

El correo añade: ventana de48horas desde su recepción; máximo4horas de trabajo; IA permitida y uso documentado; entrega como enlace público de GitHub o ZIP; README con HOW TO RUN, ASSUMPTIONS, NOT BUILT, AI LOG y TIME SPENT. La defensa será asíncrona si se avanza, reemplazando la sesión conjunta mencionada en el PDF. Si se necesita reprogramar, el correo ofrece una solicitud dentro de12horas y una fecha de inicio en los próximos7días, una sola vez. No se ha pedido ni enviado una reprogramación.

## Esperado frente a propuesto

| Exigencia | Propuesta de entrega | Prioridad |
| --- | --- | --- |
| Crear reserva y código único de cinco caracteres | FastAPI, validación, protección de colisiones y repetición segura por reservationId | P0 |
| Persistencia sin base de datos | Journal incremental para reserva y entrega pendiente; índices reconstruibles, interfaz asíncrona y volumen Docker | P0 |
| Entrega separada y ACK | Receptor simulado dentro del monolito, con protocolo de entrega/ACK separado; ACK correlacionado con una entrega estable | P0 |
| Reintentos cuando no hay ACK | Despachador que recupera pendientes al reiniciar; espera creciente con tope de demora, sin máximo de intentos | P0 |
| Sin confirmaciones duplicadas para el huésped | Inbox y deduplicación persistidos juntos en el receptor; ACK repetible sin una segunda entrada visible | P0 |
| Consultar por código | GET del booking con404 claro; la respuesta de creación nunca contiene el código | P0 |
| Poder ejecutar y comprender | Dockerfile propio, Compose con un servicio, documentación interactiva automática y README con los cinco apartados pedidos | P0 |
| Calidad adicional | Pruebas automáticas de desconexión, ACK perdido, reinicio, concurrencia, colisiones y fallos de escritura | P1 |
| Demostración clara | Un comando reproduce los fallos y comprueba resultados; estado de entrega e intentos visible | P1 |
| UI opcional | Panel pequeño embebido en el mismo backend FastAPI: crear reserva, simular offline/ACK perdido y ver inbox/estado | P2: sólo con núcleo y pruebas verdes |

Los extras importantes son la evidencia de comportamiento y la facilidad de evaluación. No añadir infraestructura sin cerrar una exigencia real.

## Stack seleccionado para implementar

- Python3.12, FastAPI, Pydantic2 y Uvicorn.
- asyncio para el despachador y las exclusiones mutuas; operaciones de archivo bloqueantes enviadas a asyncio.to_thread, con interfaz async.
- HTTPX para el protocolo HTTP local del receptor simulado, implementado como módulo del monolito.
- pytest y pytest-asyncio para pruebas de lógica; HTTPX para integración; una prueba real del monolito en Docker para el protocolo.
- uv para entorno y dependencias bloqueadas; Dockerfile y Docker Compose para ejecución reproducible.
- HTML/CSS/JavaScript sencillo servido por la misma aplicación FastAPI. Un repositorio, una imagen, un contenedor y un origen para API y panel; sin proyecto, servidor o build frontend separado. El panel va después del núcleo funcional y sus pruebas, dentro del límite total.
- Sin Redis, SQLite, PostgreSQL, Celery o RabbitMQ. Redis añadiría otro almacén y una dependencia que no hace falta; queda fuera por la restricción del reto.

Las dependencias están bloqueadas en uv.lock. Docker Compose es el único paso de arranque; README.md contiene los comandos. Las imágenes de pruebas son opcionales y no forman parte del arranque normal.

## Distribución propuesta de las cuatro horas

| Trabajo | Presupuesto orientativo |
| --- | --- |
| Lectura, supuestos y contrato |20min |
| API, código único y persistencia |60min |
| Despachador, receptor, ACK y deduplicación |55min |
| Pruebas y escenarios de fallo |45min |
| Docker, arranque limpio y README |25min |
| Panel de demostración, si lo anterior está completo |20min |
| Revisión y registro final |15min |
| Total máximo |240min |

Son estimaciones, no horas trabajadas. El tiempo de preparación ya consumido reduce el tiempo disponible. TIMELOG.md declara la revisión inicial no cronometrada y establece un presupuesto conservador de continuación. Si el núcleo necesita más tiempo, se elimina el panel; nunca se excede el máximo para añadir extras.

## Preparación y publicación

Repositorio local independiente, con main y dev inicializados y trabajo en feature/booking-confirmation-delivery. Flujo previsto: feature → dev con pruebas; dev → main cuando la entrega esté lista. No hay remote ni publicación GitHub. La publicación pública se hará después de verificar contenido, secretos, datos sintéticos y autorización final de Jorge. El PDF original y el correo quedan fuera de Git.

## Resultado de la iteración de escala

La persistencia final usa journals incrementales e índices, no reescritura completa por cambio. La ejecución de control creó200,000 reservas distintas por HTTP, guardó200,000 confirmaciones únicas y recibió sus ACK; la verificación después de SIGKILL preservó esos resultados. El README presenta los números medidos y diferencia muestras de operación de throughput global. La interfaz pasó de un dashboard genérico a una reserva frente a la copia del huésped, con escenario guiado y detalles técnicos desplegables.
