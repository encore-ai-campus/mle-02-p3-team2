"""HWP 5 파일의 본문 문단을 읽습니다.

HWP 5 는 OLE 복합 파일입니다. BodyText/SectionN 스트림(압축)의 문단 텍스트 레코드만 읽습니다.
외부 패키지를 추가하지 않으려고 필요한 만큼만 구현했습니다.
"""

import zlib                                                                                      # 압축된 HWP 본문 스트림 해제

import struct                                                                                    # 바이너리 헤더를 리틀 엔디언 정수와 튜플로 해석
from pathlib import Path                                                                         # 파일 경로 타입 표기

END = 0xFFFFFFFE                                                                                 # OLE 체인에서 끝·특수 섹터 번호로 사용하는 센티넬


# ==============================================================
# HWP 5의 기반인 OLE 파일에서 경로별 스트림 바이트를 읽는 최소 파서
# ==============================================================
class Ole:

                                                                                                 # ==============================================================
                                                                                                 # 파싱 후 객체가 보유하는 바이너리·섹터·경로 상태
                                                                                                 # ==============================================================
    d: bytes                                                                                     # 파일 전체를 보유해 섹터 번호로 원본 바이트를 읽음
    ss: int                                                                                      # OLE 헤더에서 계산한 섹터의 바이트 길이
    cutoff: int                                                                                  # 일반 FAT와 MiniFAT 스트림을 가르는 크기 기준
    fat: list[int]                                                                               # 일반 섹터의 다음 섹터 번호
    entries: list[tuple[str, int, int, int, int, int, int]]                                      # 이름·종류·트리 인덱스·시작 섹터·길이
    mini: bytes                                                                                  # Root Entry가 가리키는 미니 스트림 저장소
    minifat: list[int]                                                                           # 작은 스트림의 다음 미니 섹터 번호
    paths: dict[str, int]                                                                        # 스트림 경로에서 디렉터리 엔트리 인덱스로의 맵

                                                                                                 # ==============================================================
                                                                                                 # 파일 헤더·섹터 배치·디렉터리 엔트리를 읽고 스트림 탐색 구조를 준비
                                                                                                 # OLE 섹터 체인은 FAT, 작은 스트림은 Root의 미니 스트림과 MiniFAT를 이용한다.
                                                                                                 # ==============================================================
    def __init__(self, path: str | Path) -> None:
        self.d = open(path, "rb").read()                                                         # OLE 복합 파일 원본을 바이너리 모드로 메모리에 읽음
        d = self.d                                                                               # 헤더 해석에서 반복 사용할 원본 바이트 별칭
        self.ss = 1 << struct.unpack_from("<H", d, 30)[0]                                        # 헤더의 지수값을 비트 이동으로 섹터 바이트 수로 변환
        nfat = struct.unpack_from("<I", d, 44)[0]                                                # FAT에 포함된 섹터 수
        dirstart = struct.unpack_from("<I", d, 48)[0]                                            # 디렉터리 엔트리 체인의 첫 섹터
        self.cutoff = struct.unpack_from("<I", d, 56)[0]                                         # 스트림 크기 기준으로 일반 섹터·미니 섹터 경로를 선택
        minifat_start = struct.unpack_from("<I", d, 60)[0]                                       # MiniFAT 체인의 시작 섹터
        difat_start, ndifat = struct.unpack_from("<II", d, 68)                                   # 추가 DIFAT 체인의 시작 섹터와 길이
        difat = list(struct.unpack_from("<109I", d, 76))                                         # 헤더 안에 바로 저장된 FAT 섹터 번호 목록
        s = difat_start                                                                          # 추가 DIFAT 체인을 따라갈 현재 섹터
        for _ in range(ndifat):                                                                  # 헤더 뒤에 연결된 추가 DIFAT 섹터를 순서대로 읽음
            vals = struct.unpack(f"<{self.ss // 4}I", self.sector(s))                            # DIFAT 섹터의 FAT 번호와 다음 DIFAT 번호를 정수로 해석
            difat += vals[:-1]                                                                   # 마지막 연결 번호를 제외한 FAT 섹터 번호를 누적
            s = vals[-1]                                                                         # 체인 마지막 항목을 다음 DIFAT 섹터로 사용
        self.fat = []                                                                            # 일반 스트림에서 현재 섹터의 다음 번호를 조회할 배열
        for s in difat[:nfat]:                                                                   # 헤더가 선언한 FAT 섹터만 실제 FAT 맵으로 확장
            self.fat += struct.unpack(f"<{self.ss // 4}I", self.sector(s))                       # 헤더가 지정한 FAT 섹터에서 다음 섹터 맵을 읽어 누적
        raw = self.chain(dirstart)                                                               # 디렉터리 스트림의 섹터 체인을 원시 바이트로 결합
        self.entries = []                                                                        # 이름·형제와 자식 인덱스·시작 섹터·길이의 디렉터리 목록
        for i in range(0, len(raw), 128):                                                        # 디렉터리 스트림을 고정 크기 레코드 단위로 순회
            e = raw[i:i + 128]                                                                   # OLE 디렉터리 레코드 하나의 고정 128바이트 구간
            n = struct.unpack_from("<H", e, 64)[0]                                               # UTF-16 이름 길이 필드(종단 널 포함)
            name = e[:max(n - 2, 0)].decode("utf-16-le")                                         # 길이에서 널 종단을 제외하고 이름을 디코딩
            typ = e[66]                                                                          # 스토리지·스트림 등 디렉터리 항목 종류
            left, right, child = struct.unpack_from("<III", e, 68)                               # 정렬 트리의 형제·하위 항목 인덱스
            start, size = struct.unpack_from("<II", e, 116)                                      # 스트림 데이터 시작 섹터와 원래 바이트 길이
            self.entries.append((name, typ, left, right, child, start, size))                    # 디렉터리 항목의 필요한 필드를 순서대로 저장
        self.mini = self.chain(self.entries[0][5])                                               # Root Entry의 일반 FAT 체인에서 미니 스트림 저장 영역 복원
        mf = self.chain(minifat_start) if minifat_start != END else b""                          # MiniFAT 시작이 없으면 빈 바이트로 처리
        self.minifat = list(struct.unpack(f"<{len(mf) // 4}I", mf))                              # MiniFAT 바이트를 32비트 다음 섹터 번호 배열로 변환
        self.paths = {}                                                                          # 읽을 때 쓰는 스트림 경로에서 엔트리 인덱스로의 맵
        self._walk(self.entries[0][4], "")                                                       # Root의 하위 트리를 순회해 전체 스트림 경로 인덱싱

                                                                                                 # ==============================================================
                                                                                                 # OLE 헤더 섹터를 건너 계산한 오프셋에서 일반 섹터 하나를 반환
                                                                                                 # ==============================================================
    def sector(self, n: int) -> bytes:
        off = (n + 1) * self.ss                                                                  # 헤더 뒤에서 0부터 시작하는 섹터 번호를 파일 오프셋으로 변환
        return self.d[off:off + self.ss]                                                         # 섹터 범위의 원본 바이트를 반환

                                                                                                 # ==============================================================
                                                                                                 # FAT에서 다음 섹터 번호를 따라가며 논리 스트림을 이어 붙임
                                                                                                 # ==============================================================
    def chain(self, s: int) -> bytes:
        out = []                                                                                 # 섹터 체인 순서대로 복원할 바이트 조각 목록
        while s < 0xFFFFFFFA:                                                                    # 예약 센티넬에 도달할 때까지 일반 섹터 체인 추적
            out.append(self.sector(s))                                                           # 현재 섹터 바이트를 결과 조각에 추가
            s = self.fat[s]                                                                      # FAT를 조회해 다음 섹터 번호로 이동
        return b"".join(out)                                                                     # 체인 조각을 하나의 논리 스트림 바이트로 결합

                                                                                                 # ==============================================================
                                                                                                 # 디렉터리 형제·자식 엔트리를 재귀로 탐색해 이름 경로를 인덱싱
                                                                                                 # ==============================================================
    def _walk(self, i: int, prefix: str) -> None:
        if i >= len(self.entries):
            return                                                                               # 잘못되거나 끝을 가리키는 인덱스는 추가 탐색 없이 종료
        name, typ, left, right, child, start, size = self.entries[i]                             # 현재 엔트리의 이름·종류·연결 인덱스를 지역 변수로 분해
        self._walk(left, prefix)                                                                 # 같은 부모 아래 왼쪽 형제 엔트리를 먼저 방문
        self._walk(right, prefix)                                                                # 같은 부모 아래 오른쪽 형제 엔트리를 방문
        if typ == 1:                                                                             # 스토리지 엔트리는 경로에 이름을 붙이고 하위 엔트리 탐색
            self._walk(child, prefix + name + "/")                                               # 폴더 이름을 경로 앞부분에 붙여 자식 스트림 탐색
        else:
            self.paths[prefix + name] = i                                                        # 스트림 전체 경로를 해당 디렉터리 항목 인덱스에 연결

                                                                                                 # ==============================================================
                                                                                                 # 경로를 받아 스트림 길이에 맞게 일반 또는 미니 섹터 체인에서 바이트를 복원
                                                                                                 # ==============================================================
    def read(self, path: str) -> bytes:
        name, typ, left, right, child, start, size = self.entries[self.paths[path]]              # 경로 인덱스를 통해 요청 스트림의 시작 섹터와 크기 확인
        if size >= self.cutoff:                                                                  # 기준 이상 스트림은 일반 FAT, 작은 스트림은 MiniFAT 사용
            return self.chain(start)[:size]                                                      # 일반 FAT 체인에서 실제 스트림 길이만 잘라 반환
        out, s = [], start                                                                       # 미니 섹터 조각 목록과 첫 미니 섹터 번호
        while s < 0xFFFFFFFA:                                                                    # 미니 스트림 체인 종료 표지 전까지 데이터를 모음
            out.append(self.mini[s * 64:(s + 1) * 64])                                           # Root 미니 스트림에서 현재 64바이트 조각 추출
            s = self.minifat[s]                                                                  # MiniFAT를 따라 다음 미니 섹터 번호로 이동
        return b"".join(out)[:size]                                                              # 연결한 미니 섹터를 원래 스트림 크기로 제한


