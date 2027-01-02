"""Memory profiling tests using memory_profiler.

These tests measure memory usage of various operations to ensure
streaming formats use constant memory and non-streaming formats
are properly documented.

Run with: pytest tests/test_memory_profiling.py -v

Requirements:
    - memory-profiler: pip install memory-profiler
    - psutil: pip install psutil (for more accurate measurements)
"""

import gc
import os
import tracemalloc

import pytest

try:
    import psutil
    from memory_profiler import profile

    HAS_MEMORY_PROFILER = True
except ImportError:
    HAS_MEMORY_PROFILER = False

    # Create a dummy profile decorator for when memory_profiler is not available
    def profile(func):
        return func


from iterable.helpers.detect import open_iterable


def get_memory_usage_mb() -> float:
    """Get current process memory usage in MB."""
    if not HAS_MEMORY_PROFILER:
        return 0.0
    process = psutil.Process(os.getpid())
    return process.memory_info().rss / 1024 / 1024


def measure_memory_delta(func, *args, **kwargs) -> tuple[float, any]:
    """Measure memory delta before and after function execution.

    Returns:
        (memory_delta_mb, result)
    """
    if not HAS_MEMORY_PROFILER:
        result = func(*args, **kwargs)
        return (0.0, result)

    # Force garbage collection before measurement
    gc.collect()

    memory_before = get_memory_usage_mb()
    result = func(*args, **kwargs)
    memory_after = get_memory_usage_mb()

    # Force garbage collection after measurement
    gc.collect()

    memory_delta = memory_after - memory_before
    return (memory_delta, result)


def measure_python_memory(func, *args) -> tuple[float, float, any]:
    """Measure the Python memory that a function allocates, with tracemalloc.

    Use this to compare measurements. RSS belongs to the whole process: the allocator can
    return the memory of earlier tests to the system during the call, which makes an RSS
    delta negative. tracemalloc counts only what is allocated during the call.

    The first read of a format can import modules, and their memory counts too. Call
    ``func`` once on a small file before the first measurement.

    Returns:
        (retained_mb, peak_mb, result)
    """
    gc.collect()
    tracemalloc.start()
    try:
        result = func(*args)
        _, peak = tracemalloc.get_traced_memory()
        gc.collect()
        retained, _ = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return (retained / 1024 / 1024, peak / 1024 / 1024, result)


@pytest.fixture
def medium_csv_file(tmp_path):
    """Create a medium CSV file (10,000 rows)"""
    test_file = tmp_path / "medium.csv"
    lines = ["name,age,city"]
    with test_file.open("w") as f:
        f.write("\n".join(lines) + "\n")
        for i in range(10000):
            f.write(f"Person{i},{20 + i},City{i % 10}\n")
    return test_file


@pytest.fixture
def large_csv_file(tmp_path):
    """Create a large CSV file (100,000 rows)"""
    test_file = tmp_path / "large.csv"
    lines = ["name,age,city"]
    with test_file.open("w") as f:
        f.write("\n".join(lines) + "\n")
        for i in range(100000):
            f.write(f"Person{i},{20 + i},City{i % 10}\n")
    return test_file


@pytest.fixture
def medium_jsonl_file(tmp_path):
    """Create a medium JSONL file (10,000 rows)"""
    import json

    test_file = tmp_path / "medium.jsonl"
    with test_file.open("w") as f:
        for i in range(10000):
            record = {"name": f"Person{i}", "age": 20 + i, "city": f"City{i % 10}"}
            f.write(json.dumps(record) + "\n")
    return test_file


@pytest.fixture
def large_jsonl_file(tmp_path):
    """Create a large JSONL file (100,000 rows)"""
    import json

    test_file = tmp_path / "large.jsonl"
    with test_file.open("w") as f:
        for i in range(100000):
            record = {"name": f"Person{i}", "age": 20 + i, "city": f"City{i % 10}"}
            f.write(json.dumps(record) + "\n")
    return test_file


