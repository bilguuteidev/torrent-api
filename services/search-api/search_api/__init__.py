"""search-api: internal, stateless ranked torrent shortlist service.

This service is reachable only on the private service network. Its magnet
URLs and info hashes are internal implementation details for the media API
and torrent worker; they are never forwarded to a browser and never logged.
"""
