"""P-6 / T1.3a probe: deterministic Playwright verifier for "media is playing" (no LLM).

Tests:
1. Local HTML5 <video> fixtures (no video, paused, muted autoplay, unmuted autoplay policy).
2. Live YouTube probe in the rootless container (consent pages, bot checks, ads, autoplay, 3s currentTime advance).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import threading
import time
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from playwright.async_api import Browser as PwBrowser
from playwright.async_api import Page, async_playwright


@dataclass
class MediaCheckResult:
    ok: bool
    reason: str
    url: str
    title: str
    video_count: int
    paused: bool | None
    ended: bool | None
    muted: bool | None
    ready_state: int | None
    t0: float | None
    t1: float | None
    delta_s: float | None
    ad_showing: bool
    consent_detected: bool
    bot_check_detected: bool


_READ_MEDIA_JS = """() => {
  const href = location.href || '';
  const bodyText = (document.body?.innerText || '').toLowerCase();
  const consentForm = Boolean(document.querySelector('form[action*="consent"], ytd-consent-bump-v2-lightbox'));
  const consentDetected = href.includes('consent.youtube.com')
    || bodyText.includes('before you continue to youtube')
    || consentForm;
  const botCheckDetected = [
    "sign in to confirm you're not a bot",
    "sign in to confirm you\\u2019re not a bot",
    "verify you are human",
    "unusual traffic from your computer network",
    "our systems have detected unusual traffic"
  ].some(m => bodyText.includes(m));
  const adShowing = Boolean(document.querySelector('.html5-video-player.ad-showing, .ad-interrupting'));

  const videos = Array.from(document.querySelectorAll('video'));
  if (!videos.length) {
    return {
      url: href,
      title: document.title || '',
      videoCount: 0,
      paused: null,
      ended: null,
      muted: null,
      readyState: null,
      currentTime: null,
      adShowing,
      consentDetected,
      botCheckDetected,
    };
  }

  // Prefer an actively playing or largest visible video, else the first video element.
  let chosen = videos.find(v => !v.paused && !v.ended && v.readyState >= 2)
    || videos.find(v => v.readyState > 0)
    || videos[0];

  return {
    url: href,
    title: document.title || '',
    videoCount: videos.length,
    paused: Boolean(chosen.paused),
    ended: Boolean(chosen.ended),
    muted: Boolean(chosen.muted),
    readyState: Number(chosen.readyState),
    currentTime: Number(chosen.currentTime),
    adShowing,
    consentDetected,
    botCheckDetected,
  };
}"""


async def check_media_playing(page: Page, *, observe_seconds: float = 3.0) -> MediaCheckResult:
    """Read-only Playwright check verifying <video> exists, paused == false, and currentTime advances."""
    first: dict[str, Any] = await page.evaluate(_READ_MEDIA_JS)
    if first["videoCount"] == 0:
        reason = (
            "bot_check"
            if first["botCheckDetected"]
            else "consent_gate"
            if first["consentDetected"]
            else "no_video_element"
        )
        return MediaCheckResult(
            ok=False,
            reason=reason,
            url=first["url"],
            title=first["title"],
            video_count=0,
            paused=None,
            ended=None,
            muted=None,
            ready_state=None,
            t0=None,
            t1=None,
            delta_s=None,
            ad_showing=first["adShowing"],
            consent_detected=first["consentDetected"],
            bot_check_detected=first["botCheckDetected"],
        )

    await page.wait_for_timeout(int(observe_seconds * 1000))
    second: dict[str, Any] = await page.evaluate(_READ_MEDIA_JS)
    t0 = first["currentTime"]
    t1 = second["currentTime"]
    delta_s = round(t1 - t0, 3) if isinstance(t0, (int, float)) and isinstance(t1, (int, float)) else None

    if second["botCheckDetected"]:
        ok, reason = False, "bot_check"
    elif second["consentDetected"] and (second["paused"] is not False or (delta_s or 0.0) <= 0.2):
        ok, reason = False, "consent_gate"
    elif second["videoCount"] == 0:
        ok, reason = False, "no_video_element"
    elif second["adShowing"]:
        ok, reason = False, "ad_playing"
    elif second["paused"] is True:
        ok, reason = False, "paused"
    elif second["ended"] is True:
        ok, reason = False, "ended"
    elif delta_s is None or delta_s <= 0.2:
        ok, reason = False, "time_not_advancing"
    else:
        ok, reason = True, "playing"

    return MediaCheckResult(
        ok=ok,
        reason=reason,
        url=second["url"],
        title=second["title"],
        video_count=second["videoCount"],
        paused=second["paused"],
        ended=second["ended"],
        muted=second["muted"],
        ready_state=second["readyState"],
        t0=t0,
        t1=t1,
        delta_s=delta_s,
        ad_showing=second["adShowing"],
        consent_detected=second["consentDetected"],
        bot_check_detected=second["botCheckDetected"],
    )


def _fixture_html(mode: str) -> str:
    if mode == "no_video":
        return "<!doctype html><html><head><title>No Video</title></head><body><h1>Plain page</h1></body></html>"

    # Build a synthetic moving stream via <canvas>.captureStream() + optional AudioContext track
    # so no external media files or network access are needed.
    autoplay_attrs = {
        "paused": "",
        "playing_muted": "autoplay muted playsinline",
        "playing_unmuted": "autoplay playsinline",
    }[mode]
    should_call_play = mode != "paused"
    with_audio = mode == "playing_unmuted"

    return f"""<!doctype html>
