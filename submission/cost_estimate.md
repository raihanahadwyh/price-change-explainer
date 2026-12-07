# Cost estimate

- **Model:** `gpt-6-luna`, prompt `explain_v1`
- **Run log:** `logs/ai_calls.jsonl`, 28 calls from 2026-12-07 to 2026-12-07 (28 answered and passed the checks); runs: app, eval-20261207-1444
- **Price:** USD 0.10 per 1M input tokens and USD 0.50 per 1M output tokens, from https://developers.openai.com/api/docs/pricing, read on 2026-12-07

## Tokens per question (from the log)

| | Average | Smallest | Largest |
| --- | ---: | ---: | ---: |
| Input tokens | 9,291 | 8,046 | 10,580 |
| Output tokens | 4,359 | 3,398 | 5,014 |
| Seconds | 24.8 | 20.1 | 28.4 |

## Cost of one question

9,291 × 0.1 / 1,000,000 + 4,359 × 0.5 / 1,000,000 = **USD 0.0031**

Check against the log: these 28 calls cost USD 0.0870 at this price; the log recorded USD 0.0747 (14.2% difference). The difference comes from the first calls made through the app, which were logged before the prices were entered in `.env` and so were recorded at USD 0. The evaluation-run calls were logged at the price above.

## Cost per month

| Volume | Questions per month | Cost per month |
| --- | ---: | ---: |
| Quiet month | 20 | USD 0.0622 |
| Expected | 60 | USD 0.1865 |
| Year-end price round | 240 | USD 0.7461 |

**How the expected volume was worked out** (assumptions; adjust them to what the procurement team tells you):

- Randicor Epic sells **12 products**. When a new price list goes out, distributors ask why a product went up, and sales passes the question to procurement.
- On a normal month procurement answers about **3 questions per working day** (about 20 working days), so **60 questions**. Some are the same product asked by different distributors; each is counted, because each one is a new answer.
- A **quiet month** (no new price list) is about a third of that: **20 questions**.
- The **year-end price round** (December–January, when supplier prices for the new year arrive and the new list is sent out) is about four times normal: **240 questions**, roughly 20 questions for each product.

Even in the busiest month the AI cost stays **under USD 1**. The cost that matters is staff time: the manual comparison takes far longer per question (see the time-saved table in the README), so the AI cost is small next to the time saved.

## Notes

- Only one AI call is made per question; all numbers are calculated in code, so they cost nothing.
- The input is mostly the supplier remarks for the changed items; a product with more suppliers costs a little more.
- If the AI fails or the answer is rejected, the answer is built without AI at no cost.