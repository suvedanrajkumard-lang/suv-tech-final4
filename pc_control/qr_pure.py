"""Pure-Python stdlib ISO/IEC 18004 QR Code generator (Byte mode, ECC Level M, Versions 1-7).
Zero external dependencies — safe for PyInstaller offline .exe builds.
Outputs: boolean matrix, SVG string, PNG bytes, PPM bytes (for Tkinter PhotoImage).
"""
import struct
import zlib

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

def _gf_mul(a, b):
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]

def _rs_gen_poly(nsym):
    g = [1]
    for i in range(nsym):
        ng = [0] * (len(g) + 1)
        root = _EXP[i]
        for j, coef in enumerate(g):
            ng[j] ^= coef
            ng[j + 1] ^= _gf_mul(coef, root)
        g = ng
    return g

def _rs_encode(data, nsym):
    gen = _rs_gen_poly(nsym)
    res = list(data) + [0] * nsym
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data):]

_VER_M = {
    1: (16, 10, 1, 16, 0, 0, []),
    2: (28, 16, 1, 28, 0, 0, [6, 18]),
    3: (44, 26, 1, 44, 0, 0, [6, 22]),
    4: (64, 18, 2, 32, 0, 0, [6, 26]),
    5: (86, 24, 2, 43, 0, 0, [6, 30]),
    6: (108, 16, 4, 27, 0, 0, [6, 34]),
    7: (124, 18, 4, 31, 0, 0, [6, 22, 38]),
}

def _select_version(byte_len):
    for ver in range(1, 8):
        if byte_len + 2 <= _VER_M[ver][0]:
            return ver
    raise ValueError(f"QR payload too long ({byte_len} bytes; max 122 bytes)")

def _encode_codewords(payload_bytes, ver):
    total_data_cw, ec_per_blk, g1_b, g1_d, g2_b, g2_d, _ = _VER_M[ver]
    bits = []
    def push(val, n):
        for i in range(n - 1, -1, -1):
            bits.append((val >> i) & 1)
    push(0b0100, 4)
    push(len(payload_bytes), 8)
    for b in payload_bytes:
        push(b, 8)
    max_bits = total_data_cw * 8
    push(0, min(4, max_bits - len(bits)))
    while len(bits) % 8 != 0:
        bits.append(0)
    data = bytearray()
    for i in range(0, len(bits), 8):
        val = 0
        for j in range(8):
            val = (val << 1) | bits[i + j]
        data.append(val)
    pads = (0xEC, 0x11)
    p_idx = 0
    while len(data) < total_data_cw:
        data.append(pads[p_idx & 1])
        p_idx += 1

    blocks, ec_blocks = [], []
    pos = 0
    for _ in range(g1_b):
        blk = bytes(data[pos:pos + g1_d]); pos += g1_d
        blocks.append(blk); ec_blocks.append(_rs_encode(blk, ec_per_blk))
    for _ in range(g2_b):
        blk = bytes(data[pos:pos + g2_d]); pos += g2_d
        blocks.append(blk); ec_blocks.append(_rs_encode(blk, ec_per_blk))

    out = []
    for i in range(max(len(b) for b in blocks)):
        for b in blocks:
            if i < len(b):
                out.append(b[i])
    for i in range(ec_per_blk):
        for eb in ec_blocks:
            out.append(eb[i])
    return out

def _format_bits_bch(ec_level_bits, mask_id):
    data = (ec_level_bits << 3) | mask_id
    d = data << 10
    poly = 0b10100110111
    for i in range(14, 9, -1):
        if (d >> i) & 1:
            d ^= poly << (i - 10)
    return ((data << 10) | (d & 0x3FF)) ^ 0b101010000010010

def _version_bits_bch(ver):
    if ver < 7:
        return 0
    d = ver << 12
    poly = 0b1111100100101
    for i in range(17, 11, -1):
        if (d >> i) & 1:
            d ^= poly << (i - 12)
    return (ver << 12) | (d & 0xFFF)

