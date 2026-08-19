"""The torrent worker: the platform's stateful data plane.

It owns one long-lived torrent session, the EBS payload directory, file
selection, and the active HTTP Range streaming origin for the info hashes it
has claimed. See SYSTEM_DESIGN.md section 7.3.
"""
