Self-service password reset after a failed login

**As a** customer locked out after failed login attempts, **I want** to reset my password myself, **so that** I get back in without waiting for a support agent.

> **Size warning:** Reset and identity verification can ship on their own
>
> Suggested split:
> 1. **Reset by link** — Works with the current identity check
> 2. **Self-service identity check** — A separate verification flow

## Problem and evidence

- Password reset is the biggest single reason for support tickets — *[S1] Ticket analysis Q3*: "30% of tickets are about password reset"
- Customers wait hours for an agent to verify their identity — *Your description*: "wait hours for an agent"
- Most locked-out customers try again within a day — *[S2] Login funnel study*: "62% retry within 24 hours"
- [confirm] Customers churn while they wait

## Assumptions to confirm

- [ ] [confirm] The reset link is sent to the email on the account
- [ ] [confirm] Identity can be verified without an agent

## Acceptance criteria

```gherkin
Scenario: Locked-out customer resets the password
  Given a customer account is locked after failed login attempts
  When the customer asks for a reset
  And completes the identity check
  Then a reset link is sent
  And the customer can set a new password and log in

Scenario: Expired reset link
  Given a customer has a reset link older than the time limit
  When the customer opens it
  Then the link is rejected and a new one can be requested
```

## Definition of done

- [ ] Unit and end-to-end tests cover both scenarios
- [ ] Reviewed by the PO

## Edge cases

- Two reset requests in a row: only the newest link works

## Open questions

- How long should a reset link stay valid?

## Out of scope

- Two-factor authentication

## Success metric

- **Metric:** Reset tickets drop to ≤ [confirm] 10% of all tickets within [confirm] 8 weeks
- **How to measure:** Weekly share of tickets tagged as password reset
- **Baseline:** 30% of tickets

---

**Sources**

- [S1] Ticket analysis Q3
- Your description
- [S2] Login funnel study
