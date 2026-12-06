"""What the model returns for a sales confirmation, and what is stored after validation.

The model fills `ConfirmacionExtraida`: every field carries the value, the literal fragment it
came from and a confidence. Code then validates it (app/extraction/validation.py) into a
`ResultadoExtraccion`, the JSON stored in `extracciones.resultado_json`.
"""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Confianza = Literal["alta", "media", "baja"]
CONFIANZA_ORDEN: dict[Confianza, int] = {"baja": 0, "media": 1, "alta": 2}


class Campo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valor: str | None = Field(description="Valor normalizado, o null si el documento no lo trae.")
    evidencia: str | None = Field(
        description="Fragmento copiado literal del documento de donde sale el valor; null si "
        "no hay."
    )
    confianza: Confianza


class ConfirmacionExtraida(BaseModel):
    """The model's answer. No other key is accepted (extra="forbid")."""

    model_config = ConfigDict(extra="forbid")

    productor: Campo = Field(description="Vendedor, tal como figura escrito en el documento.")
    grano: Campo = Field(description="Uno de: soja, maiz, trigo, girasol.")
    tipo_operacion: Campo = Field(description="Uno de: venta_disponible, venta_forward, a_fijar.")
    toneladas: Campo = Field(
        description="Número con punto decimal y sin separador de miles (1.500 t -> 1500)."
    )
    precio: Campo = Field(
        description="Precio por tonelada, número con punto decimal y sin separador de miles; "
        "null si es a fijar o no figura."
    )
    moneda: Campo = Field(description="ARS o USD.")
    fecha_cierre: Campo = Field(description="Fecha de concertación, AAAA-MM-DD.")
    entrega_desde: Campo = Field(description="Inicio del período de entrega, AAAA-MM-DD.")
    entrega_hasta: Campo = Field(description="Fin del período de entrega, AAAA-MM-DD.")
    condiciones: Campo = Field(description="Condiciones de pago o entrega, texto libre.")


CAMPOS: tuple[str, ...] = tuple(ConfirmacionExtraida.model_fields)


class CampoValidado(BaseModel):
    valor: str | None
    evidencia: str | None
    confianza: Confianza
    valor_modelo: str | None  # what the model said, before validation cleared or kept it
    alertas: list[str] = Field(default_factory=list[str])


class Alerta(BaseModel):
    codigo: str
    campo: str | None
    mensaje: str


class Candidato(BaseModel):
    id: uuid.UUID
    razon_social: str
    match: str


class ProductorResuelto(BaseModel):
    estado: Literal["resuelto", "ambiguo", "no_encontrado", "sin_dato"]
    id: uuid.UUID | None = None
    razon_social: str | None = None
    candidatos: list[Candidato] = Field(default_factory=list[Candidato])


class ResultadoExtraccion(BaseModel):
    campos: dict[str, CampoValidado]
    productor: ProductorResuelto
    alertas: list[Alerta]
    error: str | None = None  # the model's output was unusable: the reviewer loads by hand
