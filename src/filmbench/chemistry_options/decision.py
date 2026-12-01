from ..semantics import count, outcome


def filter_trays(rows, projection, frames):
    blocked = {row['tray'] for row in rows if row['lab'] == projection['lab'] and not row['available']}
    accepted = {}
    rejected = {}
    for cycle in rows:
        if cycle['process'] not in projection['steps'] or cycle['lab'] != projection['lab']:
            continue
        key = cycle['id']
        if cycle['tray'] in blocked or cycle['turnaround'] <= 0:
            rejected[key] = 'tray_unavailable'
        elif cycle['frames'] < frames:
            rejected[key] = 'insufficient_tray_capacity'
        else:
            accepted[key] = cycle
    return accepted, rejected


def evaluate(rows, request, upstream, at):
    projection = upstream['process_graph']
    frames = count(request, 'frames', 36, lower=1, upper=120)
    allowed, rejected = filter_trays(rows, projection, frames)
    order = sorted(allowed,key=lambda key:(projection['steps'][allowed[key]['process']], allowed[key]['turnaround'], key))
    return outcome(order, reasons={**projection['reasons'], **rejected}, trays=allowed, width=projection['width'])
