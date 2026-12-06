"""Typed Core handles for the SQL views (created in migration 0001), for parameterized queries.

They are not part of `Base.metadata`: the views are owned by the migration, and the schema
drift test compares tables only.
"""

from sqlalchemy import Boolean, Date, Integer, Numeric, String, column, table
from sqlalchemy.dialects.postgresql import UUID

v_ultimo_precio = table(
    "v_ultimo_precio",
    column("grano", String),
    column("tipo", String),
    column("plaza", String),
    column("posicion", String),
    column("fecha", Date),
    column("precio", Numeric),
    column("moneda", String),
    column("fuente", String),
    column("es_ilustrativo", Boolean),
)

v_posicion_productor = table(
    "v_posicion_productor",
    column("productor_id", UUID(as_uuid=True)),
    column("razon_social", String),
    column("grano", String),
    column("tipo", String),
    column("operaciones", Integer),
    column("toneladas_vendidas", Numeric),
    column("toneladas_entregadas", Numeric),
    column("toneladas_pendientes", Numeric),
)
