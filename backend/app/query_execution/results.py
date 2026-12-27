"""Bound a streamed result by the UTF-8 size of its actual JSON envelope."""

from pydantic import TypeAdapter

from app.connectors.domain import ProbeCode
from app.query_execution.contracts import (
    Cell,
    QueryCode,
    QueryFailure,
    QueryLimits,
    QueryResult,
)

_ROW = TypeAdapter(tuple[Cell, ...])


class ResultBuffer:
    def __init__(self, columns: tuple[str, ...], limits: QueryLimits):
        if not columns:
            raise QueryFailure(QueryCode.RESULT_UNSUPPORTED)
        self._columns = columns
        self._limits = limits
        self._rows: list[tuple[Cell, ...]] = []
        # While streaming, keep the longest prefix that fits with truncated=true.
        header = QueryResult(code=ProbeCode.OK, columns=columns, truncated=True)
        self._size = len(header.model_dump_json().encode("utf-8"))
        if self._size > limits.result_bytes:
            raise QueryFailure(QueryCode.RESULT_UNSUPPORTED)

    @property
    def full(self) -> bool:
        return (
            len(self._rows) >= self._limits.rows
            or self._size == self._limits.result_bytes
        )

    def append(self, row: tuple[Cell, ...]) -> bool:
        if len(row) != len(self._columns):
            raise QueryFailure(QueryCode.RESULT_UNSUPPORTED)
        size = self._size + len(_ROW.dump_json(row)) + (1 if self._rows else 0)
        if self.full or size > self._limits.result_bytes:
            return False
        self._rows.append(row)
        self._size = size
        return True

    def finish(self, *, truncated: bool = False) -> QueryResult:
        # At EOF "false" needs one more byte than "true". An empty source
        # cannot truthfully be marked truncated just to fit the header.
        rows = self._rows
        if not truncated and self._size == self._limits.result_bytes:
            if not rows:
                raise QueryFailure(QueryCode.RESULT_UNSUPPORTED)
            rows = rows[:-1]
            truncated = True
        return QueryResult(
            code=ProbeCode.OK,
            columns=self._columns,
            rows=tuple(rows),
            truncated=truncated,
        )
