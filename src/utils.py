from typing import NamedTuple


def convert(value: float, num_books: int = 1, from_ratio=0.6, to_ratio=0.8, charge=1.19):
    ratio = to_ratio / from_ratio

    return value * ratio + num_books * charge * (ratio - 1)


class Link(NamedTuple):
    url: str
    text: str
