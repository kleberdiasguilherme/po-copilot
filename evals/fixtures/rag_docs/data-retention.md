# Data retention and export (synthetic, for the PO Copilot RAG evals)

## Deleting an account

When an account owner deletes the account, its data is removed from the live database within 30 days. Encrypted backups that may still contain the data are kept for 90 days and then overwritten.

## Exporting data

Any admin can export the workspace data from Settings > Data > Export. The export is available as JSON or as CSV files, one file per table, delivered as a zip archive by e-mail link. The link expires after 24 hours.

## Audit log

The audit log keeps sign-ins, permission changes and exports for 12 months. It cannot be edited by anyone, including admins.
