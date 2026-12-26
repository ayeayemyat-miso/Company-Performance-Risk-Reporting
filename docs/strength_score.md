# Financial Strength Score

One number from 0 (weak) to 100 (strong) per company and quarter, from published accounts only.

These are my own rules. They are not the method of S&P, KBRA or any other agency. The score is not a credit rating, not a default probability and not investment advice.

## When the rules were fixed

The rules are in [config/strength.yaml](../config/strength.yaml). They were fixed on 2026-12-25 at 22:50, before any published rating was collected.
SHA-256 of the file: `9162c45e1329a122fa7d6e6e55df9702e8c60dcaa55e6dfb72dcc6acab229eb5`

Honest limit: this order cannot be proved from outside, because the file times are only on my computer. The inputs had been seen when the rules were written, and it is generally known that companies such as Microsoft are rated very highly. The rules were not changed after the ratings were collected.

## How it works

| Area | Weight | Measure | 0 points at | 100 points at |
|---|---|---|---|---|
| Leverage | 25 | Debt / (debt + equity) | 80% | 10% |
| Cash flow | 25 | Operating cash flow, 12 months / debt | 5% | 50% |
| Profitability | 20 | Profit before interest and tax, 12 months / assets | 0% | 20% |
| Interest cover | 20 | The same profit / interest expense | 1 time | 15 times |
| Liquidity | 10 | Current assets / current liabilities | 0.5 | 2.0 |

Points go up in a straight line between the two limits. The score is the weighted average. The reason for each weight and limit is written in the config file.

- **Profit before interest and tax** is pre-tax income plus interest expense. If one of them is not in the data (Apple, Procter & Gamble), operating income is used and the report says so.
- **Interest expense** is interest on debt and finance leases, before interest income is taken off. Walmart's two lines are added. Linde and Eaton publish it each quarter only after taking off interest income, so their interest cover is left out.
- **Missing data:** the area is left out and the reason is shown. There is no score when less than 80 of the 100 weight has data. A missing figure never becomes a middle value.
- **Negative equity:** 0 points for leverage.
- **Size is left out**, because all 20 companies are very large.

Python calculates it, a SQL view calculates it again and must agree for every quarter, and the Excel pack calculates it with live formulas. All three start from the same clean quarters, so this finds formula mistakes, not a wrong item taken from a filing.

## Total debt

Debt can be read reliably for 19 of 20 companies. The companies use different names for the lines, so the parts are added and compared with the long-term total the company reports itself. Caterpillar splits its debt between two businesses and the total is not in the data, so it has no score. Total liabilities are never used in place of debt.

## Result, November 2026

18 of 20 companies have a score. Strongest: NVIDIA 99, Microsoft 95. Weakest: Pfizer 35, Sherwin-Williams 42. No score: Caterpillar (no total debt or interest), Honeywell (accounts restated, no 12-month figures).

Abbott fell from 85 to 51 in a year. It borrowed to buy Exact Sciences, which it completed in March 2026.

## Compared with S&P ratings

Only the order is compared. Every notch counts as its own step. This is not an accuracy test.

| | Companies | Rank correlation (Spearman) |
|---|---|---|
| All companies with a score and a rating | 18 | 0.56 |
| Rating stated by the company itself | 16 | 0.59 |
| Rating dated December 2025 or later | 12 | 0.37 |

**Reading:** the order is partly similar. With 18 companies the uncertainty is wide: a rough 95% range is 0.1 to 0.8. Leaving out one company moves the result between 0.49 and 0.66. All 18 are investment grade (BBB or better), so this says nothing about weak companies.

The four largest differences. The reasons are my own reading, not S&P's words:

| Company | My score | S&P places it | Likely reason |
|---|---|---|---|
| ConocoPhillips | 86 | lower | The score has been 79 to 86 for almost two years, so it is not one good year. My score has no allowance for the ups and downs of oil prices |
| Trane Technologies | 84 | lower | Strong cash flow and cover now. S&P also judges the business and its future debt plans |
| Johnson & Johnson | 74 | higher | Profit after a $5.5bn legal charge is the largest deduction, then debt and low current assets. S&P gives credit for a broad, stable business |
| Walmart | 70 | higher | Profit on assets and debt cost more points than low current assets. All three are normal for a large shop, but my limits are the same for every sector |

**Ratings used.** S&P's terms restrict copying its ratings, and I found no rule that clearly allows a public list. The ratings, dates and links are therefore in `config/published_ratings.yaml`, which stays on my computer and is not in this repository. 16 come from the companies' own pages or filings and 2 from news reports (Johnson & Johnson, Costco). Five were read on the page itself, 13 as quoted passages in search results. They have different dates, from January 2025 to December 2026, and are mostly ratings of long-term debt, not all issuer ratings.

Repeat it with `python tools/compare_ratings.py`. It also writes a private file, `output/rating_comparison.xlsx`, with my score, the S&P rating and the estimate below side by side.

## A second view: rating estimated from interest cover

Aswath Damodaran (NYU Stern) publishes a [table](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/ratings.html) that turns interest cover into an estimated rating for large non-financial companies. I used the January 2026 version. His [definition](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/variable.htm) is after tax, and mine is before tax, so I applied a 21% tax rate to follow his. The rate is my assumption.

| 15 companies with interest cover | After tax, his definition | Before tax |
|---|---|---|
| Estimated AAA | 11 | 12 |
| Same letters as S&P | 3 | 2 |
| Estimate higher than S&P | 11 | 12 |
| Rank correlation with my score | 0.78 | 0.70 |

**Reading:** it does not help much here. Most of these companies cover their interest many times, so most land on AAA and cannot be told apart. The agreement with my score is partly built in, because interest cover is 20% of my score. It is not an S&P rating. **The S&P rating is the only outside opinion in this comparison.**

## Limits

- **It cannot separate the strongest companies.** 11 of 18 get all the points for cash flow and 9 for interest cover. Above the upper limits, better is not seen.
- Three of the five areas use debt or interest, so they overlap.
- The same limits are used for every sector.
- Cash is not subtracted from debt. Finance leases are left out when a company shows them separately; Microsoft's are larger than its other debt.
- The balance sheet is one date, and past figures do not show what comes next.

## Changes after the rules were fixed

- 2026-12-25: the SQL view gave 0 points to missing figures. The automatic check against Python caught it and blocked the run. Python was already right, so no score changed.
- 2026-12-25: Honeywell's reason text now says that the 12-month figure is missing, not the interest expense. No score changed.
- 2026-12-26, after an independent review and **after the ratings had been seen**: interest expense did not mean the same thing for every company. Walmart's left out finance leases (score 73 to 70). Linde and Eaton's was net of interest income, so their interest cover is now left out (67 to 59, and 49 to 45). Linde's yearly report also gives interest before that deduction; with it, cover would be about 16 and the score about the same as before. The comparison with S&P did not move (0.56).
- The weights and limits have not changed.
