"""CI helper: mark every file in a folder as 'downloaded from the internet' (Zone.Identifier stream, Windows only)."""
import os
import sys

n = 0
for d, _, files in os.walk(sys.argv[1]):
    for f in files:
        with open(os.path.join(d, f) + ":Zone.Identifier", "w") as fh:
            fh.write("[ZoneTransfer]\nZoneId=3\n")
        n += 1
print("marked", n, "files")
