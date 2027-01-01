"""Overlapping atomic writes must publish only their own finished output."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from iterable.convert import convert
from iterable.datatypes.jsonl import JSONLinesIterable
from iterable.pipeline.core import Pipeline


@pytest.mark.parametrize("operation", ["convert", "pipeline"])
def test_overlapping_atomic_writes_publish_only_finished_output(tmp_path, operation):
    left = tmp_path / "left.jsonl"
    right = tmp_path / "right.jsonl"
    output = tmp_path / "output.jsonl"
    left.write_text('{"id":"left"}\n', encoding="utf-8")
    right.write_text('{"id":"right"}\n', encoding="utf-8")
    output.write_text('{"id":"original"}\n', encoding="utf-8")
    entered = [Event(), Event()]
    release = [Event(), Event()]

    def write(source, index):
        def pause_after_write(stats):
            if (stats.get("rows_written") or stats.get("rows_processed")) and not entered[index].is_set():
                entered[index].set()
                assert release[index].wait(10), "writer was not released"

        if operation == "convert":
            convert(str(source), str(output), atomic=True, progress=pause_after_write, progress_interval=1)
        else:
            with JSONLinesIterable(str(source)) as rows, JSONLinesIterable(str(output), mode="a") as destination:
                Pipeline(
                    source=rows,
                    destination=destination,
                    process_func=lambda row, state: row,
                    atomic=True,
                    batch_size=1,
                    progress=pause_after_write,
                    progress_interval=1,
                ).run()

    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            first = pool.submit(write, left, 0)
            assert entered[0].wait(10), "first writer did not reach its progress callback"
            second = pool.submit(write, right, 1)
            assert entered[1].wait(10), "second writer did not reach its progress callback"
            assert output.read_text(encoding="utf-8") == '{"id":"original"}\n'
            release[0].set()
            first.result(timeout=10)
            assert output.read_text(encoding="utf-8") == '{"id":"left"}\n'
        finally:
            for event in release:
                event.set()
        second.result(timeout=10)

    assert output.read_text(encoding="utf-8") == '{"id":"right"}\n'
    assert sorted(item.name for item in tmp_path.iterdir()) == [left.name, output.name, right.name]


def test_atomic_pipeline_can_run_again_with_the_same_destination(tmp_path):
    source = tmp_path / "input.jsonl"
    output = tmp_path / "output.jsonl"
    source.write_text('{"id":1}\n', encoding="utf-8")

    with JSONLinesIterable(str(source)) as rows, JSONLinesIterable(str(output), mode="w") as destination:
        state = {"id": 1}
        pipeline = Pipeline(
            source=rows,
            destination=destination,
            process_func=lambda row, state: {"id": state["id"]},
            start_state=state,
            atomic=True,
        )
        pipeline.run()
        state["id"] = 2
        pipeline.run()
        assert destination.filename == str(output)

    assert output.read_text(encoding="utf-8") == '{"id":2}\n'
    assert set(tmp_path.iterdir()) == {source, output}