PARA_TEXT = 67                                                                                   # HWP 레코드 태그: 문단의 글자
CHAR_CONTROLS = (0, 10, 13, 24, 25, 26, 27, 28, 29, 30, 31)                                      # 한 글자짜리 제어 문자. 나머지 제어 문자는 8글자


# ==============================================================
# UTF-16LE 문단 레코드에서 제어 코드 길이를 반영해 표시용 텍스트만 추출
# ==============================================================
def decode_paragraph(data: bytes) -> str:
    raw = data.decode("utf-16-le", errors="ignore")                                              # 잘못된 UTF-16 조각은 건너뛰며 HWP 문단 텍스트 디코딩
    out, i = [], 0                                                                               # 표시 문자 목록과 원문에서 읽을 현재 문자 위치

    while i < len(raw):                                                                          # 문단 문자열 끝까지 일반 문자·제어 코드 단위로 탐색
        code = ord(raw[i])                                                                       # 유니코드 문자에서 HWP 제어 코드 판별용 정수값 추출

        if code < 32:                                                                            # ASCII 제어 영역은 HWP 문단 제어 코드로 길이 판정
            i += 1 if code in CHAR_CONTROLS else 8                                               # 제어 코드 종류에 따라 1개 또는 8개 UTF-16 문자 단위 건너뜀
            out.append(" ")                                                                      # 제어 구간을 단어 경계가 보존되는 공백으로 치환
        else:
            out.append(raw[i])                                                                   # 화면에 표시할 일반 문자만 결과 목록에 보존
            i += 1                                                                               # 다음 Python 문자열 문자로 이동
    return "".join(out).strip()                                                                  # 문자 조각을 합치고 양끝 공백을 제거


