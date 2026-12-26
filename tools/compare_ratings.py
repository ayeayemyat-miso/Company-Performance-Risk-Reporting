"""Compare the ranking of the Financial Strength Score with the ranking of published S&P ratings.

python tools/compare_ratings.py [folder]     (default: the approved Power BI files. Needs config/published_ratings.yaml, which is kept on this computer only)

It compares order only. It does not test whether the score is "right", and the score rules are never changed to fit.
"""
import sys
from pathlib import Path

import pandas as pd
import yaml
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from scipy.stats import spearmanr

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(sys.argv[1]) if __name__ == "__main__" and len(sys.argv) > 1 else ROOT / "powerbi/data"
# Best to worst. Every notch is its own step, so AA+ and AA are different.
SCALE = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B+", "B", "B-", "CCC+", "CCC", "CCC-", "CC", "C", "D"]


def compare(scores, ratings):
    """scores: {ticker: score}. ratings: {ticker: letters}. Rank 1 = strongest; equal ratings share the average rank."""
    t = pd.DataFrame({"score": pd.Series(scores, dtype=float), "rating": pd.Series(ratings, dtype=object)}).dropna()
    t["notch"] = [SCALE.index(r) for r in t.rating]
    t["score_rank"] = t.score.rank(ascending=False)
    t["rating_rank"] = t.notch.rank()
    t["gap"] = t.rating_rank - t.score_rank      # above 0: my score is kinder than S&P
    return t.sort_values("score", ascending=False), float(spearmanr(t.score, -t.notch).statistic)


def estimate(cover, lowest_cover):
    """Letters from interest cover alone (Damodaran's table). No cover, no letters."""
    if pd.isna(cover):
        return None
    return next(letters for letters, lowest in sorted(lowest_cover.items(), key=lambda r: -r[1]) if cover >= lowest)


def workbook(rows, notes, path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Three views"
    ws["A1"] = "Financial Strength Score beside two other views"
    ws["A1"].font = Font(bold=True, size=14, color="17324D")
    for i, name in enumerate(rows.columns, start=1):
        cell = ws.cell(3, i, name)
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="17324D")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[cell.column_letter].width = [24, 14, 16, 20, 14, 12, 70][i - 1]
    for r in rows.itertuples(index=False):
        ws.append(list(r))
        link = ws.cell(ws.max_row, len(rows.columns))
        link.hyperlink, link.font = link.value, Font(color="0563C1", underline="single")
    for note in [""] + notes:
        ws.append([note])
    ws.freeze_panes = "B4"
    wb.save(path)


def chart(table, path):
    """A plain SVG: score across, rating up."""
    used = SCALE[table.notch.min():table.notch.max() + 1]
    w, top, step, left = 760, 50, 42, 70
    bottom = top + step * (len(used) - 1)
    x = lambda score: left + (score - 30) / 70 * (w - left - 40)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {bottom + 70}" font-family="Segoe UI, Arial" font-size="12">',
           '<rect width="100%" height="100%" fill="white"/>',
           '<text x="16" y="24" font-size="15" font-weight="bold" fill="#1F3A4D">My score against the S&amp;P rating, 18 large companies</text>']
    for i, r in enumerate(used):
        y = top + i * step
        out += [f'<line x1="{left}" x2="{w - 30}" y1="{y}" y2="{y}" stroke="#E3E8EB"/>', f'<text x="{left - 10}" y="{y + 4}" text-anchor="end" fill="#444">{r}</text>']
    for s in range(30, 101, 10):
        out.append(f'<text x="{x(s)}" y="{bottom + 34}" text-anchor="middle" fill="#444">{s}</text>')
    out.append(f'<text x="{(left + w) / 2}" y="{bottom + 56}" text-anchor="middle" fill="#444">Financial Strength Score (100 = strong)</text>')
    for notch, group in table.sort_values("score").groupby("notch"):
        for i, r in enumerate(group.itertuples()):
            y = top + (notch - table.notch.min()) * step
            out += [f'<circle cx="{x(r.score):.1f}" cy="{y}" r="6" fill="#1F6F8B"/>',
                    f'<text x="{x(r.score):.1f}" y="{y - 10 if i % 2 == 0 else y + 19}" text-anchor="middle" fill="#1F3A4D">{r.Index}</text>']
    path.write_text("\n".join(out + ["</svg>"]), encoding="utf-8")


