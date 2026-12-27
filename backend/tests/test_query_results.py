import pytest

from app.connectors.domain import ProbeCode
from app.query_execution.contracts import QueryFailure, QueryLimits, QueryResult
from app.query_execution.results import ResultBuffer


@pytest.mark.parametrize("delta", [-1, 0, 1])
@pytest.mark.parametrize("more", [False, True])
def test_exact_prefix_with_separators_and_escaped_utf8(delta: int, more: bool) -> None:
    rows = (("雪" * 80, 1), ('"\n\\🍎', None))
    expected = QueryResult(
        code=ProbeCode.OK, columns=("имя", "id"), rows=rows, truncated=more
    )
    budget = len(expected.model_dump_json().encode()) + delta
    buf = ResultBuffer(expected.columns, QueryLimits(result_bytes=budget))
    assert buf.append(rows[0])
    fits = buf.append(rows[1])
    result = buf.finish(truncated=more or not fits)
    assert result.rows == (rows[:1] if delta < 0 else rows)
    assert result.truncated == (more or delta < 0)
    assert len(result.model_dump_json().encode()) <= budget


def test_header_only_never_misrepresents_empty_source() -> None:
    columns = ("x" * 250,)
    empty = QueryResult(code=ProbeCode.OK, columns=columns)
    size = len(empty.model_dump_json().encode())
    assert ResultBuffer(columns, QueryLimits(result_bytes=size)).finish() == empty
    with pytest.raises(QueryFailure, match="result_unsupported"):
        ResultBuffer(columns, QueryLimits(result_bytes=size - 1)).finish()
    buf = ResultBuffer(columns, QueryLimits(result_bytes=size - 1))
    assert not buf.append((1,))
    assert buf.finish(truncated=True).truncated


def test_maximum_frame_size_is_inclusive() -> None:
    limits = QueryLimits()
    prefix = QueryResult(code=ProbeCode.OK, columns=("v",), rows=(("",),))
    length = limits.result_bytes - len(prefix.model_dump_json().encode())
    buf = ResultBuffer(prefix.columns, limits)
    assert buf.append(("x" * length,))
    result = buf.finish()
    assert not result.truncated
    assert len(result.model_dump_json().encode()) == limits.result_bytes
