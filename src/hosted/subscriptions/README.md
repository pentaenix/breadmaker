# Membership authority

The Cloud Stripe sandbox explicitly composes this ledger with its test-only
provider, account routes, and Cloud access checks. The normal production runtime
still uses `hosted.billing.DisabledBillingService`.

`SubscriptionAuthority` uses the existing server `DocumentStore` port. Tests use
`MemoryDocumentStore`; production persistence/composition is **not activated**.
The ledger types are trusted server/adapter contracts, not HTTP models. Constructing
`PaidInvoice`, `ProviderState`, `VerifiedEvent` or `VerifiedNoEffect` does not verify
anything cryptographically. No production adapter is shipped.

* Compose one explicit provider/merchant/test-or-live scope and allowlisted monthly
  price. User IDs come from a verified server session. Price/customer/subscription
  IDs and account bindings must never be accepted as browser authority.
* `prepare` saves immutable intent and locks the account. `claim_dispatch` atomically
  moves it to unknown **before** external I/O. A false claim is lookup/reconciliation,
  never permission to resend. Crashes and expired provider keys remain unknown.
* `begin_reconciliation` issues a single-use, 120-second generation ticket before
  an external current-state read. New events, intents and other readers invalidate
  it. `publish` checks the ticket, reverse bindings, invoice account/price/amount,
  immutable receipt contents and revocation. No external I/O is inside a transaction.
* A new checkout binds only through its exact saved provider operation key. A
  browser redirect or arbitrary event metadata cannot bind or grant coverage.
  One provider customer/subscription cannot bind to multiple Breadmaker accounts.
* Paid means provider-verified successful recurring invoice/payment, not payout.
  The recurring line amount excludes tax and must exactly match the fixed price;
  no coupons, trials, quantity changes, usage or add-ons are supported. Invoice
  refunds/disputes need explicit verified `revoked_at`; omitted invoices do not
  revoke existing access. Revocations cannot be erased by stale payment data.
* Cancellation only confirms after a provider read says renewal stopped and all
  pending/in-flight collection is clear, correlated to the saved cancel operation.
  `CancellationClearance` must explicitly account for pending invoices, in-flight
  attempts and any renewal charge racing the request that remains unreversed.
  The ledger retains that evidence and the confirmed operation key independently
  of the operation lock. Flags or a missing operation never create confirmation;
  new events/incomplete or adverse reads invalidate its current clearance status.
  Verified no-effect preserves adverse evidence and exposes `cancellation_result:
  no_effect`, permitting a new explicit request. Unknown outcomes still reconcile.
  Its paid remainder remains independent. An account can explicitly rejoin
  after confirmed expiry, reusing its Stripe customer and independently binding
  the new subscription. Old receipts and reverse bindings remain intact.
* `receive_event` bounds raw bytes, delegates signature/age verification to a pinned
  adapter, deduplicates event IDs and invalidates current read tickets. Events only
  request reconciliation; no event timestamp orders entitlements. Unknown bindings
  quarantine. No event processing worker or quarantine recovery job is shipped.
* `snapshot` allowlists presentation data and excludes account/provider IDs, signed
  URLs, payment keys, raw events and receipts.
* Commands use `require_current_principal` with the actual verified
  server session and expected account/session as preconditions, plus CSRF/Origin.
  Browser preflight cannot replace the final server check or select authority.
  The existing security snapshot now returns its server-derived account ID;
  settings capture the session epoch and recheck that account/session before
  dispatch and around MFA callbacks.

`billing_accounts`, `billing_operations`, `billing_bindings`, `billing_events` and
`billing_receipts` are staged collection names only. Their erasure fence/inventory,
legal receipt retention, cleanup and backup/recovery require review before real
composition. Never bind a raw production store to bypass account erasure controls.
Schema is pre-alpha, rejects price/binding changes; no migration is promised.

See `docs/SUBSCRIPTION_IMPLEMENTATION_PROPOSAL.md` for activation blockers, provider
tradeoffs, cancellation race limits and required independent/sandbox/release gates.
