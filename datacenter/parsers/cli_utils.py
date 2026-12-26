import re
from typing import List


def convert_string_to_range(s: str) -> List[int]:
    """
    Convert a string containing individual numbers and ranges into a sorted list of integers.

    Supports simple numbers, comma-separated lists, and hyphenated ranges.

    Examples:
        >>> convert_string_to_range("0-2,20")
        [0, 1, 2, 20]
        >>> convert_string_to_range("51-54")
        [51, 52, 53, 54]
        >>> convert_string_to_range("10")
        [10]
    """
    return sum(
        (
            i if len(i) == 1 else list(range(i[0], i[1] + 1))
            for i in ([int(j) for j in item if j] for item in re.findall(r"(\d+),?(?:-(\d+))?", s))
        ),
        [],
    )


def convert_name_in_list(s: str) -> List[str]:
    """
    Expand a node/VM naming pattern into a list of full hostnames.

    Examples:
        >>> convert_name_in_list("caloba51")
        ['caloba51']
        >>> convert_name_in_list("caloba[51-54]")
        ['caloba51', 'caloba52', 'caloba53', 'caloba54']
        >>> convert_name_in_list("caloba10-12,20")
        ['caloba10', 'caloba11', 'caloba12', 'caloba20']
    """
    match = re.match(r"([a-zA-Z]+)", s)
    if not match:
        raise ValueError(f"Invalid VM name pattern: {s}")
    name: str = match.group(1)
    return [name + str(idx) for idx in convert_string_to_range(s)]


def parse_host_pattern(pattern: str) -> List[str]:
    """Alias for convert_name_in_list to provide standard parser naming."""
    return convert_name_in_list(pattern)