@pytest.mark.skipif(not HAS_MEMORY_PROFILER, reason="memory_profiler not installed")
class TestStreamingFormatMemory:
    """Test memory usage of streaming formats"""

    def test_csv_streaming_memory_constant(self, medium_csv_file, large_csv_file):
        """Test that CSV streaming uses constant memory"""

        def read_streaming(filepath):
            count = 0
            with open_iterable(filepath) as source:
                for _ in source:
                    count += 1
            return count

        read_streaming(medium_csv_file)  # import the modules before the measurement
        _, peak, count = measure_python_memory(read_streaming, large_csv_file)

        # CSV is a streaming format, so memory usage should be relatively constant
        # Allow up to 10MB for overhead (buffers, Python objects, etc.). All rows take more than 30MB.
        assert peak < 10.0, f"CSV streaming used {peak:.2f}MB, expected < 10MB"
        assert count == 100000

    def test_jsonl_streaming_memory_constant(self, medium_jsonl_file, large_jsonl_file):
        """Test that JSONL streaming uses constant memory"""

        def read_streaming(filepath):
            count = 0
            with open_iterable(filepath) as source:
                for _ in source:
                    count += 1
            return count

        read_streaming(medium_jsonl_file)  # import the modules before the measurement
        _, peak, count = measure_python_memory(read_streaming, large_jsonl_file)

        # JSONL is a streaming format, so memory usage should be relatively constant
        # Allow up to 10MB for overhead. All rows take more than 30MB.
        assert peak < 10.0, f"JSONL streaming used {peak:.2f}MB, expected < 10MB"
        assert count == 100000

    def test_csv_bulk_read_memory(self, medium_csv_file):
        """Test memory usage of bulk read operations"""

        def read_bulk():
            with open_iterable(medium_csv_file) as source:
                rows = []
                while True:
                    chunk = source.read_bulk(num=1000)
                    if not chunk:
                        break
                    rows.extend(chunk)
                return len(rows)

        memory_delta, count = measure_memory_delta(read_bulk)

        # Bulk read should use more memory than streaming, but still reasonable
        # Allow up to 100MB for bulk operations
        assert memory_delta < 100.0, f"CSV bulk read used {memory_delta:.2f}MB, expected < 100MB"
        assert count == 10000


class TestNonStreamingFormatMemory:
    """Test memory usage of non-streaming formats"""

    def test_json_memory_scales_with_file_size(self, tmp_path):
        """Test that JSON (non-streaming) memory usage scales with file size"""
        import json

        # Create small JSON file
        small_file = tmp_path / "small.json"
        small_data = [{"id": i, "name": f"Item{i}"} for i in range(1000)]
        with small_file.open("w") as f:
            json.dump(small_data, f)

        # Create large JSON file
        large_file = tmp_path / "large.json"
        large_data = [{"id": i, "name": f"Item{i}"} for i in range(100000)]
        with large_file.open("w") as f:
            json.dump(large_data, f)

        # Count the records and do not keep them. A list of them grows with the file
        # for any reader, also for one that uses constant memory.
        def count_records(filepath):
            with open_iterable(filepath) as source:
                return sum(1 for _ in source)

        count_records(small_file)  # import the modules before the measurement
        _, small_peak, small_count = measure_python_memory(count_records, small_file)
        _, large_peak, large_count = measure_python_memory(count_records, large_file)

        # Large file should use significantly more memory
        # This confirms JSON is non-streaming (loads entire file)
        assert large_peak > small_peak * 10, (
            f"Large JSON file should use much more memory. Small: {small_peak:.2f}MB, Large: {large_peak:.2f}MB"
        )
        assert small_count == 1000
        assert large_count == 100000


@pytest.mark.skipif(not HAS_MEMORY_PROFILER, reason="memory_profiler not installed")
class TestMemoryComparison:
    """Compare memory usage between different operations"""

    def test_streaming_vs_bulk_read_memory(self, medium_csv_file, large_csv_file):
        """Compare memory usage of streaming vs bulk read"""

        def streaming_read(filepath):
            count = 0
            with open_iterable(filepath) as source:
                for _ in source:
                    count += 1
            return count

        def bulk_read(filepath):
            with open_iterable(filepath) as source:
                rows = []
                while True:
                    chunk = source.read_bulk(num=10000)
                    if not chunk:
                        break
                    rows.extend(chunk)
                return rows

        streaming_read(medium_csv_file)  # import the modules before the measurement
        _, streaming_peak, streaming_count = measure_python_memory(streaming_read, large_csv_file)
        _, bulk_peak, bulk_rows = measure_python_memory(bulk_read, large_csv_file)

        assert streaming_count == len(bulk_rows) == 100000
        # The bulk read keeps all rows. A streaming read that also loads them has almost
        # the same peak, so require a clear difference.
        assert streaming_peak * 5 < bulk_peak, (
            f"Streaming should use less memory. Streaming: {streaming_peak:.2f}MB, Bulk: {bulk_peak:.2f}MB"
        )

    def test_write_memory_usage(self, tmp_path, medium_csv_file):
        """Test memory usage of write operations"""
        output_file = tmp_path / "output.csv"

        def write_individual():
            with open_iterable(output_file, "w") as dest:
                with open_iterable(medium_csv_file) as source:
                    for record in source:
                        dest.write(record)

        def write_bulk():
            output_file2 = tmp_path / "output2.csv"
            with open_iterable(output_file2, "w") as dest:
                with open_iterable(medium_csv_file) as source:
                    while True:
                        chunk = source.read_bulk(num=1000)
                        if not chunk:
                            break
                        dest.write_bulk(chunk)

        individual_delta, _ = measure_memory_delta(write_individual)
        bulk_delta, _ = measure_memory_delta(write_bulk)

        # Both should use reasonable memory
        # Individual writes might use slightly less due to no buffering
        assert individual_delta < 100.0
        assert bulk_delta < 100.0


