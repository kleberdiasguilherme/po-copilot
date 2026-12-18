# Exporting a story (US-059)

Under a generated story, **What to do next → Export to Jira / Azure DevOps / Linear** has one row per format, each with **Download** (a file) and **Copy** (the same text, to paste). Nothing is sent to any tool by API from here. To create the issue directly in Linear, run the story through the [refinement package](../README.md) (`/workflow`): a finished package has **Send to Linear**, which shows exactly what will be created and only sends it after **Create in Linear** (F7, US-081).

Every format keeps:

- every section: the story statement, the size warning with the suggested split, problem and evidence, assumptions to confirm, acceptance criteria (Gherkin), definition of done, edge cases, open questions, out of scope, success metric;
- the `[confirm]` mark on every assumption, so nobody mistakes an assumption for a requirement after the import;
- the citations ("— *[S1] Ticket analysis*: "quote"") and a **Sources** footer with one line per cited source: the document name, or "Your description" when the quote came from the PO's own text. A story saved before its passages were recorded says "(document name not recorded)" instead of guessing.

Sample files, generated from the snapshot tests, are in [`apps/web/src/app/user-story/__snapshots__/`](../apps/web/src/app/user-story/__snapshots__/) — use them to try an import before exporting a real story.

| Format | File | Where it goes |
|---|---|---|
| Jira (CSV) | `story-<title>.jira.csv` | Jira Cloud or Data Center, CSV importer |
| Jira (wiki markup) | `story-<title>.jira.txt` | The description of a Jira Data Center / Server issue |
| Azure DevOps (CSV) | `story-<title>.azure-devops.csv` | Azure Boards, Import Work Items |
| Linear (Markdown) | `story-<title>.linear.md` | A new Linear issue (title + description) |
| Markdown | `story-<title>.md` | Notion, Confluence, GitHub, any Markdown editor |
| JSON | `story-<title>.json` | Scripts and other tools |

## Jira — CSV import

The file has one row, with the columns `Summary`, `Issue Type` (`Story`), `Labels` (`po-copilot`) and `Description`. The description is in Jira wiki markup, which the importer converts; the acceptance criteria go in a `{noformat}` block so the Gherkin keeps its layout.

1. Download **Jira (CSV)**.
2. Open the CSV importer:
   - **Jira Cloud, as a user:** go to **Filters → View all issues** (or the project's issue list), open the **•••** menu at the top right and choose **Import issues from CSV**.
   - **Jira Cloud or Data Center, as an admin:** **⚙ Settings → System → Import and export → External System Import → CSV**.
3. Choose the file. Under the advanced options, keep **File encoding: UTF-8** and **CSV delimiter: ,** (comma).
4. Pick the **project** to import into.
5. Map the fields: `Summary` → **Summary**, `Issue Type` → **Issue Type**, `Labels` → **Labels**, `Description` → **Description**. If the project has no "Story" type (a Kanban project, for example), map the value `Story` to the type you use (e.g. **Task**) on the value-mapping step.
6. Run the import. Open the issue: the assumptions show as `[confirm] …` and the description ends with **Sources**.

To find everything imported from PO Copilot later: search `labels = po-copilot`.

## Jira — wiki markup text

For **Jira Data Center / Server**, whose description field understands wiki markup:

1. Click **Copy** on **Jira (wiki markup)** (or download the `.jira.txt` file and copy its contents).
2. Create the issue, give it the story's title as the summary, and paste into the **Description** (in the **Text** tab if the editor has Visual / Text tabs).

The text does not include the title, because in Jira the title is the Summary. Characters that wiki markup would read as formatting are escaped: `\[confirm\]` shows as `[confirm]`.

**Jira Cloud:** its editor does not read pasted wiki markup. Use the CSV import above, or copy the **Markdown** export — the Cloud editor converts most Markdown (headings, lists, code blocks) when pasted.

## Azure DevOps — CSV import

The file has one row, with the columns `Work Item Type` (`User Story`), `Title`, `Description` (HTML), `Acceptance Criteria` (HTML: the Gherkin scenarios in a preformatted block) and `Tags` (`po-copilot`).

1. Download **Azure DevOps (CSV)**.
2. **If your project does not use the Agile process**, open the file in a text editor and change the first cell of the second row:
   - **Scrum:** `User Story` → `Product Backlog Item`.
   - **Basic:** `User Story` → `Issue`, and delete the `Acceptance Criteria` column (header and value: the Basic process has no such field). Copy the criteria from the Markdown export into the issue by hand.
   - **CMMI:** `User Story` → `Requirement`.
   Save the file as UTF-8. Opening it in Excel and saving can break the HTML or the encoding: prefer a text editor.
3. In Azure DevOps, go to **Boards → Work items** and click **Import Work Items**.
4. Choose the file and click **Import**.
5. Review the work item in the grid that opens and click **Save items**. Area and iteration default to the project root; set them before or after saving.
6. Open the work item: the description has every section with `[confirm]` on the assumptions and ends with **Sources**; the criteria are in **Acceptance Criteria**.

## Linear — issue in Markdown

The first line of the file is the issue title (no `#`); the rest is the description. Assumptions and the definition of done are checklists (`- [ ]`), which Linear shows as boxes to tick as each assumption is confirmed.

1. Click **Copy** on **Linear (Markdown)** (or download the `.linear.md` file).
2. In Linear, create an issue (**C**).
3. Paste the **first line** into the title.
4. Paste **everything after the first line** into the description. Linear converts the Markdown as you paste: headings, lists, checkboxes and the Gherkin code block.

## Markdown and JSON

- **Markdown:** the same text as **Copy as Markdown** above the story, now with the document names in the citations and the **Sources** footer.
- **JSON:** the validated story, field by field as the API returns it; when the story was generated with sources, a top-level `sources` list maps each cited `source_id` (`S1`, `description`) to its label.

## Safety notes

- Every CSV cell is quoted; a cell that starts with `=`, `+`, `-`, `@`, a tab or a carriage return gets a leading `'`, so spreadsheets do not run it as a formula when the file is opened.
- The export runs entirely in the browser; the story does not go to the server to be exported.
- Only synthetic data in the demo: do not export (or generate) stories with confidential information.
