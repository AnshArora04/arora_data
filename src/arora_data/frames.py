"""Polars dataframes from package results. Needs the `dataframe` extra; nothing else imports this."""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from types import NoneType
from typing import Any, Literal, cast, get_args, get_origin

import polars as pl
from pydantic import BaseModel

# Decimal is left for Polars to infer, because each column has its own scale.
# Datetimes are shown in US/Eastern, like every time the package serves.
_DTYPES: dict[Any, Any] = {str: pl.String, int: pl.Int64, bool: pl.Boolean, date: pl.Date,
                           datetime: pl.Datetime("us", "America/New_York"), dict: pl.Object}


def _dtype(annotation: Any, decimal: Any = None) -> Any:
    """The Polars dtype of annotation, with decimal for each Decimal. A list or nested row with a None part is None:
    Polars then infers the whole column, and the scale of each Decimal with it."""
    if get_origin(annotation) is Literal:
        return pl.String
    if get_origin(annotation) is list:
        inner = _dtype(get_args(annotation)[0], decimal)
        return None if inner is None else pl.List(inner)
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):  # a nested row, such as one owner
        fields = cast(type[BaseModel], annotation).model_fields
        parts = {name: _dtype(field.annotation, decimal) for name, field in fields.items()}
        return None if None in parts.values() else pl.Struct(parts)
    args = [a for a in get_args(annotation) if a is not NoneType]
    if args:
        return _dtype(args[0], decimal)  # X | None is the type of X
    return decimal if annotation is Decimal else _DTYPES[annotation]


def _fill(inferred: Any, full: Any) -> Any:
    """inferred, with each Null part (no value to infer from) set to that part of full."""
    if inferred == pl.Null:
        return full
    if isinstance(inferred, pl.List) and isinstance(full, pl.List):
        return pl.List(_fill(inferred.inner, full.inner))
    if isinstance(inferred, pl.Struct) and isinstance(full, pl.Struct):
        kinds = {f.name: f.dtype for f in full.fields}
        return pl.Struct({f.name: _fill(f.dtype, kinds[f.name]) for f in inferred.fields})
    return inferred


def to_df(rows: Sequence[BaseModel], model: type[BaseModel]) -> pl.DataFrame:
    """Rows as a dataframe. The model sets the columns, so empty results keep them too.

    Each Decimal column has the decimals of its own values. Join two of these tables with
    pl.concat(tables, how="vertical_relaxed"): the plain pl.concat rounds, with no error, to the decimals of the first
    table (0 when its column is empty)."""
    schema = {name: _dtype(field.annotation) for name, field in model.model_fields.items()}
    dumped = [r.model_dump() for r in rows]
    df = pl.DataFrame(dumped, schema=schema, infer_schema_length=None)
    # Polars turns a Decimal that doesn't fit its column's 38 digits into null, without an error.
    # shortcut: only a top-level Decimal is checked, check a nested one when a nested Decimal can be that long.
    for name in (n for n, dtype in schema.items() if dtype is None):
        if df[name].null_count() != sum(r[name] is None for r in dumped):
            raise ValueError(f"{name} has values too long for a Polars decimal (38 digits); round them first")
    # A part with no values has nothing to infer from, so it would stay untyped: give it the model's dtype, with
    # scale 0 for a Decimal.
    filled = {name: _fill(df.schema[name], _dtype(model.model_fields[name].annotation, pl.Decimal(scale=0)))
              for name, dtype in schema.items() if dtype is None}
    return df.cast({name: dtype for name, dtype in filled.items() if dtype != df.schema[name]})
