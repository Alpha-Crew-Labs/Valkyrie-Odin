r"""달러/원 환율 전망 CLI.

  C:\ProgramData\anaconda3\python.exe run_fx.py                    # 오늘 기준 전망 + 엑셀
  C:\ProgramData\anaconda3\python.exe run_fx.py --report           # + 보고용 HTML 리포트
  C:\ProgramData\anaconda3\python.exe run_fx.py --refresh --report --standalone   # 재수집 + 오프라인용 리포트
  C:\ProgramData\anaconda3\python.exe run_fx.py --asof 2025-12-31  # 과거 시점 재현(그날까지 자료만)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="달러/원 환율 방향·밴드 전망")
    ap.add_argument("--asof", default=None, help="기준일 YYYY-MM-DD (과거면 그날까지 자료만 사용)")
    ap.add_argument("--refresh", action="store_true", help="캐시 무시하고 재수집")
    ap.add_argument("--backtest", action="store_true", help="백테스트 강제 재계산(약 20초)")
    ap.add_argument("--no-excel", action="store_true")
    ap.add_argument("--report", action="store_true", help="보고용 HTML (outputs/usdkrw_forecast_report_YYYYMMDD.html)")
    ap.add_argument("--standalone", action="store_true", help="리포트에 차트 라이브러리 포함 (오프라인·메일 첨부용, +4.8MB)")
    ap.add_argument("--outdir", default=None)
    args = ap.parse_args(argv)

    from fxnow import export, pipeline
    from fxnow import narrative as N
    from fxnow.keys import redact
    from fxnow.settings import OUTPUT_DIR

    outdir = Path(args.outdir) if args.outdir else OUTPUT_DIR
    outdir.mkdir(parents=True, exist_ok=True)
    try:
        print("▶ 데이터 수집/로드 · 백테스트 · 예측 ...", flush=True)
        fc = pipeline.run(refresh=args.refresh, asof=args.asof, force_bt=args.backtest)
    except Exception as e:  # noqa: BLE001
        print(f"✖ 실패: {redact(e)}", file=sys.stderr)
        return 1
    for k, v in fc.errors.items():
        print(f"  ! {k}: {v[:160]}")
    print()
    for line in N.key_points(fc):
        print(" -", line.replace("**", ""))
    print("\n" + N.horizon_table(fc).to_string(index=False))
    if not args.no_excel:
        try:
            print(f"\n✔ 엑셀: {export.save_excel(fc, outdir / f'usdkrw_forecast_{fc.asof:%Y%m%d}.xlsx')}")
        except Exception as e:  # noqa: BLE001
            print(f"(엑셀 저장 실패: {redact(e)})")
    if args.report:
        try:
            path = export.save_html_report(fc, outdir / f"usdkrw_forecast_report_{fc.asof:%Y%m%d}.html",
                                           inline_js=args.standalone)
            print(f"✔ HTML 리포트: {path}")
        except Exception as e:  # noqa: BLE001
            print(f"(HTML 리포트 실패: {redact(e)})")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
