"""Atomic writes must preserve the destination if output finalization fails."""

from pathlib import Path

import pytest

from iterable.convert import convert
from iterable.datatypes.jsonl import JSONLinesIterable
from iterable.exceptions import WriteError
from iterable.pipeline.core import Pipeline


@pytest.mark.parametrize("operation", ["convert", "pipeline"])
def test_atomic_output_close_failure_preserves_destination(tmp_path, monkeypatch, operation):
    source = tmp_path / "input.jsonl"
    source.write_text('{"id": 1}\n', encoding="utf-8")
    output = tmp_path / "output.jsonl"
    original = b'{"previous": true}\n'
    close = JSONLinesIterable.close

    def fail_finalization(iterable):
        is_temporary_output = iterable.fobj is not None and Path(iterable.fobj.name) not in {source, output}
        close(iterable)
        if is_temporary_output:
            raise OSError("output flush failed")

    monkeypatch.setattr(JSONLinesIterable, "close", fail_finalization)

    if operation == "convert":
        output.write_bytes(original)
        with pytest.raises(WriteError, match="output flush failed"):
            convert(str(source), str(output), atomic=True)
    else:
        with JSONLinesIterable(str(source)) as rows, JSONLinesIterable(str(output), mode="w") as destination:
            output.write_bytes(original)
            pipeline = Pipeline(source=rows, destination=destination, process_func=lambda row, state: row, atomic=True)
            with pytest.raises(WriteError, match="output flush failed"):
                pipeline.run()

    assert output.read_bytes() == original
    assert sorted(item.name for item in tmp_path.iterdir()) == [source.name, output.name]
