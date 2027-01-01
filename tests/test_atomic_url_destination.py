"""``atomic=True`` with a URL destination.

A temporary output cannot be renamed at a URL: the data stayed under ``<url>.tmp`` while the call
returned normally. No test needs network access.
"""

import gzip
import io
import os
from pathlib import Path

import pytest

from iterable import open_iterable
from iterable.base import BaseFileIterable
from iterable.convert import bulk_convert, convert
from iterable.convert.core import _is_url
from iterable.pipeline import pipeline
from iterable.pipeline.core import Pipeline

REJECTED = "atomic=True needs a local destination"

URLS = [
    "s3://bucket/out.jsonl",
    "s3a://bucket/out.csv",
    "gs://bucket/out.jsonl.gz",
    "gcs://bucket/out.parquet",
    "az://container/out.jsonl",
    "abfs://container/out.jsonl",
    "abfss://container/out.jsonl",
    "S3://bucket/out.jsonl",
    # Delta, Lance and Zarr take any URL themselves, past the list of cloud schemes.
    "memory://store/out.zarr",
    "file:///data/out.delta",
    "hdfs://host/out.lance",
    "simplecache::s3://bucket/out.zarr",
]


class CloudStore:
    """Stands in for ``_open_cloud_stream``: binary streams, as fsspec returns, kept by URL."""

    def __init__(self):
        self.opened = []
        self.buffers = {}

    def open(self, url, mode, storage_options):
        self.opened.append(url)
        buffer = self.buffers[url] = bytearray()

        class Stream(io.BytesIO):
            def write(self, data):
                buffer.extend(data)
                return super().write(data)

        return Stream()

    def rows(self, url):
        return gzip.decompress(self.buffers[url]).splitlines()


class UrlTable(BaseFileIterable):
    """Destination that hands its filename to a backend, as Delta, Lance and Zarr do."""

    def __init__(self, filename, tables):
        self.tables = tables
        super().__init__(filename, mode="w", binary=True, noopen=True)

    @staticmethod
    def id():
        return "urltable"

    @staticmethod
    def is_flatonly():
        return True

    def reset(self):
        pass

    def read(self, skip_empty=True):
        raise StopIteration

    def read_bulk(self, num=1):
        return []

    def write(self, record):
        self.write_bulk([record])

    def write_bulk(self, records):
        self.tables.setdefault(self.filename, []).extend(records)


@pytest.fixture
def cloud(monkeypatch):
    store = CloudStore()
    monkeypatch.setattr("iterable.helpers.open_iterable._open_cloud_stream", store.open)
    return store


@pytest.fixture
def source(tmp_path, monkeypatch):
    """A CSV file with two rows in an otherwise empty working directory."""
    monkeypatch.chdir(tmp_path)
    Path("one.csv").write_text("a,b\n1,x\n2,y\n", encoding="utf-8")
    return "one.csv"


def unchanged(row, state):
    return row


@pytest.mark.parametrize("url", URLS)
def test_is_url(url):
    assert _is_url(url)


@pytest.mark.parametrize(
    "path",
    [
        "out.jsonl",
        "/data/out.jsonl",
        "data//out.jsonl",
        "C:\\data\\out.jsonl",
        "C://data/out.jsonl",
        "data/s3://out.jsonl",
        Path("/data/out.jsonl"),
    ],
)
def test_local_path_is_not_url(path):
    assert not _is_url(path)


class TestConvert:
    @pytest.mark.parametrize("url", URLS)
    def test_url_is_rejected_before_anything_is_opened(self, cloud, source, url):
        with pytest.raises(ValueError, match=REJECTED) as error:
            convert(source, url, atomic=True)
        assert url in str(error.value)
        assert cloud.opened == []
        assert os.listdir() == [source]

    def test_url_is_rejected_before_the_source_is_read(self, cloud, source):
        with pytest.raises(ValueError, match=REJECTED):
            convert("missing.csv", "s3://bucket/out.jsonl", atomic=True)

    def test_url_without_atomic_is_written_under_its_own_name(self, cloud, source):
        url = "s3://bucket/out.jsonl.gz"
        result = convert(source, url, atomic=False)
        assert result.rows_out == 2
        assert cloud.opened == [url]
        assert len(cloud.rows(url)) == 2

    def test_cloud_source_with_local_destination_stays_atomic(self, cloud, source, monkeypatch):
        content = gzip.compress(b'{"a": 1}\n{"a": 2}\n')
        monkeypatch.setattr(
            "iterable.helpers.open_iterable._open_cloud_stream", lambda url, mode, options: io.BytesIO(content)
        )
        result = convert("s3://bucket/one.jsonl.gz", "out.jsonl", atomic=True)
        assert result.rows_out == 2
        assert sorted(os.listdir()) == [source, "out.jsonl"]

    def test_local_destination_is_replaced(self, source):
        Path("out.jsonl").write_text("old\n", encoding="utf-8")
        result = convert(source, "out.jsonl", atomic=True)
        assert result.rows_out == 2
        assert len(Path("out.jsonl").read_text(encoding="utf-8").splitlines()) == 2
        assert sorted(os.listdir()) == [source, "out.jsonl"]