<html>
<head><meta charset="utf-8"><title>Fixture {mode}</title></head>
<body>
  <canvas id="c" width="160" height="90"></canvas>
  <video id="v" width="160" height="90" {autoplay_attrs}></video>
  <div id="play-error"></div>
  <script>
    const canvas = document.getElementById('c');
    const ctx = canvas.getContext('2d');
    let frame = 0;
    setInterval(() => {{
      frame += 1;
      ctx.fillStyle = frame % 2 ? '#2563eb' : '#0ea5e9';
      ctx.fillRect(0, 0, 160, 90);
      ctx.fillStyle = '#fff';
      ctx.fillText('F' + frame, 10, 45);
    }}, 50);

    const stream = canvas.captureStream(20);
    if ({json.dumps(with_audio)}) {{
      try {{
        const ac = new AudioContext();
        const osc = ac.createOscillator();
        const dest = ac.createMediaStreamDestination();
        osc.connect(dest);
        osc.start();
        for (const track of dest.stream.getAudioTracks()) stream.addTrack(track);
      }} catch (e) {{
        document.getElementById('play-error').textContent = 'audio_ctx:' + e.name;
      }}
    }}
    const video = document.getElementById('v');
    video.srcObject = stream;
    if ({json.dumps(should_call_play)}) {{
      video.play().catch(err => {{
        document.getElementById('play-error').textContent = err.name + ':' + err.message;
      }});
    }}
  </script>