class TestMemoryLeaks:
    """Test for memory leaks in common operations"""

    def test_repeated_reads_no_leak(self, medium_csv_file):
        """Test that repeated reads don't cause memory leaks"""

        def read_repeatedly(times):
            for _ in range(times):
                with open_iterable(medium_csv_file) as source:
                    assert len(list(source)) == 10000

        read_repeatedly(1)  # import the modules before the measurement
        retained, _, _ = measure_python_memory(read_repeatedly, 10)

        # The rows of one read take about 3MB
        assert retained < 1.0, f"Memory leak detected: {retained:.2f}MB retained after 10 reads"

    def test_context_manager_cleanup(self, medium_csv_file):
        """Test that context managers properly clean up memory"""

        def open_repeatedly(times):
            for _ in range(times):
                with open_iterable(medium_csv_file) as source:
                    # Read a few records
                    for i, _ in enumerate(source):
                        if i >= 10:
                            break

        open_repeatedly(1)  # import the modules before the measurement
        retained, _, _ = measure_python_memory(open_repeatedly, 20)

        # 20 sources that are not released take about 0.5MB
        assert retained < 0.1, f"Context manager cleanup issue: {retained:.2f}MB retained"


class TestMemoryWithCompression:
    """Test memory usage with compressed files"""

    def test_gzip_csv_memory(self, tmp_path):
        """Test memory usage with gzip-compressed CSV"""
        import gzip

        # Create gzipped CSV
        gz_file = tmp_path / "test.csv.gz"
        csv_content = "name,age\n"
        csv_content += "\n".join([f"Person{i},{20 + i}" for i in range(100000)])

        with gzip.open(gz_file, "wt") as f:
            f.write(csv_content)

        def read_gzipped():
            count = 0
            with open_iterable(gz_file) as source:
                for _ in source:
                    count += 1
            return count

        read_gzipped()  # import the modules before the measurement
        _, peak, count = measure_python_memory(read_gzipped)

        # Gzipped CSV should still stream efficiently. All rows take more than 25MB.
        assert peak < 10.0, f"Gzipped CSV used {peak:.2f}MB, expected < 10MB"
        assert count == 100000

    @pytest.mark.parametrize("name", ["test.csv", "test.jsonl"])
    def test_zstandard_memory(self, tmp_path, name):
        """Zstandard streams can seek, but reading forward must not keep the data"""
        zstandard = pytest.importorskip("zstandard")
        padding = "x" * 200
        if name.endswith("csv"):
            content = "name,age\n" + "".join(f"Person{i}{padding},{20 + i}\n" for i in range(100000))
        else:
            content = "".join(f'{{"name": "Person{i}{padding}", "age": {20 + i}}}\n' for i in range(100000))
        zst_file = tmp_path / f"{name}.zst"
        zst_file.write_bytes(zstandard.ZstdCompressor().compress(content.encode()))

        def read_compressed():
            count = 0
            with open_iterable(zst_file) as source:
                for _ in source:
                    count += 1
            return count

        read_compressed()  # import the modules before the measurement
        _, peak, count = measure_python_memory(read_compressed)

        # The decompressed text alone takes more than 20MB.
        assert peak < 10.0, f"{name}.zst used {peak:.2f}MB, expected < 10MB"
        assert count == 100000
