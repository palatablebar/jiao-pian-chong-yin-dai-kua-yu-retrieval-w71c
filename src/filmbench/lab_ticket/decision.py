from ..semantics import outcome


def available_templates(rows):
    blocked = {template['process'] for template in rows if not template['active']}
    return {template['process']: template for template in rows if template['process'] not in blocked}


def evaluate(rows, request, upstream, at):
    station = upstream['scan_constraints']
    cards = available_templates(rows)
    reasons = dict(station['reasons'])
    for key in station['items']:
        choice = station['hands'][key]
        style = cards.get(choice['process'])
        if not style:
            reasons[key] = 'ticket_style_inactive'
            continue
        label = f"{style['prefix']}-{choice['scanner']}-{station['dpi']}"
        return outcome([key], reasons=reasons, label=label, desk=style['desk'], setup=choice)
    return outcome(reasons=reasons, label=None, desk='manual-intake')
