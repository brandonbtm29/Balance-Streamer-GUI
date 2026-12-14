"""Turn one line from a balance's serial port into (status, value, unit)."""

import re

# The first number in the line, its sign (a space may come between them) and the unit right after it.
_reading_pattern = re.compile(r"([-+]?)\s*(\d+(?:\.\d+)?|\.\d+)\s*([a-zA-Z]+)?")


def parse_bonvoisin_response(response_str):
    """Bonvoisin, Lachoi and other balances that just send readings.

    The unit is the word right after the number. A Lachoi starts each line with a model letter
    ("T   +  275.956 g"): that letter is not the unit (2.1 and earlier showed "275.956 T").
    """
    match = _reading_pattern.search(response_str)
    if match:
        sign, digits, unit = match.groups()
        value = float(digits)
        if sign == "-":
            value = -value
        return "S", value, unit or "g"
    return None, None, None


mt_response_pattern = re.compile(r"S\s+([SD])\s+([ \-0-9\.]+)\s+([a-zA-Z]+)")


def parse_mt_sics_response(response_str):
    match = mt_response_pattern.search(response_str)
    if match:
        status, value_str, unit = match.groups()
        value = float(value_str.replace(" ", ""))
        return status, value, unit
    return None, None, None


ohaus_response_pattern = re.compile(r"([+-]?\s*[\d\.]+)\s+([a-zA-Z]+)")


def parse_ohaus_response(response_str):
    match = ohaus_response_pattern.search(response_str)
    if match:
        val_str, unit = match.groups()
        value = float(val_str.replace(" ", ""))
        return "S", value, unit
    return None, None, None
