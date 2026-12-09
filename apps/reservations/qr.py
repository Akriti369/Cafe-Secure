"""Minimal zero-dependency ISO/IEC 18004 QR Code SVG generator (Byte mode, ECC Level L)."""

import base64
from io import BytesIO

# Version capacities (bytes) and Reed-Solomon block layouts for ECC Level L (Versions 1-6)
# (version, max_bytes, total_codewords, ec_per_block, group1_blocks, group1_data, group2_blocks, group2_data)
_VERSIONS = [
    (1, 17, 26, 7, 1, 19, 0, 0),
    (2, 32, 44, 10, 1, 34, 0, 0),
    (3, 53, 70, 15, 1, 55, 0, 0),
    (4, 78, 100, 20, 1, 80, 0, 0),
    (5, 106, 134, 26, 1, 108, 0, 0),
    (6, 134, 172, 18, 2, 68, 0, 0),
]

_ALIGNMENT_CENTERS = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
}

# GF(256) log/exp tables with primitive polynomial 0x11D
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        nxt = [0] * (len(poly) + 1)
        factor = _EXP[i]
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, factor)
        poly = nxt
    return poly


def _rs_remainder(data: list[int], ec_count: int) -> list[int]:
    gen = _rs_generator(ec_count)
    res = list(data) + [0] * ec_count
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data) :]


def _encode_data(payload: bytes) -> tuple[int, list[int]]:
    length = len(payload)
    spec = None
    for v in _VERSIONS:
        if length <= v[1]:
            spec = v
            break
    if spec is None:
        raise ValueError("QR payload exceeds supported length.")

    version, _, _, ec_per_block, g1_blocks, g1_data, g2_blocks, g2_data = spec
    total_data = g1_blocks * g1_data + g2_blocks * g2_data

    bits: list[int] = []

    def push(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push(0b0100, 4)  # Byte mode
    push(length, 8)
    for byte in payload:
        push(byte, 8)

    max_bits = total_data * 8
    terminator = min(4, max_bits - len(bits))
    push(0, terminator)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_bytes = [
        int("".join(str(b) for b in bits[i : i + 8]), 2)
        for i in range(0, len(bits), 8)
    ]
    pad = [0xEC, 0x11]
    idx = 0
    while len(data_bytes) < total_data:
        data_bytes.append(pad[idx % 2])
        idx += 1

    blocks_data: list[list[int]] = []
    blocks_ec: list[list[int]] = []
    offset = 0
    for count, size in ((g1_blocks, g1_data), (g2_blocks, g2_data)):
        for _ in range(count):
            blk = data_bytes[offset : offset + size]
            offset += size
            blocks_data.append(blk)
            blocks_ec.append(_rs_remainder(blk, ec_per_block))

    codewords: list[int] = []
    max_data_len = max(len(b) for b in blocks_data)
    for i in range(max_data_len):
        for blk in blocks_data:
            if i < len(blk):
                codewords.append(blk[i])
    for i in range(ec_per_block):
        for ec in blocks_ec:
            codewords.append(ec[i])

    return version, codewords


def _format_bits(mask: int) -> int:
    # ECC Level L = 01
    data = (0b01 << 3) | mask
    rem = data << 10
    gen = 0b10100110111
    for bit in range(14, 9, -1):
        if (rem >> bit) & 1:
            rem ^= gen << (bit - 10)
    return ((data << 10) | rem) ^ 0b101010000010010


def _build_matrix(version: int, codewords: list[int]) -> list[list[int]]:
    size = version * 4 + 17
    grid = [[None for _ in range(size)] for _ in range(size)]
    reserved = [[False for _ in range(size)] for _ in range(size)]

    def set_mod(r: int, c: int, val: int, lock: bool = True) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = val
            if lock:
                reserved[r][c] = True

    def place_finder(r0: int, c0: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    set_mod(r, c, 0)
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    set_mod(r, c, 1)
                else:
                    set_mod(r, c, 0)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    centers = _ALIGNMENT_CENTERS[version]
    for r in centers:
        for c in centers:
            if reserved[r][c]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = 1 if (abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)) else 0
                    set_mod(r + dr, c + dc, val)

    for i in range(8, size - 8):
        set_mod(6, i, 1 if i % 2 == 0 else 0)
        set_mod(i, 6, 1 if i % 2 == 0 else 0)

    set_mod(size - 8, 8, 1)

    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True

    data_bits = [(cw >> b) & 1 for cw in codewords for b in range(7, -1, -1)]
    bit_idx = 0
    up = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not reserved[r][c]:
                    bit = data_bits[bit_idx] if bit_idx < len(data_bits) else 0
                    bit_idx += 1
                    grid[r][c] = bit ^ (1 if (r + c) % 2 == 0 else 0)
        up = not up
        col -= 2

    fmt = _format_bits(0)
    for i in range(15):
        bit = (fmt >> i) & 1
        if i < 6:
            set_mod(i, 8, bit)
        elif i < 8:
            set_mod(i + 1, 8, bit)
        else:
            set_mod(size - 15 + i, 8, bit)

        if i < 8:
            set_mod(8, size - 1 - i, bit)
        elif i < 9:
            set_mod(8, 15 - i, bit)
        else:
            set_mod(8, 14 - i, bit)

    return [[1 if cell else 0 for cell in row] for row in grid]


def generate_qr_data_uri(text: str, module_px: int = 6, border: int = 3) -> str:
    """Return a CSP-safe data:image/svg+xml;base64 URI for the given URL/text."""
    version, codewords = _encode_data(text.encode("utf-8"))
    matrix = _build_matrix(version, codewords)
    n = len(matrix)
    dim = (n + border * 2) * module_px

    buf = BytesIO()
    buf.write(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" width="{dim}" height="{dim}" shape-rendering="crispEdges">'.encode(
            "ascii"
        )
    )
    buf.write(f'<rect width="{dim}" height="{dim}" fill="#FFFDF9"/>'.encode("ascii"))
    paths = []
    for r, row in enumerate(matrix):
        y = (r + border) * module_px
        for c, val in enumerate(row):
            if val:
                x = (c + border) * module_px
                paths.append(f"M{x},{y}h{module_px}v{module_px}h-{module_px}z")
    buf.write(f'<path d="{"".join(paths)}" fill="#174F43"/></svg>'.encode("ascii"))
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"
