"""KOREA FX FORECAST — 달러/원 환율 방향·밴드 예측 (적정가·신호·변동성)."""
__version__ = "1.0.0"


def _fingerprint() -> str:
    """패키지 코드 지문(파일 내용 md5) — 앱의 핫리로드 가드(_code_version)와 같은 계산.
    import 시점 값을 _code_ver 로 남긴다 → 서버가 떠 있는 동안 코드가 바뀌면 앱이 옛 모듈을 버린다.
    (테스트가 막 import 해 monkeypatch 한 패키지는 지문이 같아 그대로 쓰인다)"""
    import hashlib
    from pathlib import Path

    pkg = Path(__file__).resolve().parent
    h = hashlib.md5()
    for f in sorted(pkg.rglob("*.py")):
        try:
            data = f.read_bytes()
        except OSError:
            continue
        h.update(str(f.relative_to(pkg.parent)).encode())
        h.update(data)
    return h.hexdigest()


_code_ver = _fingerprint()
