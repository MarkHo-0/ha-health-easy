from __future__ import annotations

from collections.abc import Iterator


def manufacturer_blocks(
    manufacturer_data: dict[int, bytes],
) -> Iterator[bytes]:
    for company_id, payload in manufacturer_data.items():
        yield bytes((company_id & 0xFF, (company_id >> 8) & 0xFF)) + bytes(payload)
        yield bytes(payload)


def matches_device_advertisement(
    manufacturer_data: dict[int, bytes],
    *,
    expected_category: int,
    expected_subtype: int,
    expected_name: str,
    advertised_name: str | None,
) -> bool:
    if advertised_name and expected_name not in advertised_name.casefold():
        return False

    for block in manufacturer_blocks(manufacturer_data):
        if len(block) < 8 or block[0] not in (0xAC, 0xCA):
            continue
        category = (block[1] >> 4) & 0x07
        subtype = block[1] & 0x0F
        if category == expected_category and subtype == expected_subtype:
            return True
    return False
