#!/usr/bin/env python3
"""Small real launcher child, passed as a file path through Donau drun."""
import json
import os
import socket
import time


def main():
    print(json.dumps(dict(
        host=socket.gethostname(), pid=os.getpid(),
        cpus=sorted(os.sched_getaffinity(0)),
        rank={key: os.environ[key] for key in (
            'OMPI_COMM_WORLD_RANK', 'PMI_RANK', 'PMIX_RANK') if key in os.environ},
        UCX_TLS=os.environ.get('UCX_TLS'))), flush=True)
    time.sleep(3)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
