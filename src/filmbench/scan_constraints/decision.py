from collections import defaultdict

from ..semantics import count, outcome


def scan_pool(rows, width, dpi):
    disabled = {row['scanner'] for row in rows if not row['online']}
    scans = defaultdict(list)
    for scanner in rows:
        if scanner['scanner'] not in disabled and scanner['width'] == width and scanner['max_dpi'] >= dpi:
            scans[scanner['process']].append(scanner)
    return {key: min(candidates,key=lambda s:(s['max_dpi'],s['scanner']))['scanner']
            for key,candidates in scans.items()}


def evaluate(rows, request, upstream, at):
    chemistry = upstream['chemistry_options']
    dpi = count(request, 'dpi', lower=100, upper=10000)
    pool = scan_pool(rows, chemistry['width'], dpi)
    picks, reasons = {}, dict(chemistry['reasons'])
    for key in chemistry['items']:
        cycle = chemistry['trays'][key]
        if cycle['process'] in pool:
            picks[key] = {'scanner': pool[cycle['process']], 'tray': cycle['tray'], 'process': cycle['process']}
        else:
            reasons[key] = 'scan_spec_not_supported'
    return outcome(picks, reasons=reasons, hands=picks, dpi=dpi)
