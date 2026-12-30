#!/usr/bin/env python3
"""The tiles as pictures: valid PNGs, and sent the way the terminal takes them."""
import base64
import os
import re
import struct
import sys
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import inbox_tiles as tiles  # noqa: E402


class TestTiles(unittest.TestCase):
    def pixel(self, png, x, y):
        size, at = struct.unpack(">I", png[16:20])[0], png.index(b"IDAT")
        rows = zlib.decompress(png[at + 4:at + 4 + struct.unpack(">I", png[at - 4:at])[0]])
        start = y * (4 * size + 1) + 1 + 4 * x
        return tuple(rows[start:start + 4])

    def test_a_round_square_with_or_without_a_ring(self):
        plain, picked, middle = tiles.png("#102030"), tiles.png("#102030", "#ff0000"), tiles.SIZE // 2
        for png in (plain, picked):
            self.assertEqual(self.pixel(png, middle, middle), (16, 32, 48, 255))
            self.assertEqual([self.pixel(png, *at)[3] for at in ((0, middle), (tiles.MARGIN + 1, tiles.MARGIN + 1))], [0, 0], "the gap, and the corner")
        self.assertEqual(self.pixel(plain, tiles.MARGIN + 3, middle), (16, 32, 48, 255))
        self.assertEqual(self.pixel(picked, tiles.MARGIN + 3, middle), (255, 0, 0, 255))

    def test_each_is_sent_in_pieces_under_its_own_number(self):
        pictures = [b"x" * 5000, b"y"]
        plain = tiles.sent(pictures, tmux=False)
        pieces = re.findall(r"\x1b_G([^;]*);([^\x1b]*)\x1b\\", plain)
        self.assertEqual([re.findall(r"i=(\d+)|m=(\d)", head) for head, _ in pieces],
                         [[(str(tiles.FIRST), ""), ("", "1")], [("", "0")], [(str(tiles.FIRST + 1), ""), ("", "0")]])
        self.assertEqual(base64.b64decode(pieces[0][1] + pieces[1][1]), pictures[0])
        self.assertEqual(int(tiles.colour(1)[1:], 16), tiles.FIRST + 1)
        through = tiles.sent(pictures, tmux=True)
        self.assertEqual("".join(x.replace("\x1b\x1b", "\x1b") for x in re.findall(r"\x1bPtmux;((?:\x1b\x1b|[^\x1b])*)\x1b\\", through)), plain)


if __name__ == "__main__":
    unittest.main()
