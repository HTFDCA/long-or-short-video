# LONG or SHORT? — a Claude skill

Turn one closed crypto trade into a **17-second quiz video** for TikTok, Reels, YouTube Shorts and X
(1080×1920) — and a caption that keeps the quiz.

- **Hook:** *"LONG or SHORT?"* while 40 context candles build up
- **Freeze:** the future is hidden, a "?" and a **3-2-1 timer**: *"Your call? Comment L or S before the reveal"*
- **Answer:** *"Our trading system: SHORT"*, then the stop (solid yellow) and every entry level (E1…En)
- **Trade:** real **Bybit candles** redrawn; each level that fills pops and fades out, the average entry
  appears as a dotted line (red for a short, green for a long), then the exit
- **Result:** ROI on margin, leverage, duration; an end card with your call to action and a disclaimer
- Generated beat and sound effects, no samples, no copyright issues

Comment-bait done honestly: the video shows a real past trade, and losses render just as clearly.

![frames](docs/frames.png)

_Frames from a render of the example trade (real Bybit 3-minute candles)._

## Install

**Claude Code / Claude apps with skills:** copy the `long-or-short-video` folder into your skills directory
(e.g. `~/.claude/skills/long-or-short-video/`) and ask Claude: *"Make a LONG or SHORT quiz video of my best trade today"*.

**Plain Python:**

```bash
# ffmpeg must be installed and in PATH; Inter font recommended (apt install fonts-inter)
pip install -r requirements.txt
python scripts/long_or_short.py examples/trades_example.csv --config examples/config_example.json
```

## Input

```csv
open_time,close_time,symbol,side,entries,exit,roi_pct,avg_entry,leverage,stop,e1_market
2026-12-13 12:45,2026-12-13 14:14,ZETAUSDT,short,0.02614;0.0262549839;0.0262812652;0.0263075465;0.0266280052;0.0269719422;0.0274201814;0.0277803778,0.02609,6.43,0.02630738,5,0.0280998,true
```

Times in UTC. `avg_entry`, `weights`, `leverage`, `stop`, `e1_market` are optional.
Without `avg_entry` the average of the levels that filled is used (weighted by `weights` if given).
The example row is a real closed trade.

## Options

```
--config FILE          texts (JSON): question line, answer label, exit labels, end card, caption, hashtags
--out quiz.mp4         output video; the caption is saved next to it (.txt)
--symbol ZETAUSDT      this trade (default: the winner with the highest ROI)
--since-hours 24       only trades closed in the last N hours
--min-roi 3            only trades above this ROI on margin, %
--allow-loss           also losing trades
--list                 show the candidates, render nothing
--sent-file sent.json  skip trades that already got a video, and add the new one
--send [--chat ID]     send to Telegram (token and chat from the environment, see below)
--no-credit            remove the "made with" line
```

## Post to Telegram automatically

The script never stores a token. Put it in the environment of the job that runs it:

```bash
export TELEGRAM_BOT_TOKEN="123456:ABC..."   # your bot
export TELEGRAM_CHAT_ID="@your_channel"     # or a numeric chat id
python3 scripts/long_or_short.py trades.csv --since-hours 24 --send --sent-file sent.json
```

Example cron line (once a day, best trade of the last 24 h):

```
3 18 * * * cd /path/to/long-or-short-video && . ./.env && python3 scripts/long_or_short.py /path/to/trades.csv --since-hours 24 --send --sent-file sent.json >> los.log 2>&1
```

`.env` is in `.gitignore`; keep it out of any repository.

## Who made this

Made by **HTF Adaptive DCA Signals** — our own "LONG or SHORT?" videos use this same scene.
Also see our [trade results video](https://github.com/HTFDCA/trade-results-video),
[DCA backtester](https://github.com/HTFDCA/dca-backtester),
[Cornix signal builder](https://github.com/HTFDCA/cornix-signal-builder) and
[AI Cornix autotrader](https://github.com/HTFDCA/ai-cornix-autotrader) skills.

- Telegram channel: https://t.me/freesignalsch
- Auto-trade the signals with Cornix: https://dashboard.cornix.io/register/E2B9CD75
- Copy our account on Bybit: https://bybit.onelink.me/EhY6/w3ffhm7b?action=inviteToCopy

The Cornix and Bybit links are referral links; using them costs you nothing extra.

## Support this project

Free and open source. If it saves you time, you can support further development with USDT:

| Network | Address |
|---|---|
| BNB Smart Chain (BEP20) | `0x3824A8920199CB059a22297bfCFeDd555df093cb` |
| Ethereum (ERC20) | `0x3824A8920199CB059a22297bfCFeDd555df093cb` |
| Tron (TRC20) | `TYzVA6S7F8kUnPsQj8kebYcSc1nRobqQwB` |

Send **USDT only**, and only on the network shown next to the address. Coins sent on another network may be lost.
Starring the repository and sharing it helps too.

## Disclaimer

Not financial advice. A quiz built only from winning trades can mislead viewers: publish your full results too.

## License

MIT
