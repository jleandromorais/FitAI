import pytest

from app.core.numbers import round1


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0.25, 0.3),  # round() do Python daria 0.2
        (2.25, 2.3),  # round() do Python daria 2.2
        (0.35, 0.4),
        (0.15, 0.2),
        (2.35, 2.4),
        (0.05, 0.1),
        (0.04, 0.0),
        (1100.04, 1100.0),
        (-0.25, -0.2),  # Math.round(-2.5) = -2 no Java
        (-2.35, -2.3),
        (0, 0.0),
    ],
)
def test_round1_is_half_up_like_java(value, expected):
    assert round1(value) == expected