# ==============================================================
# 본문 구역 순서대로 HWP 문단 레코드를 읽어 빈 문단을 제외
# FileHeader 압축 플래그에 따라 raw DEFLATE를 풀고 레코드 헤더의 태그·본문 길이를 사용한다.
# ==============================================================
def read_paragraphs(path: str | Path) -> list[str]:
    """본문의 비어 있지 않은 문단을 순서대로 돌려준다 (표 안의 칸도 문단이다)."""
    ole = Ole(path)                                                                              # OLE 컨테이너의 스트림 경로와 섹터 인덱스를 준비
    compressed = ole.read("FileHeader")[36] & 1                                                  # FileHeader의 비트 하나가 본문 압축 여부를 결정
    sections = sorted((name for name in ole.paths if name.startswith("BodyText/")),              # 본문 스트림만 골라 섹션 번호 오름차순으로 정렬
                      key=lambda name: int(name.rsplit("Section", 1)[1]))                        # lambda는 경로 끝의 Section 번호를 정렬 키로 산출
    paragraphs = []                                                                              # 문서 순서를 유지하며 최종 비어 있지 않은 문단 저장

    for name in sections:                                                                        # 섹션 번호로 정렬한 본문 스트림을 문서 순서대로 해석
        data = ole.read(name)                                                                    # 섹션 스트림의 원본 레코드 바이트를 읽음

        if compressed:                                                                           # FileHeader 플래그가 설정된 문서에서만 압축 해제
            data = zlib.decompress(data, -15)                                                    # HWP raw DEFLATE 스트림을 압축 해제
        position = 0                                                                             # 현재 레코드 헤더의 바이트 오프셋

        while position + 4 <= len(data):                                                         # 다음 4바이트 헤더가 남아 있을 때 레코드 파싱 지속
            header = struct.unpack_from("<I", data, position)[0]                                 # 현재 위치의 4바이트 레코드 헤더를 정수로 변환
            tag, size = header & 0x3FF, header >> 20                                             # 비트 마스크와 시프트로 헤더 안의 태그와 본문 크기를 분리
            position += 4                                                                        # 기본 헤더 바이트만큼 본문 시작 위치로 이동

            if size == 0xFFF:                                                                    # 긴 레코드는 다음 4바이트가 크기
                size = struct.unpack_from("<I", data, position)[0]                               # 확장 길이 필드에서 긴 레코드 본문 크기 확인
                position += 4                                                                    # 확장 길이 필드를 건너 본문 시작 위치로 이동

            if tag == PARA_TEXT and (text := decode_paragraph(data[position:position + size])):  # :=는 디코딩한 문단을 저장하고 비어 있지 않을 때만 추가
                paragraphs.append(text)                                                          # 디코딩 결과가 있는 문단을 원문 등장 순서로 추가
            position += size                                                                     # 현재 레코드 본문 크기만큼 다음 레코드로 이동
    return paragraphs                                                                            # 모든 섹션에서 수집한 문단 목록 반환
