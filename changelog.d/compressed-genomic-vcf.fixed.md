- **`open_iterable()` reads genomic VCF compressed with bgzip (`.vcf.gz`) and compressed SAM (`.sam.gz`).** Both
  failed with `requires a filename (stream not supported)`, although a filename was given.
  - SAM can be compressed with gzip or bgzip. pysam cannot read genomic VCF compressed with plain gzip: the error
    says to compress it with bgzip.
  - BCF, BAM and CRAM files that are compressed again, and files with another codec such as `.vcf.bz2`, are still
    not supported. The error says to decompress them.
- **SAM and BAM streams raise `ValueError`.** They were never supported, but they gave no records and no error.
