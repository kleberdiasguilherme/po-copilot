# Backlog CSV import — column model (US-065)

`/backlog` → **Import a CSV** (or `POST /api/workspaces/{id}/backlog/import` with `{"content": "<the CSV text>"}`).

- One item per row, with a header row. Separator: comma, semicolon or tab (detected from the header).
- Only `title` is required. Column names are case-insensitive; unknown columns are ignored and listed in the result.
- **All or nothing:** if any row is invalid, nothing is imported and the response lists each problem with its row number (`Row 1` is the first row after the header), up to 20 at a time.
- Up to 200 rows and 256 KB per file, and 200 items per workspace.
- Every imported value is tagged `imported`. When you change a value on screen it becomes `human`; values you do not touch stay `imported`.
- Use synthetic data only: the demo workspace is deleted after 7 days without use.

| Column | Aliases | Required | Format |
|---|---|---|---|
| `title` | `summary` | yes | Up to 160 characters |
| `id` | `key` | no | Your own id, up to 64 characters, unique in the file. Used by `depends_on` |
| `description` | | no | Up to 2,000 characters |
| `reach` | | no | Number ≥ 0: people or events per period (e.g. per quarter) |
| `impact` | | no | One of `0.25`, `0.5`, `1`, `2`, `3`, or the words `minimal`, `low`, `medium`, `high`, `massive` |
| `confidence` | | no | Percentage from 0 to 100; `80` and `80%` are the same |
| `effort` | | no | Person-months, greater than 0 (also the job size in WSJF) |
| `business_value` | | no | WSJF input, one of `1`, `2`, `3`, `5`, `8`, `13`, `20` |
| `time_criticality` | | no | WSJF input, same scale |
| `risk_reduction` | `rr_oe` | no | WSJF input (risk reduction / opportunity enablement), same scale |
| `risk` | | no | `low`, `medium` or `high` |
| `depends_on` | `dependencies` | no | The `id` of other rows in the same file, separated by `\|`, spaces, or commas inside quotes. No self-dependency and no cycles |
| `estimated_cost` | `cost` | no | Number ≥ 0, any currency |
| `status` | | no | `new` (default), `ready`, `in progress`, `done`, `dropped` |
| `evidence` | | no | URLs starting with `http://` or `https://`, separated by spaces or `\|` |
| `objective` | `objective metric` | no | The title of the objective the item serves, up to 200 characters. Linked to the workspace objective with that title (ignoring case), created if missing. Edit it on `/roadmap` |
| `metric` | | no | The name of the metric the item moves, up to 200 characters. Linked or created the same way; a new metric hangs from the objective of the same row |
| `horizon` | `roadmap` | no | `now`, `next` or `later` — where the item sits on the roadmap. Empty = not on the roadmap |

**Numbers:** a dot is the decimal separator. A decimal comma (`1,5`) is accepted only when the file is separated by semicolons or tabs; in a comma-separated file `"1,200"` is rejected as ambiguous. No thousands separators.

## Example

```csv
id,title,description,reach,impact,confidence,effort,risk,depends_on,estimated_cost,status,evidence
B-1,Faster dashboard,Cut dashboard load time below 2 s,800,2,80,2,low,,12000,ready,https://example.com/tickets/42
B-2,SSO for teams,Sign in with the company identity provider,120,3,50,5,high,B-1,30000,new,
```

## Other ways to add items

- **On screen:** fields typed by you are tagged `human`.
- **Add to backlog** on a feedback opportunity (`/feedback`): title and hypothesis from the opportunity, a link to it with the theme size and strength of evidence, and the theme's sample rows.
- **Add to backlog** at the end of a story saved in the workspace (`/user-story`): links to the story, the opportunity it came from (if any) and the feedback rows it cited.

Adding the same story or opportunity twice returns the item that already exists.
