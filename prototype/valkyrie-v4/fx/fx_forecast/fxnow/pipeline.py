"""데이터 → 백테스트(캐시) → 예측 한 번에."""
from __future__ import annotations

from . import backtest as BT
from . import dataset as D
from . import engine as E
from . import fundamentals as Fd
from . import funding as Fu
from .settings import get_logger

log = get_logger(__name__)


def run(refresh: bool = False, asof: str | None = None, backtest: bool = True, force_bt: bool = False,
        ds: D.Dataset | None = None, reference_panels: bool = True) -> E.Forecast:
    """reference_panels=False: 외화자금·스왑(서울외국환중개)과 달러인덱스(Yahoo) 참고 패널을 받지도 만들지도 않는다.
    공개 배포본용(원자료 재배포 조건). 두 패널은 모형 입력이 아니라 전망 숫자는 같다."""
    ds = ds or D.build(refresh=refresh)
    # 과거 시점 재현(asof)일 때 백테스트 표는 전체 기간 결과(참고용)
    bt = BT.ensure(ds, force=force_bt) if backtest else None
    fc = E.forecast(ds, asof=asof, bt=bt)
    if reference_panels:
        try:                                   # 외화자금·스왑 참고 패널 — 실패해도 전망은 그대로
            fu = Fu.build(ds.daily["USDKRW"], refresh=refresh)
            fc.funding = fu.upto(fc.asof) if asof else fu
        except Exception as e:  # noqa: BLE001
            log.warning("외화자금 패널 실패: %s", e)
        try:                                   # 달러인덱스 범위 참고 패널
            from . import dxy as Dx
            fc.dxy = Dx.build(fc)
        except Exception as e:  # noqa: BLE001
            log.warning("달러인덱스 패널 실패: %s", e)
    try:                                       # 국제수지·REER 펀더멘털 패널 — 실패해도 전망은 그대로
        fc.fundamentals = Fd.build(ds.daily["USDKRW"], refresh=refresh, asof=fc.asof if asof else None)
    except Exception as e:  # noqa: BLE001
        log.warning("펀더멘털 패널 실패: %s", e)
    return fc