def main():
    source = pd.DataFrame(yaml.safe_load((ROOT / "config/published_ratings.yaml").read_text(encoding="utf-8"))["ratings"]).T
    data = pd.read_csv(DATA / "strength.csv")
    month = data.report_month.max()
    scores = data[data.report_month == month].set_index("ticker").score
    table, rho = compare(scores, source.rating)
    print(f"{month}: {len(table)} companies, Spearman {rho:.2f}")
    print(table.join(source[["as_of", "source"]]).round(1).to_string())
    for name, keep in (("company sources only", source.source == "company"), ("rating dated within 12 months", source.as_of.astype(str) >= "2025-12-01")):
        some, r = compare(scores, source.rating[keep])
        print(f"{name}: {len(some)} companies, Spearman {r:.2f}")
    without = {t: compare(scores.drop(t), source.rating)[1] for t in table.index}
    low, high = min(without, key=without.get), max(without, key=without.get)
    print(f"leaving one company out: {without[low]:.2f} (without {low}) to {without[high]:.2f} (without {high})")

    rules = yaml.safe_load((ROOT / "config/estimated_ratings.yaml").read_text(encoding="utf-8"))
    area = pd.read_csv(DATA / "strength_area.csv")
    cover = area[(area.report_month == month) & (area.area == "Interest cover")].set_index("ticker").measure
    counts = {}
    for label, factor in (("after tax, his definition", 1 - rules["tax_rate"]), ("before tax, my cover", 1)):
        guess = pd.Series({t: estimate(c * factor, rules["lowest_cover"]) for t, c in cover.items()}, dtype=object).dropna()
        with_score, r1 = compare(scores, guess)
        both = pd.DataFrame({"sp": source.rating, "guess": guess}).dropna()
        both = both[both.sp.isin(SCALE)]
        same = int((both.sp == both.guess).sum())
        counts[label] = guess
        print(f"estimated ({label}): {len(guess)} companies, {(guess == 'AAA').sum()} are AAA, Spearman with my score {r1:.2f}, "
              f"same letters as S&P {same} of {len(both)}, estimate higher {sum(SCALE.index(a) > SCALE.index(b) for a, b in both.values)}")
    guess = counts["after tax, his definition"]
    names = pd.read_csv(DATA / "company.csv").set_index("ticker").name
    order = scores.sort_values(ascending=False, na_position="last").index
    rows = pd.DataFrame([[names[t], round(scores[t]) if pd.notna(scores[t]) else "no score", source.rating.get(t, "not found"),
                          guess.get(t) or "not enough data", str(source.as_of.get(t, "")), source.source.get(t, ""), source.link.get(t, "")] for t in order],
                        columns=["Company", "My score, 0-100", "S&P rating, as stated", "Estimated from interest cover, Damodaran", "S&P rating date", "Stated by", "Source"])
    print(rows.iloc[:, :5].to_string(index=False))
    (ROOT / "output").mkdir(exist_ok=True)
    workbook(rows, ["Only the S&P column is an outside opinion about the company.",
                    "The estimate uses one ratio, interest cover, which is also 20% of my score. Some agreement is built in.",
                    "The estimate is not an S&P rating. Source: Aswath Damodaran, NYU Stern, table of January 2026.",
                    "My score is not a credit rating. Nothing here is investment advice. Keep this file private: the ratings are S&P's data."],
             ROOT / "output/rating_comparison.xlsx")
    chart(table, ROOT / "output/rating_comparison.svg")


if __name__ == "__main__":
    main()
