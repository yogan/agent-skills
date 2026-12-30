"""The year's tiles as pictures, for terminals that speak Kitty's graphics protocol, through tmux too.

Each kind of tile is one small picture, sent once and then written like text: a placeholder character for each of the
two cells it covers, whose combining marks say which part of the picture that is and whose colour says which picture.
So a tile moves, is clicked and goes like any other text, and only the terminal knows that it is a picture.
https://sw.kovidgoyal.net/kitty/graphics-protocol/#unicode-placeholders
"""
import base64
import struct
import zlib

SIZE, MARGIN, CORNER, RING = 80, 5, 14, 11      # pixels; the terminal scales it to its cells
FIRST = 0x4D5201                # the pictures' ids, unlikely to be another program's
PLACE = "\U0010eeee\u0305\u0305\U0010eeee\u0305\u030d"       # row 0 column 0, row 0 column 1


def _rgb(colour):
    return bytes.fromhex(colour[1:])


def _inside(x, y, edge):
    """How much of the pixel is in a square with round corners, `edge` pixels inside the picture: 0 to 1."""
    half, corner = SIZE / 2 - edge, max(1, CORNER + MARGIN - edge)
    dx, dy = (abs(v + 0.5 - SIZE / 2) - half + corner for v in (x, y))
    away = (max(dx, 0) ** 2 + max(dy, 0) ** 2) ** 0.5 + min(max(dx, dy), 0) - corner
    return min(1, max(0, 0.5 - away))


def png(colour, ring=None):
    """A tile of this colour, "#rrggbb", with a `ring` of another around it."""
    fill, edge, rows = _rgb(colour), _rgb(ring or colour), []
    for y in range(SIZE):
        row = bytearray(1)                       # no filter
        for x in range(SIZE):
            inner = _inside(x, y, MARGIN + RING) if ring else 1
            row += bytes(round(a * inner + b * (1 - inner)) for a, b in zip(fill, edge, strict=True))
            row.append(round(255 * _inside(x, y, MARGIN)))
        rows.append(bytes(row))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


def sent(pictures, tmux):
    """What to write to the terminal for it to know `pictures`, a list of PNGs: the first has the number 0."""
    said = ""
    for n, data in enumerate(pictures):
        data = base64.b64encode(data).decode()
        for at in range(0, len(data), 4096):     # no longer piece is allowed
            head = f"a=T,U=1,i={FIRST + n},c=2,r=1,f=100,q=2," if not at else "q=2,"
            one = f"\x1b_G{head}m={int(at + 4096 < len(data))};{data[at:at + 4096]}\x1b\\"
            said += "\x1bPtmux;" + one.replace("\x1b", "\x1b\x1b") + "\x1b\\" if tmux else one
    return said


def colour(n):
    """The colour in which `PLACE` shows picture `n`."""
    return f"#{FIRST + n:06x}"
