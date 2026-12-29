#!/usr/bin/env python3
"""Write the app as a Raspberry Pi runs it into a new folder. For pi/install.sh."""
import os
import sys

import push

out = sys.argv[1]
for name, data in dict(push.package(), **push.pi_package()).items():
    path = os.path.join(out, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
