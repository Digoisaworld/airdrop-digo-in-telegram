ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"

def is_valid_solana_address(value: str) -> bool:
    """Return True only when value is a base58 encoding of exactly 32 bytes."""
    value = value.strip()
    if not 32 <= len(value) <= 44:
        return False
    number = 0
    try:
        for char in value:
            number = number * 58 + ALPHABET.index(char)
    except ValueError:
        return False
    decoded = number.to_bytes((number.bit_length() + 7) // 8, "big") if number else b""
    leading_ones = len(value) - len(value.lstrip("1"))
    decoded = (b"\x00" * leading_ones) + decoded
    return len(decoded) == 32
