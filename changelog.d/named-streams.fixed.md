- **HDF5, NetCDF, CDF and DXF no longer read another file when they are opened from a stream.** They took the name
  of the stream for a path. For a member of a TAR archive, a file with the name of the member in the working
  directory was read instead, without an error.
  - HDF5, NetCDF and text DXF are read from streams, TAR members and compressed files (`.h5.gz`).
  - CDF raises `ReadError` for these, because its library only opens paths.
- **DXF files can be closed.** `with open_iterable("drawing.dxf")` raised `AttributeError` at the end.
