"""Offline speed benchmark harness for Project Jini."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from typing import Callable, Dict, List

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from jini.brain.router import parse_direct_fast_route, select_tools_for_query
from jini.computer_use.instant import execute_instant_command
from jini.computer_use.loop import ComputerUseLoop
from jini.desktop.driver_base import FakeDesktopDriver
from jini.desktop.elements import AxElement
from jini.desktop.open_links import instant_link, link_error
from jini.safety.modes import ExecutionMode
from tools.internet_tool import search_products


def _percentile(samples: List[float], pct: float) -> float:
    ordered = sorted(samples)
    if not ordered:
        return 0.0
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 2)


def _measure(fn: Callable[[], None], runs: int) -> Dict[str, float]:
    out: List[float] = []
    for _ in range(runs):
        t0 = time.perf_counter()
        fn()
        out.append((time.perf_counter() - t0) * 1000.0)
    return {
        "p50_ms": round(statistics.median(out), 2),
        "p95_ms": _percentile(out, 95),
        "min_ms": round(min(out), 2),
    }


def run_benchmarks(runs: int = 20, *, with_ocr: bool = False) -> Dict[str, Dict[str, float]]:
    results: Dict[str, Dict[str, float]] = {}

    # 1. Instant scroll (0 LLM)
    drv = FakeDesktopDriver()
    results["scroll_instant"] = _measure(
        lambda: execute_instant_command("scroll down 3", driver=drv, mode=ExecutionMode.BACKGROUND),
        runs,
    )

    # 2. Bare-domain URL resolve (0 LLM, 0 DNS)
    results["open_url_resolve"] = _measure(
        lambda: (u := instant_link("classroom.google.com")) and link_error(u),
        runs,
    )

    # 3. Scoped tool routing (41 tools -> <=8)
    dummy_tools = []
    for i in range(41):
        name = f"tool_dummy_{i}"
        fn = lambda: None
        fn.__name__ = name
        dummy_tools.append(fn)
    results["tool_scoping_41"] = _measure(
        lambda: (
            parse_direct_fast_route("check google classroom today"),
            select_tools_for_query("send email to professor", dummy_tools, max_tools=8),
        ),
        runs,
    )

    # 4. Hybrid parallel product search (mocked store results)
    def _mock_store(q_str: str, _n: int):
        time.sleep(0.01)
        return [{"title": f"Sony XM5 {q_str}", "snippet": "Price ৳34,500 in stock", "url": "https://www.startech.com.bd/sony-xm5"}]

    results["product_search_parallel"] = _measure(
        lambda: search_products("sony xm5", budget_bdt=40000, search_fn=_mock_store),
        max(5, runs // 2),
    )

    # 5. Streaming desktop planner: measure line #1 dispatch BEFORE line #2 finishes
    first_action_ms: List[float] = []
    total_ms: List[float] = []
    drv._elements = [
        AxElement(index=1, role="button", name="Search", automation_id="s", rect=(100, 100, 80, 32), hwnd=1001),
    ]
    for _ in range(max(5, runs // 2)):
        t_start = time.perf_counter()
        t_first: List[float] = []

        class _TimedDriver(FakeDesktopDriver):
            def execute(self, command, **kwargs):
                res = super().execute(command, **kwargs)
                if not t_first:
                    t_first.append((time.perf_counter() - t_start) * 1000.0)
                return res

        td = _TimedDriver()
        td._elements = list(drv._elements)

        def _stream_planner(_ctx):
            def _gen():
                yield "el_press #1"
                time.sleep(0.05)  # simulate slow line #2 streaming
                yield 'done "ok"'

            return {"commands": _gen(), "done": False}

        ComputerUseLoop(driver=td, planner_fn=_stream_planner).run("press search", mode=ExecutionMode.BACKGROUND, try_instant=False)
        total_ms.append((time.perf_counter() - t_start) * 1000.0)
        first_action_ms.append(t_first[0] if t_first else total_ms[-1])

    results["streaming_first_action"] = {
        "p50_ms": round(statistics.median(first_action_ms), 2),
        "p95_ms": _percentile(first_action_ms, 95),
        "total_p50_ms": round(statistics.median(total_ms), 2),
    }

    if with_ocr and sys.platform == "win32":
        from PIL import Image, ImageDraw, ImageFont

        from jini.computer_use.ocr import WinRtOcrWorker, _write_frame_png
        from jini.desktop.frame_ring import Frame

        img = Image.new("RGB", (480, 140), (255, 255, 255))
        try:
            font = ImageFont.truetype("arial.ttf", 48)
        except Exception:
            font = ImageFont.load_default()
        ImageDraw.Draw(img).text((30, 30), "HELLO SAVE", fill=(0, 0, 0), font=font)
        fr = Frame(seq=1, ts=1.0, width=480, height=140, scale=1.0, jpeg_bytes=b"", digest="bench-ocr", image=img)
        png = _write_frame_png(fr)
        worker = WinRtOcrWorker()
        try:
            t0 = time.perf_counter()
            worker.recognize(png, timeout_s=4.0)
            cold_ms = (time.perf_counter() - t0) * 1000.0
            warm = _measure(lambda: worker.recognize(png, timeout_s=1.0), 5)
            warm["cold_ms"] = round(cold_ms, 2)
            results["winrt_ocr_warm"] = warm
        finally:
            worker.stop()
            if os.path.exists(png):
                os.remove(png)

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Project Jini offline speed benchmark")
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--with-ocr", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    res = run_benchmarks(runs=max(1, args.runs), with_ocr=args.with_ocr)
    if args.json:
        print(json.dumps(res, indent=2))
        return
    print(f"{'scenario':<26} {'p50_ms':>10} {'p95_ms':>10} {'extra':>18}")
    print("-" * 68)
    for name, metrics in res.items():
        extra = ""
        if "total_p50_ms" in metrics:
            extra = f"total={metrics['total_p50_ms']}ms"
        elif "cold_ms" in metrics:
            extra = f"cold={metrics['cold_ms']}ms"
        print(f"{name:<26} {metrics['p50_ms']:>10.2f} {metrics['p95_ms']:>10.2f} {extra:>18}")


if __name__ == "__main__":
    main()
