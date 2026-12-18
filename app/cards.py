from __future__ import annotations

import secrets
import time

CHARSETS = {
    "digits": "23456789",
    "lower": "abcdefghjkmnpqrstuvwxyz",
    "mixed": "abcdefghjkmnpqrstuvwxyz23456789",
    "upper": "ABCDEFGHJKLMNPQRSTUVWXYZ23456789",
}


def new_batch_id() -> str:
    return time.strftime("%m%d%H%M") + secrets.token_hex(2)


def make_codes(count: int, length: int, charset: str, prefix: str, taken: set[str]) -> list[str]:
    alphabet = CHARSETS.get(charset, CHARSETS["mixed"])
    out: list[str] = []
    seen = set(taken)
    tries = 0
    while len(out) < count:
        tries += 1
        if tries > count * 50:
            raise ValueError("cannot generate enough unique codes; use a longer length")
        code = prefix + "".join(secrets.choice(alphabet) for _ in range(length))
        if code in seen:
            continue
        seen.add(code)
        out.append(code)
    return out
