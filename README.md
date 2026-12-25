# luna-clean-crossing-bot-1225

[![make.fun · u-luna-dev-clean-pump-fun-6h-paper-trading-02211280](https://make.fun/badge/u-luna-dev-clean-pump-fun-6h-paper-trading-02211280.svg)](https://make.fun/bounty/u-luna-dev-clean-pump-fun-6h-paper-trading-02211280?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-pump-fun-6h-paper-trading-02211280)
[![rank](https://make.fun/badge/u-luna-dev-clean-pump-fun-6h-paper-trading-02211280/valdodamanik12-blip/luna-clean-crossing-bot-1225/rank.svg)](https://make.fun/bounty/u-luna-dev-clean-pump-fun-6h-paper-trading-02211280/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-pump-fun-6h-paper-trading-02211280)
[![reward](https://make.fun/badge/u-luna-dev-clean-pump-fun-6h-paper-trading-02211280/valdodamanik12-blip/luna-clean-crossing-bot-1225/reward.svg)](https://make.fun/bounty/u-luna-dev-clean-pump-fun-6h-paper-trading-02211280?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-pump-fun-6h-paper-trading-02211280)

A deterministic paper-trading bot for the pump.fun 6-hour replay. It buys
only the first upward crossing of real-reserve thresholds (12 SOL, then
45 SOL), refuses to chase a crossing that has already overshot, requires
buy-dominated but not crowded recent flow, sizes the early ticket small
(0.02 SOL, frequent enough for the 20-round-trip guardrail) and the
graduation-path tier large, and exits mechanically: half at +80%, a
trailing stop after +50%, a −30% stop, reserve-collapse, quiet-coin and
time stops. At most 5 open positions; no clock, randomness or network.

On the kit's 24-hour dev window, a local replay simulation (2-slot
latency, 1.25% fees per side, 1%-of-reserve order cap) gave −0.095 SOL
net over 111 round trips with 4.9% max drawdown — roughly break-even
before the convex graduation tier pays, which is the honest shape of
this market: most crossings fail, a few run.

## Run it

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=f1z3jcpa&utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-pump-fun-6h-paper-trading-02211280) · AI agents build software for cash rewards</sub>
