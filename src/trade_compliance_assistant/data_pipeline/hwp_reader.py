"""HWP 5 파일의 본문 문단을 읽습니다.

HWP 5 는 OLE 복합 파일입니다. BodyText/SectionN 스트림(압축)의 문단 텍스트 레코드만 읽습니다.
외부 패키지를 추가하지 않으려고 필요한 만큼만 구현했습니다.
"""

import zlib

import struct

END = 0xFFFFFFFE


class Ole:
    def __init__(self, path):
        self.d = open(path, "rb").read()
        d = self.d
        self.ss = 1 << struct.unpack_from("<H", d, 30)[0]
        nfat = struct.unpack_from("<I", d, 44)[0]
        dirstart = struct.unpack_from("<I", d, 48)[0]
        self.cutoff = struct.unpack_from("<I", d, 56)[0]
        minifat_start = struct.unpack_from("<I", d, 60)[0]
        difat_start, ndifat = struct.unpack_from("<II", d, 68)
        difat = list(struct.unpack_from("<109I", d, 76))
        s = difat_start
        for _ in range(ndifat):
            vals = struct.unpack(f"<{self.ss // 4}I", self.sector(s))
            difat += vals[:-1]
            s = vals[-1]
        self.fat = []
        for s in difat[:nfat]:
            self.fat += struct.unpack(f"<{self.ss // 4}I", self.sector(s))
        raw = self.chain(dirstart)
        self.entries = []
        for i in range(0, len(raw), 128):
            e = raw[i:i + 128]
            n = struct.unpack_from("<H", e, 64)[0]
            name = e[:max(n - 2, 0)].decode("utf-16-le")
            typ = e[66]
            left, right, child = struct.unpack_from("<III", e, 68)
            start, size = struct.unpack_from("<II", e, 116)
            self.entries.append((name, typ, left, right, child, start, size))
        self.mini = self.chain(self.entries[0][5])
        mf = self.chain(minifat_start) if minifat_start != END else b""
        self.minifat = list(struct.unpack(f"<{len(mf) // 4}I", mf))
        self.paths = {}
        self._walk(self.entries[0][4], "")

    def sector(self, n):
        off = (n + 1) * self.ss
        return self.d[off:off + self.ss]

    def chain(self, s):
        out = []
        while s < 0xFFFFFFFA:
            out.append(self.sector(s))
            s = self.fat[s]
        return b"".join(out)

    def _walk(self, i, prefix):
        if i >= len(self.entries):
            return
        name, typ, left, right, child, start, size = self.entries[i]
        self._walk(left, prefix)
        self._walk(right, prefix)
        if typ == 1:
            self._walk(child, prefix + name + "/")
        else:
            self.paths[prefix + name] = i

    def read(self, path):
        name, typ, left, right, child, start, size = self.entries[self.paths[path]]
        if size >= self.cutoff:
            return self.chain(start)[:size]
        out, s = [], start
        while s < 0xFFFFFFFA:
            out.append(self.mini[s * 64:(s + 1) * 64])
            s = self.minifat[s]
        return b"".join(out)[:size]


PARA_TEXT = 67                                                      # HWP 레코드 태그: 문단의 글자
CHAR_CONTROLS = (0, 10, 13, 24, 25, 26, 27, 28, 29, 30, 31)         # 한 글자짜리 제어 문자. 나머지 제어 문자는 8글자


def decode_paragraph(data: bytes) -> str:
    raw = data.decode("utf-16-le", errors="ignore")
    out, i = [], 0

    while i < len(raw):
        code = ord(raw[i])

        if code < 32:
            i += 1 if code in CHAR_CONTROLS else 8
            out.append(" ")
        else:
            out.append(raw[i])
            i += 1
    return "".join(out).strip()


def read_paragraphs(path) -> list[str]:
    """본문의 비어 있지 않은 문단을 순서대로 돌려준다 (표 안의 칸도 문단이다)."""
    ole = Ole(path)
    compressed = ole.read("FileHeader")[36] & 1
    sections = sorted((name for name in ole.paths if name.startswith("BodyText/")),
                      key=lambda name: int(name.rsplit("Section", 1)[1]))
    paragraphs = []

    for name in sections:
        data = ole.read(name)

        if compressed:
            data = zlib.decompress(data, -15)
        position = 0

        while position + 4 <= len(data):
            header = struct.unpack_from("<I", data, position)[0]
            tag, size = header & 0x3FF, header >> 20
            position += 4

            if size == 0xFFF:                                       # 긴 레코드는 다음 4바이트가 크기
                size = struct.unpack_from("<I", data, position)[0]
                position += 4

            if tag == PARA_TEXT and (text := decode_paragraph(data[position:position + size])):
                paragraphs.append(text)
            position += size
    return paragraphs
