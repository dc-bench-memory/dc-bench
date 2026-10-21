"""Domain registry: the compiled spec domains.

A domain is two files under specs/<key>/ (see specs/README.md). The compiler
turns them into one object per task, which is what everything downstream
consumes. The hand-written domains that predate the compiler are in legacy/,
out of the registry.
"""

import compiler
import specload

ALL = {key: key for key in specload.domains()}


def tasks(key):
    if key not in ALL:
        raise KeyError(f"no domain {key!r}; have {sorted(ALL)}")
    return compiler.compile_domain(key)


def get(key):
    return tasks(key)[0]


def get_task(key, task_id):
    for d in tasks(key):
        if d.SITE.get("task_id") == task_id:
            return d
    raise KeyError(f"{key}: no task {task_id!r}")


def uid(dom):
    """Site and task: what caches, seeds and case ids are keyed by."""
    return dom.SITE.get("uid", dom.SITE["key"])
