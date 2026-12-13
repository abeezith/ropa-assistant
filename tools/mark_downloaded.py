"""CI helper: mark files in a folder as 'downloaded from the internet' (Zone.Identifier stream, Windows only).

The top-level exe is left unmarked: on a real PC the user has already clicked "Run" on the download
warning, and on a headless CI runner that warning would wait forever.
"""
import os
import sys

n = 0
for d, _, files in os.walk(sys.argv[1]):
    for f in files:
        if d == sys.argv[1] and f.lower().endswith(".exe"):
            continue
        with open(os.path.join(d, f) + ":Zone.Identifier", "w") as fh:
            fh.write("[ZoneTransfer]\nZoneId=3\n")
        n += 1
print("marked", n, "files")
