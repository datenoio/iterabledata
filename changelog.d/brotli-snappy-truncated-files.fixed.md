- **Truncated Brotli and Snappy files are errors.** The data ended without an error at the break, so records were lost.
  Both codecs raise `EOFError` now, as gzip does. Snappy has no end marker, so a file that breaks off exactly between
  two chunks still looks complete.
