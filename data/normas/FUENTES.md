# Fuentes de los documentos en data/normas/

Los PDF no se versionan (no los redistribuimos); este archivo sí. Lo lee
`uv run python -m app.ingest normas data/normas/`: cada sección `## <archivo.pdf>` describe un PDF
con líneas `- clave: valor`. Claves obligatorias: titulo, cita, organismo, url_fuente, version,
fecha_descarga. `granos` es opcional (lista separada por comas: soja, maiz, trigo, girasol); sin
`granos`, el documento es general y aparece en las búsquedas de cualquier grano.

## N17-Soja.pdf
- titulo: Norma XVII - Norma de calidad para la comercialización de soja
- cita: Norma XVII Soja
- organismo: Cámara Arbitral de la Bolsa de Cereales de Buenos Aires
- url_fuente: https://www.cabc.com.ar/
- version: El documento no indica número de resolución ni fecha; versión descargada el 2026-12-05
- fecha_descarga: 2026-12-05
- granos: soja

## N12-Maiz.pdf
- titulo: Norma XII - Norma de calidad para la comercialización de maíz
- cita: Norma XII Maíz
- organismo: Cámara Arbitral de la Bolsa de Cereales de Buenos Aires
- url_fuente: https://www.cabc.com.ar/
- version: El documento no indica número de resolución ni fecha; versión descargada el 2026-12-05
- fecha_descarga: 2026-12-05
- granos: maiz

## N20-TrigoPan.pdf
- titulo: Norma XX - Norma de calidad para la comercialización de trigo pan
- cita: Norma XX Trigo Pan
- organismo: Cámara Arbitral de la Bolsa de Cereales de Buenos Aires
- url_fuente: https://www.cabc.com.ar/
- version: Resolución SAGPyA 1262/2004 (Anexo), del 14/12/2004
- fecha_descarga: 2026-12-05
- granos: trigo

## Reglamento futuro de soja en dólares.pdf
- titulo: Reglamento del Contrato de Futuros de Soja en Dólares
- cita: Reglamento Futuros Soja USD
- organismo: Matba Rofex S.A.
- url_fuente: https://www.matbarofex.com.ar/
- version: Aprobado por Resolución CNV Nº RESFC-2021-21339-APN-DIR#CNV del 12 de agosto de 2021
- fecha_descarga: 2026-12-05
- granos: soja

## Reglamento futuros de maíz en dólares.pdf
- titulo: Reglamento del Contrato de Futuros de Maíz en Dólares
- cita: Reglamento Futuros Maíz USD
- organismo: Matba Rofex S.A.
- url_fuente: https://www.matbarofex.com.ar/
- version: Aprobado por Resolución CNV Nº RESFC-2021-21339-APN-DIR#CNV del 12 de agosto de 2021
- fecha_descarga: 2026-12-05
- granos: maiz

## Reglamento futuros de trigo en dólares.pdf
- titulo: Reglamento del Contrato de Futuros de Trigo en Dólares
- cita: Reglamento Futuros Trigo USD
- organismo: Matba Rofex S.A.
- url_fuente: https://www.matbarofex.com.ar/
- version: Aprobado por Resolución CNV Nº RESFC-2021-21339-APN-DIR#CNV del 12 de agosto de 2021
- fecha_descarga: 2026-12-05
- granos: trigo

## reglamento-operativo-mtr.pdf
- titulo: Reglamento Operativo e Interno de Matba Rofex S.A.
- cita: Reglamento Operativo MTR
- organismo: Matba Rofex S.A.
- url_fuente: https://www.matbarofex.com.ar/
- version: Aprobado por Resolución CNV N° RESFC-2024-23016-APN-DIR#CNV de fecha 23 de diciembre 2024
- fecha_descarga: 2026-12-05
