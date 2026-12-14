---
name: long-or-short-video
description: Make a 17-second vertical "LONG or SHORT?" quiz video (TikTok / Reels / Shorts / X, 1080x1920) from one closed crypto trade - context candles, a freeze with a 3-2-1 timer and the question, then the answer, the stop, every entry level filling on real Bybit candles, the average entry, the exit and the ROI - plus a post caption that keeps the quiz. Use when the user wants an interactive quiz / guess-the-direction video of a trade or of their best trade of the day.
---

# LONG or SHORT? quiz video

Script: `scripts/long_or_short.py` (Pillow frames, ffmpeg, generated beat + sound effects).
Candles come from the public Bybit API (USDT perpetuals, no API key).

## 1. Check the tools first

Needs `ffmpeg` in PATH and `pip install requests numpy scipy pillow`. The Inter font is recommended
(`apt install fonts-inter`, or put `Inter*.otf` into `scripts/fonts/` or a folder named by `$LOS_FONT_DIR`);
without it the script falls back to DejaVu / Arial and says so.
The script stops with a clear message if something is missing - tell the user exactly what to install.

## 2. Get the closed trades into the input format

CSV, JSON or JSONL, one closed trade per row - see `examples/trades_example.csv`:
`open_time`, `close_time` (UTC), `symbol` (e.g. `ZETAUSDT`), `side` (long / short),
`entries` (E1..En, `;`-separated), `exit` (average exit price), `roi_pct` (result in % of margin, negative for a loss).
Optional: `avg_entry` (the real average entry; otherwise the weighted average of the levels that filled),
`weights` (`;`-separated entry weights), `leverage` (default 5), `stop`, `e1_market` (default true).

- If the user pastes trade reports (exchange, Cornix, Telegram posts), parse them, show the table, ask to confirm.
- Times must be UTC. Never ask for exchange API keys.
- Use the real average entry and exit of the account when the user has them.

## 3. Pick the trade

By default the script takes the winning trade with the highest ROI (`--min-roi` sets a floor).
`--symbol ZETAUSDT` picks one trade, `--since-hours 24` limits to recent closes, `--list` shows the candidates.
Losing trades are rendered honestly (red result, stop-loss exit) with `--allow-loss`.
If the user posts only best trades as a series, suggest they also publish their full results
(for example with the trade-results-video skill) so viewers are not misled.

## 4. Texts

Copy `examples/config_example.json` and edit: `comment_title`, `comment_sub`, `answer_label`, `exit_win`,
`exit_loss`, `result_note`, `end_title`, `account_note`, `cta`, `disclaimer`, `caption`, `hashtags`.
`caption` and `hashtags` take `{sym}`, `{sym_lower}`, `{tf}`, `{lev}`, `{date}`. Keep a disclaimer.
The caption must not reveal the direction or the result - that is the quiz.

## 5. Render

```bash
python3 scripts/long_or_short.py trades.csv --config my_texts.json --out quiz.mp4
```

About 1.5 minutes per video. Output: `quiz.mp4` and `quiz.txt` (caption, <= 280 chars).
A small "made with long-or-short-video" line is at the bottom of the end card; `--no-credit` removes it.

## 6. Optional: send to Telegram (e.g. from cron)

```bash
export TELEGRAM_BOT_TOKEN=...   # never put the token in a file of this repo or in chat
export TELEGRAM_CHAT_ID=...     # or pass --chat
python3 scripts/long_or_short.py trades.csv --since-hours 24 --send --sent-file sent.json
```

`--sent-file` keeps a list of trades that already got a video, so a trade is never posted twice.
Only send when the user asked for it; ask them to set the variables themselves.

## Tests

`python3 tests/test_video.py` (offline; the render test runs only when ffmpeg, numpy and scipy are installed).
