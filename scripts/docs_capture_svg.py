"""Format standalone SVGs from Rich terminal captures."""

import re


def size_terminal_svg(svg: str) -> str:
    """Keep the recorded canvas size and remove trailing whitespace."""
    canvas = svg.split('viewBox="', 1)[1]
    viewbox = canvas.partition('"')[0]
    width, height = viewbox.split()[2:]
    sized = svg.replace('<svg ', f'<svg width="{width}" height="{height}" ', 1)
    return re.sub(r'[ \t]+$', '', sized, flags=re.MULTILINE)