</body>
</html>"""


class _FixtureServer:
    def __init__(self) -> None:
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                mode = self.path.strip("/") or "no_video"
                if mode not in ("no_video", "paused", "playing_muted", "playing_unmuted"):
                    self.send_response(404)
                    self.end_headers()
                    return
                body = _fixture_html(mode).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                return

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self._httpd.server_port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=3.0)


async def run_local_fixtures(browser: PwBrowser, *, label: str) -> list[dict[str, Any]]:
    srv = _FixtureServer()
    results: list[dict[str, Any]] = []
    try:
        for mode in ("no_video", "paused", "playing_muted", "playing_unmuted"):
            context = await browser.new_context()
            page = await context.new_page()
            try:
                await page.goto(f"{srv.base_url}/{mode}", wait_until="domcontentloaded")
                await page.wait_for_timeout(300)
                play_err = await page.evaluate("() => document.getElementById('play-error')?.textContent || ''")
                res = await check_media_playing(page, observe_seconds=3.0)
                results.append({"suite": label, "mode": mode, "play_error": play_err, **asdict(res)})
            finally:
                await context.close()
    finally:
        srv.stop()
    return results


async def run_live_youtube(browser: PwBrowser, *, label: str, query: str) -> dict[str, Any]:
    """Observe real YouTube behavior (consent, bot gate, ads, autoplay) without bypassing any gate."""
    context = await browser.new_context(viewport={"width": 1280, "height": 800})
    page = await context.new_page()
    search_url = f"https://www.youtube.com/results?search_query={query.replace(' ', '+')}"
    info: dict[str, Any] = {"suite": label, "search_url": search_url}
    try:
        await page.goto(search_url, wait_until="domcontentloaded", timeout=20000)
        await page.wait_for_timeout(2000)
        info["landing_url"] = page.url
        info["landing_title"] = await page.title()

        landing_probe = await page.evaluate(_READ_MEDIA_JS)
        info["landing_consent"] = landing_probe["consentDetected"]
        info["landing_bot_check"] = landing_probe["botCheckDetected"]

        if landing_probe["consentDetected"] or landing_probe["botCheckDetected"]:
            info["watch_result"] = asdict(await check_media_playing(page, observe_seconds=1.0))
            info["note"] = "Stopped at YouTube consent/bot gate without bypassing."
            return info

        first_watch_href = await page.evaluate(
            """() => {
              const links = Array.from(document.querySelectorAll('a[href*="/watch?v="]'));
              const visible = links.find(a => a.offsetParent !== null && a.getAttribute('href'));
              return visible ? visible.getAttribute('href') : (links[0]?.getAttribute('href') || null);
            }"""
        )
        info["first_watch_href"] = first_watch_href
        if not first_watch_href:
            info["watch_result"] = asdict(await check_media_playing(page, observe_seconds=1.0))
            info["note"] = "No /watch?v= link found on search page."
            return info

        watch_url = (
            first_watch_href
            if first_watch_href.startswith("http")
            else f"https://www.youtube.com{first_watch_href}"
        )
        await page.goto(watch_url, wait_until="domcontentloaded", timeout=20000)
        await page.wait_for_timeout(2500)
        initial = await check_media_playing(page, observe_seconds=3.0)
        info["watch_initial"] = asdict(initial)

        # If paused (and not blocked by consent/bot gate), observe whether clicking play starts playback.
        if not initial.ok and initial.reason == "paused" and not initial.consent_detected and not initial.bot_check_detected:
            clicked = await page.evaluate(
                """() => {
                  const btn = document.querySelector('.ytp-play-button');
                  if (!btn) return false;
                  btn.click();
                  return true;
                }"""
            )
            info["clicked_play_button"] = clicked
            if clicked:
                await page.wait_for_timeout(1500)
                info["watch_after_click"] = asdict(await check_media_playing(page, observe_seconds=3.0))
        return info
    except Exception as exc:
        info["error"] = f"{type(exc).__name__}: {exc}"
        return info
    finally:
        await context.close()


async def main_async(*, skip_live: bool, query: str) -> int:
    report: dict[str, Any] = {
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "local_fixtures": [],
        "live_youtube": [],
    }
    async with async_playwright() as pw:
        browser_default = await pw.chromium.launch(headless=True)
        try:
            report["local_fixtures"].extend(await run_local_fixtures(browser_default, label="default_autoplay_policy"))
            if not skip_live:
                report["live_youtube"].append(await run_live_youtube(browser_default, label="default_autoplay_policy", query=query))
        finally:
            await browser_default.close()

        browser_autoplay = await pw.chromium.launch(
            headless=True, args=["--autoplay-policy=no-user-gesture-required"]
        )
        try:
            report["local_fixtures"].extend(await run_local_fixtures(browser_autoplay, label="no_user_gesture_required"))
            if not skip_live:
                report["live_youtube"].append(await run_live_youtube(browser_autoplay, label="no_user_gesture_required", query=query))
        finally:
            await browser_autoplay.close()

    print(json.dumps(report, indent=2))

    # Assert local deterministic verifier behavior
    by_key = {(r["suite"], r["mode"]): r for r in report["local_fixtures"]}
    assert by_key[("default_autoplay_policy", "no_video")]["ok"] is False
    assert by_key[("default_autoplay_policy", "no_video")]["reason"] == "no_video_element"
    assert by_key[("default_autoplay_policy", "paused")]["ok"] is False
    assert by_key[("default_autoplay_policy", "paused")]["reason"] == "paused"
    assert by_key[("default_autoplay_policy", "playing_muted")]["ok"] is True
    assert (by_key[("default_autoplay_policy", "playing_muted")]["delta_s"] or 0) > 1.0
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="P-6 YouTube / <video> playback verifier probe (Playwright only)")
    parser.add_argument("--skip-live", action="store_true", help="Run local HTML5 <video> fixtures only")
    parser.add_argument("--query", default="ncs copyright free music", help="Public non-personal search query for live YouTube")
    args = parser.parse_args()
    return asyncio.run(main_async(skip_live=args.skip_live, query=args.query))


if __name__ == "__main__":
    raise SystemExit(main())