def _mask_bit(mask_id, r, c):
    if mask_id == 0: return (r + c) % 2 == 0
    if mask_id == 1: return r % 2 == 0
    if mask_id == 2: return c % 3 == 0
    if mask_id == 3: return (r + c) % 3 == 0
    if mask_id == 4: return ((r // 2) + (c // 3)) % 2 == 0
    if mask_id == 5: return ((r * c) % 2 + (r * c) % 3) == 0
    if mask_id == 6: return (((r * c) % 2 + (r * c) % 3) % 2) == 0
    return (((r + c) % 2 + (r * c) % 3) % 2) == 0

def _build_base_matrix(ver):
    size = 17 + 4 * ver
    grid = [[None] * size for _ in range(size)]
    func = [[False] * size for _ in range(size)]
    def set_f(r, c, val):
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = bool(val); func[r][c] = True
    def place_finder(top, left):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if 0 <= r < size and 0 <= c < size:
                    on = (0 <= dr <= 6 and 0 <= dc <= 6) and (dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4))
                    set_f(r, c, on)
    place_finder(0, 0); place_finder(0, size - 7); place_finder(size - 7, 0)
    for r0 in _VER_M[ver][6]:
        for c0 in _VER_M[ver][6]:
            if func[r0][c0]: continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    set_f(r0 + dr, c0 + dc, abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0))
    for i in range(8, size - 8):
        if not func[6][i]: set_f(6, i, i % 2 == 0)
        if not func[i][6]: set_f(i, 6, i % 2 == 0)
    set_f(4 * ver + 9, 8, True)
    for i in range(9):
        if not func[8][i]: set_f(8, i, False)
        if not func[i][8]: set_f(i, 8, False)
    for i in range(8):
        if not func[8][size - 1 - i]: set_f(8, size - 1 - i, False)
        if not func[size - 1 - i][8]: set_f(size - 1 - i, 8, False)
    if ver >= 7:
        vbits = _version_bits_bch(ver)
        for i in range(18):
            bit = bool((vbits >> i) & 1)
            a, b = size - 11 + (i % 3), i // 3
            set_f(a, b, bit); set_f(b, a, bit)
    return grid, func

def _apply_format(grid, size, mask_id):
    fmt = _format_bits_bch(0b00, mask_id)
    for i in range(6): grid[8][i] = bool((fmt >> (14 - i)) & 1)
    grid[8][7] = bool((fmt >> 8) & 1)
    grid[8][8] = bool((fmt >> 7) & 1)
    grid[7][8] = bool((fmt >> 6) & 1)
    for i in range(6): grid[5 - i][8] = bool((fmt >> (5 - i)) & 1)
    for i in range(7): grid[size - 1 - i][8] = bool((fmt >> (14 - i)) & 1)
    for i in range(8): grid[8][size - 8 + i] = bool((fmt >> (7 - i)) & 1)

