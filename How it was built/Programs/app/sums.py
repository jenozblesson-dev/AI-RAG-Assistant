"""Sums that the app works out itself, from a table in a document. Gemma often got them wrong.

No rate or limit is written here. Each one is read from the passage that the search found.
"""
import re
from collections import namedtuple

Sum = namedtuple("Sum", "total text source")

POUNDS = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*pounds", re.IGNORECASE)
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def charge(question, pieces):
    """The charge on the amount in the question, band by band, from the first table of bands in the passages.

    A table of bands has rows with "From (pounds)", "To (pounds)" and a rate in % for each product. The question must
    give one amount in pounds and name one of the products. Otherwise the answer is None, and nothing is worked out.
    """
    amounts = {float(found.replace(",", "")) for found in POUNDS.findall(question)}
    for piece in pieces:
        bands = _bands(piece["text"])
        product = _named(question, sorted({name for _, _, rates in bands for name in rates}))
        if bands and product and len(amounts) == 1:
            amount, lines, total = amounts.pop(), [], 0
            for start, end, rates in bands:
                part = min(amount, end) - start
                if part > 0 and product in rates:
                    total += part * rates[product] / 100
                    lines.append(f"{'Next' if lines else 'First'} {_money(part)} pounds at {rates[product]:.2f}%: "
                                 f"{_money(part * rates[product] / 100)} pounds")
            an = "an" if product[0] in "AEIO" else "a"
            first = f"The {piece['section'].lower()} on {_money(amount)} pounds in {an} {product} is {_money(total)} pounds."
            return Sum(round(total, 2), "\n".join([first, "", *lines]), piece)
    return None


def _bands(text):
    """Each row as (from, to, {product: rate}). A row without an upper limit goes on without end."""
    bands = []
    for line in text.splitlines():
        cells = dict(cell.split(": ", 1) for cell in line.split("; ") if ": " in cell)
        start = next((value for name, value in cells.items() if name.lower().startswith("from")), None)
        end = next((value for name, value in cells.items() if name.lower().startswith("to")), None)
        rates = {name: float(value[:-1]) for name, value in cells.items() if re.fullmatch(r"\d+(?:\.\d+)?%", value)}
        if start and end and rates and NUMBER.fullmatch(start):
            bands.append((_number(start), _number(end) if NUMBER.fullmatch(end) else float("inf"), rates))
    return bands


def _named(question, products):
    """The one product that the question names, by a word of its name."""
    asked = set(re.findall(r"[a-z]+", question.lower()))
    shared = {product: len(asked & set(re.findall(r"[a-z]+", product.lower())) - {"and"}) for product in products}
    most = max(shared.values(), default=0)
    best = [product for product, count in shared.items() if count == most]
    return best[0] if most and len(best) == 1 else None


def _number(text):
    return float(text.replace(",", ""))


def _money(amount):
    return f"{amount:,.0f}" if round(amount, 2) == int(amount) else f"{amount:,.2f}"
