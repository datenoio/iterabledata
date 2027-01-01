"""``bulk_convert()`` with a URL as source or destination.

``pathlib`` turns ``s3://bucket/dir`` into the local path ``s3:/bucket/dir``: the files were written
to that local directory while the call reported success. No test needs network access.
"""

import os
from pathlib import Path

import pytest

from iterable.convert import bulk_convert
from iterable.convert.core import _is_url

URLS = [
    "s3://bucket/dir",
    "s3a://bucket/dir/",
    "gs://bucket/dir",
    "gcs://bucket",
    "az://container/dir",
    "abfs://container/dir",
    "abfss://container/dir",
    "S3://bucket/dir",
    "memory://store/dir",
    "file:///data/dir",
    "https://example.com/dir",
    "simplecache::s3://bucket/dir",
]


@pytest.fixture
def opened(monkeypatch):
    """Cloud URLs that were opened; opening one fails instead of reaching the network."""
    urls = []

    def open_cloud_stream(url, mode, storage_options):
        urls.append(url)
        raise AssertionError(f"{url} was opened")

    monkeypatch.setattr("iterable.helpers.open_iterable._open_cloud_stream", open_cloud_stream)
    return urls


@pytest.fixture
def source(tmp_path, monkeypatch):
    """A CSV file with two rows in an otherwise empty working directory."""
    monkeypatch.chdir(tmp_path)
    Path("one.csv").write_text("a,b\n1,x\n2,y\n", encoding="utf-8")
    return "one.csv"


@pytest.mark.parametrize("url", URLS)
def test_is_url(url):
    assert _is_url(url)


@pytest.mark.parametrize(
    "path", ["out", "/data/out", "data//out", "C:\\data\\out", "C://data/out", "data/s3://out", Path("/data/out")]
)
def test_local_path_is_not_url(path):
    assert not _is_url(path)


class TestDestination:
    @pytest.mark.parametrize("url", URLS)
    def test_url_is_rejected_before_anything_is_written(self, opened, source, url):
        with pytest.raises(ValueError, match="needs a local directory as 'dest'") as error:
            bulk_convert(source, url, to_ext="jsonl")
        assert url.split("://")[0] in str(error.value)
        assert opened == []
        # The files went to a local directory named after the URL, such as "s3:/bucket/dir".
        assert os.listdir() == [source]

    @pytest.mark.parametrize("options", [{"to_ext": "parquet"}, {"pattern": "{stem}.jsonl.gz"}])
    @pytest.mark.parametrize("parallel", [False, True])
    def test_url_is_rejected_in_every_mode(self, opened, source, options, parallel):
        with pytest.raises(ValueError, match="needs a local directory as 'dest'"):
            bulk_convert("*.csv", "s3://bucket/dir", parallel=parallel, **options)
        assert opened == []
        assert os.listdir() == [source]

    def test_url_is_rejected_when_no_file_matches(self, source):
        with pytest.raises(ValueError, match="needs a local directory as 'dest'"):
            bulk_convert("*.missing", "s3://bucket/dir", to_ext="jsonl")

    @pytest.mark.parametrize("as_path", [str, Path])
    def test_local_directory_is_created(self, source, as_path):
        result = bulk_convert(source, as_path("new/out"), to_ext="jsonl")
        assert (result.successful_files, result.total_rows_out) == (1, 2)
        assert os.listdir("new/out") == ["one.jsonl"]


class TestSource:
    @pytest.mark.parametrize("url", [*URLS, "s3://bucket/*.csv", "s3://bucket/one.csv"])
    def test_url_is_rejected(self, opened, source, url):
        """It matched no local file: an empty result and a warning in the log."""
        with pytest.raises(ValueError, match="needs a local path or glob pattern as 'source'"):
            bulk_convert(url, "out", to_ext="jsonl")
        assert opened == []
        assert os.listdir() == [source]

    @pytest.mark.skipif(os.name == "nt", reason="a Windows file name cannot contain ':'")
    def test_url_does_not_read_a_local_directory_of_that_name(self, source):
        """Earlier versions left such a directory behind, and its files were read in place of the URL."""
        Path("s3:/bucket").mkdir(parents=True)
        Path("s3:/bucket/old.csv").write_text("a\n1\n", encoding="utf-8")
        with pytest.raises(ValueError, match="needs a local path or glob pattern as 'source'"):
            bulk_convert("s3://bucket/old.csv", "out", to_ext="jsonl")
        assert not os.path.exists("out")

    def test_password_of_a_database_url_is_not_shown(self, source):
        with pytest.raises(ValueError, match="'postgresql://") as error:
            bulk_convert("postgresql://user:secret@host/db", "out", to_ext="jsonl")
        assert "secret" not in str(error.value)

    def test_missing_local_source_still_gives_an_empty_result(self, source):
        assert bulk_convert("*.missing", "out", to_ext="jsonl").total_files == 0
