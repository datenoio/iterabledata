"""``bulk_convert()`` with a URL as source or destination.

``pathlib`` turns ``s3://bucket/dir`` into the local path ``s3:/bucket/dir``: the files were written
to that local directory while the call reported success. No test needs network access.
"""

import gzip
import io
import json
import os
from pathlib import Path

import pytest

from iterable.convert import bulk_convert, convert
from iterable.convert.core import _generate_output_filename, _is_url
from iterable.exceptions import WriteError

CLOUD_URLS = [
    "s3://bucket/dir",
    "s3a://bucket/dir",
    "gs://bucket/dir",
    "gcs://bucket",
    "az://container/dir",
    "abfs://container/dir",
    "abfss://container/dir",
]
OTHER_URLS = [
    "S3://bucket/dir",
    "memory://store/dir",
    "file:///data/dir",
    "https://example.com/dir",
    "simplecache::s3://bucket/dir",
]
ROWS = [{"a": "1", "b": "x"}, {"a": "2", "b": "y"}]


def json_rows(data):
    return [json.loads(line) for line in data.splitlines()]


class CloudStore:
    """Stands in for ``_open_cloud_stream``; as on S3, an object exists once its stream is closed."""

    def __init__(self):
        self.opened = []
        self.options = []
        self.objects = {}
        self.broken = set()

    def open(self, url, mode, storage_options):
        assert mode == "w"
        self.opened.append(url)
        self.options.append(storage_options)
        store = self

        class Upload(io.BytesIO):
            def close(self):
                if self.closed:
                    return
                data = self.getvalue()
                super().close()
                if url in store.broken:
                    raise OSError("upload failed")
                store.objects[url] = data

        return Upload()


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


@pytest.mark.parametrize("url", CLOUD_URLS + OTHER_URLS)
def test_is_url(url):
    assert _is_url(url)


@pytest.mark.parametrize(
    "path", ["out", "/data/out", "data//out", "C:\\data\\out", "C://data/out", "data/s3://out", Path("/data/out")]
)
def test_local_path_is_not_url(path):
    assert not _is_url(path)


@pytest.mark.parametrize(
    ("dest", "expected"),
    [
        ("s3://bucket", "s3://bucket/one.jsonl"),
        ("s3://bucket/", "s3://bucket/one.jsonl"),
        ("s3://bucket/dir", "s3://bucket/dir/one.jsonl"),
        ("s3://bucket/dir/", "s3://bucket/dir/one.jsonl"),
        ("out", os.path.join("out", "one.jsonl")),
    ],
)
def test_output_name(dest, expected):
    assert _generate_output_filename("in/one.csv", dest, to_ext="jsonl") == expected
    assert _generate_output_filename("in/one.csv", dest, pattern="{stem}.jsonl") == expected
    assert _generate_output_filename("in/one.jsonl", dest) == expected