def _penalty_score(grid, size):
    score = 0
    for r in range(size):
        run, prev = 1, grid[r][0]
        for c in range(1, size):
            if grid[r][c] == prev: run += 1
            else:
                if run >= 5: score += run - 2
                prev, run = grid[r][c], 1
        if run >= 5: score += run - 2
    for c in range(size):
        run, prev = 1, grid[0][c]
        for r in range(1, size):
            if grid[r][c] == prev: run += 1
            else:
                if run >= 5: score += run - 2
                prev, run = grid[r][c], 1
        if run >= 5: score += run - 2
    for r in range(size - 1):
        for c in range(size - 1):
            v = grid[r][c]
            if grid[r][c+1] == v and grid[r+1][c] == v and grid[r+1][c+1] == v:
                score += 3
    p1 = (True, False, True, True, True, False, True, False, False, False, False)
    p2 = (False, False, False, False, True, False, True, True, True, False, True)
    for r in range(size):
        row = tuple(grid[r])
        for c in range(size - 10):
            seg = row[c:c+11]
            if seg == p1 or seg == p2: score += 40
    for c in range(size):
        col = tuple(grid[r][c] for r in range(size))
        for r in range(size - 10):
            seg = col[r:r+11]
            if seg == p1 or seg == p2: score += 40
    dark = sum(1 for r in range(size) for c in range(size) if grid[r][c])
    score += int(abs((dark * 100.0) / (size * size) - 50) // 5) * 10
    return score

def encode_qr_matrix(text):
    payload = text.encode("utf-8")
    ver = _select_version(len(payload))
    size = 17 + 4 * ver
    cw = _encode_codewords(payload, ver)
    data_bits = [(b >> i) & 1 for b in cw for i in range(7, -1, -1)]
    base, func = _build_base_matrix(ver)
    bit_idx, upward, c = 0, True, size - 1
    while c > 0:
        if c == 6: c -= 1
        for r in (range(size - 1, -1, -1) if upward else range(size)):
            for dc in (0, -1):
                cc = c + dc
                if not func[r][cc]:
                    base[r][cc] = bool(data_bits[bit_idx]) if bit_idx < len(data_bits) else False
                    bit_idx += 1
        c -= 2; upward = not upward
    best_grid, best_score = None, 10**9
    for mask_id in range(8):
        g = [row[:] for row in base]
        for r in range(size):
            for col in range(size):
                if not func[r][col] and _mask_bit(mask_id, r, col):
                    g[r][col] = not g[r][col]
        _apply_format(g, size, mask_id)
        sc = _penalty_score(g, size)
        if sc < best_score:
            best_score, best_grid = sc, g
    return best_grid

def qr_svg(text, box_px=240, border=4, fg="#050912", bg="#FFFFFF"):
    mat = encode_qr_matrix(text)
    n = len(mat)
    total = n + border * 2
    cmds = [f'M{c + border},{r + border}h1v1h-1z' for r in range(n) for c in range(n) if mat[r][c]]
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'width="{box_px}" height="{box_px}" shape-rendering="crispEdges">'
        f'<rect width="{total}" height="{total}" fill="{bg}"/>'
        f'<path fill="{fg}" d="{"".join(cmds)}"/></svg>'
    )

def qr_png_bytes(text, scale=8, border=4):
    mat = encode_qr_matrix(text)
    n = len(mat)
    dim = (n + border * 2) * scale
    raw = bytearray()
    for r in range(-border, n + border):
        line = bytearray([0])
        if 0 <= r < n:
            row = mat[r]
            for c in range(-border, n + border):
                line.extend([0 if (0 <= c < n and row[c]) else 255] * scale)
        else:
            line.extend([255] * dim)
        for _ in range(scale):
            raw.extend(line)
    def chunk(ctype, data):
        return struct.pack("!I", len(data)) + ctype + data + struct.pack("!I", zlib.crc32(ctype + data) & 0xFFFFFFFF)
    ihdr = struct.pack("!IIBBBBB", dim, dim, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")

def qr_ppm_bytes(text, scale=5, border=3):
    mat = encode_qr_matrix(text)
    n = len(mat)
    dim = (n + border * 2) * scale
    out = bytearray(f"P6\n{dim} {dim}\n255\n".encode("ascii"))
    black = b"\x05\x09\x12" * scale
    white = b"\xff\xff\xff" * scale
    full_white = white * (n + border * 2)
    for r in range(-border, n + border):
        if 0 <= r < n:
            row_bytes = bytearray()
            row = mat[r]
            for c in range(-border, n + border):
                row_bytes.extend(black if (0 <= c < n and row[c]) else white)
            for _ in range(scale):
                out.extend(row_bytes)
        else:
            for _ in range(scale):
                out.extend(full_white)
    return bytes(out)
