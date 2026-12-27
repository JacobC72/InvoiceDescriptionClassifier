# /// script
# requires-python = ">=3.12"
# dependencies = ["playwright", "pillow"]
# ///
"""Film the demo page for the README. Re-run it after changing the page or its colours.

    uv run --script scripts/demo_gif.py

Drives demo/index.html in headless Edge (it has to be installed) and writes docs/demo.gif. The
page's clock is stepped by hand, so every run films the same frames.
"""

import io
from pathlib import Path

from PIL import Image
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "demo.gif"
SIZE = {"width": 960, "height": 720}
STEP_MS = 350  # the same as app.js

frames: list[Image.Image] = []
durations: list[int] = []


def film(page: Page, ms: int) -> None:
    frames.append(Image.open(io.BytesIO(page.screenshot())).convert("RGB"))
    durations.append(ms)


def keep_in_view(page: Page, selector: str) -> None:
    page.evaluate(
        """(s) => {
          const over = document.querySelector(s).getBoundingClientRect().bottom + 24 - innerHeight;
          if (over > 0) scrollBy({ top: over, behavior: "instant" });
        }""",
        selector,
    )


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport=SIZE)
        page.clock.install()
        page.goto((ROOT / "demo" / "index.html").as_uri())
        page.clock.pause_at(page.evaluate("Date.now() + 1000"))
        page.evaluate(
            "document.querySelector('.invoice').scrollIntoView({ behavior: 'instant' });"
            "scrollBy({ top: -16, behavior: 'instant' })"
        )
        film(page, 1800)
        page.evaluate("document.getElementById('run').click()")
        for n in range(page.locator("#lines tr").count()):
            if n:
                page.clock.run_for(STEP_MS)
            keep_in_view(page, f"#item-{n}")
            film(page, 700)
        durations[-1] = 1500

        def show(selector: str) -> None:
            page.evaluate(
                "(s) => document.querySelector(s).closest('tr')"
                ".scrollIntoView({ block: 'center', behavior: 'instant' })",
                selector,
            )

        review = "tr:has(.options)"
        n = page.locator("#lines tr").evaluate_all(
            "(rows) => rows.findIndex((r) => r.querySelector('.options'))"
        )
        show(review)
        film(page, 2200)
        page.locator(f"#item-{n} button.i").click()
        film(page, 2800)
        # The line asks for a 5 or 6 light door, so pick one that a person would.
        choice = page.locator(f"#item-{n} .options button", has_text="6L Glass")
        choice.hover()
        film(page, 900)
        choice.click()
        film(page, 2800)
        browser.close()

    # One palette for every frame, so colours don't flicker.
    sheet = Image.new("RGB", (SIZE["width"], SIZE["height"] * len(frames)))
    for i, frame in enumerate(frames):
        sheet.paste(frame, (0, i * SIZE["height"]))
    palette = sheet.quantize(128)
    first, *rest = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    first.save(OUT, save_all=True, append_images=rest, duration=durations, loop=0, optimize=True)
    print(
        f"{OUT}: {len(frames)} frames, {sum(durations) / 1000:.1f} s, {OUT.stat().st_size:,} bytes"
    )


if __name__ == "__main__":
    main()