class TestBulkConvert:
    @pytest.mark.parametrize("parallel", [False, True])
    def test_url_is_rejected_as_a_whole(self, cloud, source, parallel):
        with pytest.raises(ValueError, match=REJECTED):
            bulk_convert(source, "s3://bucket/dir", to_ext="jsonl", atomic=True, parallel=parallel)
        assert cloud.opened == []
        # The URL was taken for a path: the files went to the local directory "s3:/bucket/dir".
        assert os.listdir() == [source]

    def test_url_is_rejected_when_no_file_matches(self, source):
        with pytest.raises(ValueError, match=REJECTED):
            bulk_convert("*.missing", "s3://bucket/dir", to_ext="jsonl", atomic=True)

    def test_local_directory(self, source):
        result = bulk_convert(source, "out", to_ext="jsonl", atomic=True)
        assert (result.successful_files, result.total_rows_out) == (1, 2)
        assert os.listdir("out") == ["one.jsonl"]


class TestPipeline:
    @pytest.mark.parametrize("url", ["s3://bucket/out.delta", "memory://store/out.zarr", "file:///data/out.lance"])
    def test_table_url_is_rejected_before_any_row(self, source, url):
        tables, seen = {}, []
        destination = UrlTable(url, tables)
        with open_iterable(source) as rows, pytest.raises(ValueError, match=REJECTED):
            pipeline(rows, destination, lambda row, state: seen.append(row), atomic=True)
        assert (tables, seen, destination.filename) == ({}, [], url)

    def test_pipeline_class_rejects_table_url(self, source):
        tables = {}
        with open_iterable(source) as rows, pytest.raises(ValueError, match=REJECTED):
            Pipeline(rows, UrlTable("s3://bucket/out.delta", tables), unchanged, atomic=True).run()
        assert tables == {}

    def test_table_url_without_atomic(self, source):
        tables = {}
        with open_iterable(source) as rows:
            pipeline(rows, UrlTable("s3://bucket/out.delta", tables), unchanged, atomic=False)
        assert {url: len(rows) for url, rows in tables.items()} == {"s3://bucket/out.delta": 2}

    def test_cloud_stream_is_written_under_its_own_name(self, cloud, source):
        """A cloud URL opened with ``open_iterable()`` is a stream, for which ``atomic`` is skipped."""
        url = "s3://bucket/out.jsonl.gz"
        with open_iterable(source) as rows, open_iterable(url, mode="w") as destination:
            result = pipeline(rows, destination, unchanged, atomic=True)
        assert result.rows_processed == 2
        assert cloud.opened == [url]
        assert len(cloud.rows(url)) == 2


class TestZarrUrl:
    """The real Zarr writer, with the in-memory fsspec filesystem."""

    @pytest.fixture
    def store(self):
        pytest.importorskip("zarr")
        fsspec = pytest.importorskip("fsspec")
        content = fsspec.filesystem("memory").store
        content.clear()
        yield content
        content.clear()

    def test_convert(self, store, source):
        with pytest.raises(ValueError, match=REJECTED):
            convert(source, "memory://store/out.zarr", atomic=True)
        assert not store

    def test_pipeline(self, store, source):
        with open_iterable(source) as rows, open_iterable("memory://store/out.zarr", mode="w") as destination:
            with pytest.raises(ValueError, match=REJECTED):
                pipeline(rows, destination, unchanged, atomic=True)
        assert not store

    def test_convert_without_atomic(self, store, source):
        assert convert(source, "memory://store/out.zarr", atomic=False).rows_out == 2
        assert store and all(name.startswith("/store/out.zarr/") for name in store)
