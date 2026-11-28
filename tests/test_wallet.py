import pytest

from app.solana_wallet import is_valid_solana_address


@pytest.mark.parametrize(
    "address",
    [
        "11111111111111111111111111111111",
        "So11111111111111111111111111111111111111112",
    ],
)
def test_accepts_valid_solana_addresses(address):
    assert is_valid_solana_address(address)


@pytest.mark.parametrize(
    "address",
    [
        "",
        "not-a-wallet",
        "0" * 32,
        "1111111111111111111111111111111",
        "111111111111111111111111111111111111111111111",
    ],
)
def test_rejects_invalid_solana_addresses(address):
    assert not is_valid_solana_address(address)
