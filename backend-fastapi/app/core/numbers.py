"""Aritmética compartilhada pela API (D12): arredondamento idêntico ao do Spring."""

import math


def round1(value: float) -> float:
    """`Math.round(x * 10.0) / 10.0` do Java: 1 casa, meio para cima (half-up).

    O `round()` do Python arredonda para o par mais próximo (banker's) e daria 0.2 para 0.25;
    o Java dá 0.3. Toda a API usa esta função única, nunca `round()`.
    """
    return math.floor(value * 10 + 0.5) / 10
