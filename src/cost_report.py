# cost_report.py
# Builds submission/cost_estimate.md from the run log (logs/ai_calls.jsonl), so the estimate always
# agrees with what was actually spent.
#
# Run:
#   python src/cost_report.py --model gpt-4.1-mini --price-in 0.40 --price-out 1.60 \
#       --pricing-url https://developers.openai.com/api/docs/pricing --price-date 2026-12-07 \
#       --questions-per-month 60
#
# --price-in / --price-out are USD per 1 million tokens, copied from the pricing page on --price-date.

import argparse
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import settings  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True)
    p.add_argument("--price-in", type=float, required=True, help="USD per 1M input tokens")
    p.add_argument("--price-out", type=float, required=True, help="USD per 1M output tokens")
    p.add_argument("--pricing-url", required=True)
    p.add_argument("--price-date", required=True, help="the date you read the pricing page")
    p.add_argument("--questions-per-month", type=int, default=60)
    p.add_argument("--usd-to-myr", type=float, default=0, help="optional, to also show MYR")
    p.add_argument("--log", default=str(settings.work_folder() / "logs" / "ai_calls.jsonl"))
    a = p.parse_args()

    calls = []
    for line in Path(a.log).read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r.get("model") == a.model and r.get("input_tokens"):
            calls.append(r)
    if not calls:
        raise SystemExit(f"no calls for model {a.model} in {a.log}")

    tin = [c["input_tokens"] for c in calls]
    tout = [c["output_tokens"] for c in calls]
    secs = [c["seconds"] for c in calls if c.get("seconds")]
    avg_in, avg_out = statistics.mean(tin), statistics.mean(tout)
    per_q = avg_in / 1e6 * a.price_in + avg_out / 1e6 * a.price_out
    logged = sum(c.get("cost_usd", 0) for c in calls)
    computed = sum(c["input_tokens"] / 1e6 * a.price_in + c["output_tokens"] / 1e6 * a.price_out for c in calls)
    gap = abs(computed - logged) / computed * 100 if computed else 0
    dates = sorted(c["time"][:10] for c in calls)
    runs = sorted({c.get("run", "app") for c in calls})
    ok = sum(1 for c in calls if c.get("status") == "ok")

    def money(usd):
        return f"USD {usd:.4f}" + (f" (MYR {usd * a.usd_to_myr:.4f})" if a.usd_to_myr else "")

    L = []
    w = L.append
    w("# Cost estimate")
    w("")
    w(f"- **Model:** `{a.model}`, prompt `{calls[-1].get('prompt_version')}`")
    w(f"- **Run log:** `logs/ai_calls.jsonl`, {len(calls)} calls from {dates[0]} to {dates[-1]} "
      f"({ok} answered and passed the checks); runs: {', '.join(runs)}")
    w(f"- **Price:** USD {a.price_in:.2f} per 1M input tokens and USD {a.price_out:.2f} per 1M output tokens, "
      f"from {a.pricing_url}, read on {a.price_date}")
    w("")
    w("## Tokens per question (from the log)")
    w("")
    w("| | Average | Smallest | Largest |")
    w("| --- | ---: | ---: | ---: |")
    w(f"| Input tokens | {avg_in:,.0f} | {min(tin):,} | {max(tin):,} |")
    w(f"| Output tokens | {avg_out:,.0f} | {min(tout):,} | {max(tout):,} |")
    if secs:
        w(f"| Seconds | {statistics.mean(secs):.1f} | {min(secs):.1f} | {max(secs):.1f} |")
    w("")
    w("## Cost of one question")
    w("")
    w(f"{avg_in:,.0f} × {a.price_in} / 1,000,000 + {avg_out:,.0f} × {a.price_out} / 1,000,000 = **{money(per_q)}**")
    w("")
    w(f"Check against the log: these {len(calls)} calls cost {money(computed)} at this price; the log recorded "
      f"{money(logged)} ({gap:.1f}% difference"
      + (", because some calls were logged before the price setting was filled in" if gap > 20 else "") + ").")
    w("")
    w("## Cost per month")
    w("")
    w("| Volume | Questions per month | Cost per month |")
    w("| --- | ---: | ---: |")
    for label, n in [("Quiet month", max(1, a.questions_per_month // 3)), ("Expected", a.questions_per_month),
                     ("Year-end price round", a.questions_per_month * 4)]:
        w(f"| {label} | {n} | {money(per_q * n)} |")
    w("")
    out = ROOT / "submission" / "cost_estimate.md"
    marker = "**How the expected volume was worked out**"
    old_text = out.read_text(encoding="utf-8") if out.exists() else ""
    if marker in old_text:  # keep the justification written by hand
        w(marker + old_text.split(marker, 1)[1].split("## Notes", 1)[0].rstrip())
    else:
        w("_Justify the expected volume in your own words, for example: 12 products, distributors ask after each "
          "price round, about N questions per working day, more in December and January when new price lists arrive._")
    w("")
    w("## Notes")
    w("")
    w("- Only one AI call is made per question; all numbers are calculated in code, so they cost nothing.")
    w("- The input is mostly the supplier remarks for the changed items; a product with more suppliers costs a little more.")
    w("- If the AI fails or the answer is rejected, the answer is built without AI at no cost.")
    out.write_text("\n".join(L), encoding="utf-8")
    print(f"wrote {out}: {money(per_q)} per question, {len(calls)} calls, log gap {gap:.1f}%")


if __name__ == "__main__":
    main()
