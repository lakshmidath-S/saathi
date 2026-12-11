"""Playwright media-playing verifier derived from P-6 (U-06, D-007)."""

from __future__ import annotations

import asyncio
from typing import Any

from saathi.orchestrator.engines.completion import VerifierResult

READ_MEDIA_JS = """() => {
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


async def _pause_ms(page: Any, seconds: float) -> None:
    ms = int(max(0.0, seconds) * 1000)
    if ms <= 0:
        return
    if hasattr(page, "wait_for_timeout"):
        await page.wait_for_timeout(ms)
    else:
        await asyncio.sleep(seconds)


async def verify_media_playing(page: Any, *, observe_seconds: float = 3.0) -> VerifierResult:
    """Verify <video> exists, paused == false, and currentTime advances over observe_seconds (P-6)."""
    first: dict[str, Any] = await page.evaluate(READ_MEDIA_JS)
    if first.get("botCheckDetected"):
        return VerifierResult(kind="media", passed=False, reason="Media blocked by anti-bot check.", evidence=first)
    if first.get("videoCount", 0) == 0:
        reason = "consent_gate" if first.get("consentDetected") else "no_video_element"
        return VerifierResult(kind="media", passed=False, reason=f"Media not playing ({reason}).", evidence=first)

    await _pause_ms(page, observe_seconds)
    second: dict[str, Any] = await page.evaluate(READ_MEDIA_JS)

    t0 = first.get("currentTime")
    t1 = second.get("currentTime")
    delta_s = round(t1 - t0, 3) if isinstance(t0, (int, float)) and isinstance(t1, (int, float)) else None

    if second.get("botCheckDetected"):
        ok, reason = False, "bot_check"
    elif second.get("consentDetected") and (second.get("paused") is not False or (delta_s or 0.0) <= 0.2):
        ok, reason = False, "consent_gate"
    elif second.get("videoCount", 0) == 0:
        ok, reason = False, "no_video_element"
    elif second.get("adShowing"):
        ok, reason = False, "ad_playing"
    elif second.get("paused") is True:
        ok, reason = False, "paused"
    elif second.get("ended") is True:
        ok, reason = False, "ended"
    elif delta_s is None or delta_s <= 0.2:
        ok, reason = False, "time_not_advancing"
    else:
        ok, reason = True, "playing"

    evidence = {
        "url": second.get("url"),
        "title": second.get("title"),
        "paused": second.get("paused"),
        "ended": second.get("ended"),
        "t0": t0,
        "t1": t1,
        "delta_s": delta_s,
    }
    msg = (
        f"Media playing cleanly at {second.get('url') or 'page'} (delta={delta_s}s)."
        if ok
        else f"Media check failed ({reason})."
    )
    return VerifierResult(kind="media", passed=ok, reason=msg, evidence=evidence)
