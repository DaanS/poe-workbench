"""JSON cache files: atomic writes (an interrupted run never leaves a truncated file) and tolerant reads."""
import json
import os
import sys


def load(path):
    """The file's JSON object, or {} if it doesn't exist or can't be read (with a warning: it's only a cache)."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path) as f:
            return json.load(f)
    except (ValueError, OSError) as e:
        print('warning: ignoring unreadable cache %s (%s)' % (path, e), file=sys.stderr)
        return {}


def save(path, obj):
    """Write to a temporary file next to `path`, then rename it over `path`."""
    tmp = '%s.%d.tmp' % (path, os.getpid())
    with open(tmp, 'w') as f:
        json.dump(obj, f)
    os.replace(tmp, path)
