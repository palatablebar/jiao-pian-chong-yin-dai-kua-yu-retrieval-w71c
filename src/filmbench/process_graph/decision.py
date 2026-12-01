from collections import defaultdict, deque

from ..semantics import outcome


def reach_paths(rows, origins, blocked, width):
    graph = defaultdict(set)
    for route in rows:
        if route['width'] != width:
            continue
        start, dest = route['origin'], route['target']
        if start in blocked or dest in blocked:
            continue
        graph[start].add(dest)
        if route['reversible']:
            graph[dest].add(start)
    pending = deque((start, 0) for start in origins)
    seen = dict(pending)
    while pending:
        key, distance = pending.popleft()
        for target in sorted(graph[key]):
            if target not in seen:
                seen[target] = distance + 1
                pending.append((target, distance + 1))
    return {key: value for key, value in seen.items() if value > 0}


def evaluate(rows, request, upstream, at):
    parsed = upstream['lab_aliases']
    paths = reach_paths(rows, parsed['items'], set(parsed['blocks']), parsed['width'])
    ordered = sorted(paths, key=lambda key: (paths[key], key))
    return outcome(ordered, reasons=parsed['reasons'], steps=paths, lab=parsed['lab'], width=parsed['width'])
