"""원본 저장소의 데이터 파일을 data/에 내려받는다.

하는 일
1. uv run python scripts/download_data.py로 실행한다. 이미 있으면 건너뛰고, --force면 다시 받는다.
2. SHA-256을 data_sha256.json과 대조한다.
3. 해시가 다르면 저장하지 않고 실패로 끝낸다.

근거: docs/decisions/0002-data-usage.md

이력
2026-12-22  eple  처음 작성 — 데이터 내려받기
2026-12-22  eple  어드민 데이터와 대화 정답셋 추가
"""

import argparse
import hashlib
import http.client
import json
import os
import sys
import tempfile
import urllib.request
from pathlib import Path

BASE_URL = "https://raw.githubusercontent.com/88chacha/modumall-agent-data/main/data/"
ROOT = Path(__file__).resolve().parent.parent
HASH_FILE = Path(__file__).resolve().parent / "data_sha256.json"
TIMEOUT = 30  # 초
MAX_BYTES = 5 * 1024 * 1024  # 비정상적으로 큰 응답 차단


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "cs-router-agent"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
        body = res.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("응답이 너무 큽니다")
    return body


def write_atomic(path: Path, body: bytes) -> None:
    # 같은 폴더의 임시 파일에 쓴 뒤 바꿔치기
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(body)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="모두몰 데이터 내려받기")
    parser.add_argument("--force", action="store_true", help="이미 있어도 다시 받기")
    args = parser.parse_args(argv)

    hashes = json.loads(HASH_FILE.read_text(encoding="utf-8"))
    data_dir = ROOT / "data"
    data_dir.mkdir(exist_ok=True)

    failed = False
    for name, expected in hashes.items():
        path = data_dir / name
        try:
            if path.exists() and not args.force:
                body, status = path.read_bytes(), "있음(건너뜀)"
            else:
                body, status = fetch(BASE_URL + name), "내려받음"
            if hashlib.sha256(body).hexdigest() != expected:
                hint = " --force 로 다시 받아 보세요." if status != "내려받음" else " 원본이 바뀌었을 수 있습니다."
                print(f"[실패] {name}: SHA-256 이 기록과 다릅니다.{hint}", file=sys.stderr)
                failed = True
                continue
            if status == "내려받음":
                write_atomic(path, body)
            print(f"[확인] {name}: {status}, 해시 일치")
        except (OSError, ValueError, http.client.HTTPException) as e:
            print(f"[실패] {name}: 받거나 읽지 못했습니다 ({type(e).__name__})", file=sys.stderr)
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
