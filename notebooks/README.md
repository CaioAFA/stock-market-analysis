# Notebook research helpers

`swing_strategy_backtest_example.py` is a reporting example for the reusable
`swing_backtest` package. Install the notebook dependencies, set `INPUT_PATH`,
and run it from the repository root:

```bash
pip3 install -r notebooks/requirements.txt
python3 notebooks/swing_strategy_backtest_example.py
```

The input is a one-ticker CSV export from `fct_price_technical_indicator`. Its
headers are normalized from the exported uppercase form to the package's
canonical lowercase columns: `ticker`, `trade_date`, OHLC prices,
`ema_9_close`, `ema_21_close`, `wma_50_close`, and `wma_200_close`.

Choose all risk and account assumptions explicitly before interpreting a run:
initial capital, allocation fraction, both commission components, stop loss,
profit target, trailing stop, and time limit. The backtester evaluates signals
at close and fills them at the following session's open; its result excludes a
terminal open position from realized returns.
