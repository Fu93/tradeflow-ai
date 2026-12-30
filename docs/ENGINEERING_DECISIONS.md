# TradeFlow AI | Which price belongs in a counteroffer?

A wholesale buyer comparing fittings can receive a unit price, a freight estimate and a forwarded price in a single chat. A wrong unit price affects every unit in the order. A missing price costs a follow-up. Keeping these two mistakes separate changes how the reader is evaluated.

## Give the model a narrow job

The [model adapter](../src/desk/extract.py) labels spans of the supplier's message by speaker and purpose. The [span reader](../src/desk/span_read.py) locates the wording and reads its digits. The [rules](../src/desk/parse.py) check currency and context. The buyer can inspect the source before confirming. An external search result is reference material and cannot supply the amount used by the solver.

## Investigate the counterexample

In `zh_forward_old`, both readers took 31.00 from a forwarded message. The agreement gate inherited their shared error. In `zh_fullwidth_digits`, the rules read the trailing 50 of ２８．５０ as a separate price. The [regression tests](../tests/test_parse_fullwidth_and_forward.py) preserve both examples. The changes isolate quoted history and recognise the full-width decimal point.

The [recorded comparison](QUOTE_READER_EVAL.md) shows the trade-off. Agreement cut the wrong reads from two to one, while missed offers rose from seven to eight relative to rules alone. After fixing the parser, the same inputs can detect regressions. An independent estimate needs new messages.

## Separate product checks from business outcomes

| Question | Evidence |
|---|---|
| Did the program select the labelled unit price? | [Reader evaluation](QUOTE_READER_EVAL.md) |
| Who can authorise a draft? | [Send policy tests](../tests/test_desk_send_policy.py) |
| Does review shorten a buyer's work without increasing mistakes? | [Offline protocol](OFFLINE_PILOT.md), awaiting observations |
| Does a supplier accept different terms? | Requires a separate commercial trial. A draft alone cannot answer it. |
