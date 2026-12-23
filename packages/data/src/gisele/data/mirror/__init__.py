"""Mirror jobs: fetch, validate, convert, upload, and return the
catalogue entries. Each job runs anywhere. The
caller publishes the catalogue once, so jobs running in parallel never race on
the index.
"""