class TestCloudDestination:
    @pytest.mark.parametrize("url", CLOUD_URLS)
    def test_file_is_uploaded(self, cloud, source, url):
        result = bulk_convert(source, url, to_ext="jsonl")
        assert (result.successful_files, result.failed_files, result.total_rows_out) == (1, 0, 2)
        assert result.file_results[0].dest_file == f"{url}/one.jsonl"
        assert {name: json_rows(data) for name, data in cloud.objects.items()} == {f"{url}/one.jsonl": ROWS}
        # The files went to a local directory named after the URL, such as "s3:/bucket/dir".
        assert os.listdir() == [source]

    @pytest.mark.parametrize("parallel", [False, True])
    def test_several_files(self, cloud, source, parallel):
        names = [f"file{i}" for i in range(6)]
        for name in names:
            Path(f"{name}.csv").write_text(f"a\n{name}\n", encoding="utf-8")
        result = bulk_convert("file*.csv", "s3://bucket/dir/", pattern="{stem}.jsonl.gz", parallel=parallel)
        assert (result.successful_files, result.total_rows_out) == (6, 6)
        assert {url: json_rows(gzip.decompress(data)) for url, data in cloud.objects.items()} == {
            f"s3://bucket/dir/{name}.jsonl.gz": [{"a": name}] for name in names
        }
        assert not os.path.exists("s3:")

    def test_two_sources_with_one_output_are_rejected(self, cloud, tmp_path):
        (tmp_path / "data.csv").write_text("a\nplain\n")
        with gzip.open(tmp_path / "data.csv.gz", "wt") as f:
            f.write("a\ncompressed\n")
        with pytest.raises(ValueError, match="would both be written to 's3://bucket/dir/data.jsonl'"):
            bulk_convert(str(tmp_path), "s3://bucket/dir", to_ext="jsonl")
        assert cloud.objects == {}

    def test_object_names_that_differ_in_case_are_kept_apart(self, cloud, tmp_path):
        for directory, name in [("x", "A"), ("y", "a")]:
            (tmp_path / directory).mkdir()
            (tmp_path / directory / f"{name}.csv").write_text(f"a\n{name}\n")
        result = bulk_convert(str(tmp_path / "*" / "*.csv"), "s3://bucket/dir", to_ext="jsonl")
        assert result.successful_files == 2
        assert {url: json_rows(data) for url, data in cloud.objects.items()} == {
            "s3://bucket/dir/A.jsonl": [{"a": "A"}],
            "s3://bucket/dir/a.jsonl": [{"a": "a"}],
        }

    def test_storage_options_reach_the_backend(self, cloud, source):
        options = {"key": "test"}
        bulk_convert(source, "s3://bucket/dir", to_ext="jsonl", toiterableargs={"storage_options": options})
        assert cloud.options == [options]

    @pytest.mark.parametrize("parallel", [False, True])
    def test_failed_upload_is_a_failed_file(self, cloud, source, parallel):
        Path("two.csv").write_text("a,b\n1,x\n2,y\n", encoding="utf-8")
        cloud.broken.add("s3://bucket/dir/one.jsonl")
        result = bulk_convert("*.csv", "s3://bucket/dir", to_ext="jsonl", parallel=parallel)
        assert (result.successful_files, result.failed_files, result.total_rows_out) == (1, 1, 2)
        assert [str(error) for error in result.errors] == ["Failed to finish the output: upload failed"]
        assert list(cloud.objects) == ["s3://bucket/dir/two.jsonl"]

    def test_convert_raises_when_the_upload_fails(self, cloud, source):
        cloud.broken.add("s3://bucket/one.jsonl")
        with pytest.raises(WriteError, match="upload failed"):
            convert(source, "s3://bucket/one.jsonl")

    def test_format_that_needs_a_local_file_is_a_failed_file(self, cloud, source):
        pytest.importorskip("zarr")
        result = bulk_convert(source, "s3://bucket/dir", to_ext="zarr")
        assert (result.successful_files, result.failed_files) == (0, 1)
        assert cloud.opened == []
        assert os.listdir() == [source]

    def test_no_matching_file(self, cloud, source):
        assert bulk_convert("*.missing", "s3://bucket/dir", to_ext="jsonl").total_files == 0
        assert cloud.opened == []

    @pytest.mark.skipif(os.name == "nt", reason="a Windows file name cannot contain ':'")
    def test_files_left_by_earlier_versions_can_be_uploaded(self, cloud, source):
        """From the local directory ``s3:/bucket/dir`` to the URL that it was meant to be."""
        Path("s3:/bucket/dir").mkdir(parents=True)
        Path("s3:/bucket/dir/one.jsonl").write_text("\n".join(map(json.dumps, ROWS)), encoding="utf-8")
        result = bulk_convert("s3:/bucket/dir", "s3://bucket/dir", pattern="{name}")
        assert (result.successful_files, result.total_rows_out) == (1, 2)
        assert json_rows(cloud.objects["s3://bucket/dir/one.jsonl"]) == ROWS


class TestRejectedDestination:
    @pytest.mark.parametrize("url", OTHER_URLS)
    def test_other_scheme_is_rejected_before_anything_is_written(self, cloud, source, url):
        with pytest.raises(ValueError, match="needs a local directory or a cloud storage URL as 'dest'") as error:
            bulk_convert(source, url, to_ext="jsonl")
        assert url.split("://")[0] in str(error.value)
        assert cloud.opened == []
        assert os.listdir() == [source]

    @pytest.mark.parametrize("parallel", [False, True])
    def test_atomic_is_rejected(self, cloud, source, parallel):
        with pytest.raises(ValueError, match="atomic=True needs a local destination"):
            bulk_convert(source, "s3://bucket/dir", to_ext="jsonl", atomic=True, parallel=parallel)
        assert cloud.opened == []
        assert os.listdir() == [source]

    def test_url_is_rejected_when_no_file_matches(self, source):
        with pytest.raises(ValueError, match="cloud storage URL as 'dest'"):
            bulk_convert("*.missing", "memory://store/dir", to_ext="jsonl")


@pytest.mark.parametrize("atomic", [False, True])
@pytest.mark.parametrize("as_path", [str, Path])
def test_local_directory_is_created(source, as_path, atomic):
    result = bulk_convert(source, as_path("new/out"), to_ext="jsonl", atomic=atomic)
    assert (result.successful_files, result.total_rows_out) == (1, 2)
    assert os.listdir("new/out") == ["one.jsonl"]


class TestSource:
    @pytest.mark.parametrize("url", [*CLOUD_URLS, *OTHER_URLS, "s3://bucket/*.csv", "s3://bucket/one.csv"])
    def test_url_is_rejected(self, cloud, source, url):
        """It matched no local file: an empty result and a warning in the log."""
        with pytest.raises(ValueError, match="needs a local path or glob pattern as 'source'"):
            bulk_convert(url, "out", to_ext="jsonl")
        assert cloud.opened == []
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
