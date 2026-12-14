"""Transactional billing authority with no provider I/O.

Uses the existing server DocumentStore port. Operations survive process loss; the
memory implementation is solely a deterministic test store. Reads precede writes.
"""
from datetime import datetime, timezone

from hosted.firestore.ids import require_user_id
from .contracts import (BillingConflict, MonthlyPrice, ReconciliationTicket,
                        VerifiedNoEffect, key, opaque, utc)


class SubscriptionLedger:
    def __init__(self, store, *, price: MonthlyPrice, clock=None):
        self.store, self.price, self.scope = store, price, price.scope
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def path(self, family, identifier):
        return ('billing_' + family, key(*self.scope.parts(), identifier))

    def account(self, tx, account_id):
        require_user_id(account_id)
        row = tx.get(self.path('accounts', account_id))
        if row:
            result = dict(row.data)
            if result['price'] != self.price.fields():
                raise BillingConflict('BILLING_PRICE_CONFIGURATION_CHANGED')
            return result
        return dict(user_id=account_id, scope=list(self.scope.parts()), price=self.price.fields(),
                    generation=0, binding=None, operation=None, renewal_stopped=False,
                    collection='unknown', coverage=[], observed_at=None, last_operation=None,
                    cancellation_operation_key=None, confirmed_cancellation_key=None,
                    cancellation_clearance=None, cancellation_clearance_current=False)

    def cancellation_confirmed(self, account):
        evidence = account.get('cancellation_clearance')
        return bool(account['renewal_stopped'] and account['collection'] == 'clear'
                    and account.get('cancellation_clearance_current') and evidence
                    and evidence['scope'] == list(self.scope.parts())
                    and evidence['operation_key'] == account.get('cancellation_operation_key')
                    and evidence['operation_key'] == account.get('confirmed_cancellation_key')
                    and all(type(evidence[field]) is int and evidence[field] == 0 for field in
                        ('pending_invoices', 'in_flight_attempts', 'unreversed_renewal_charges'))
                    and account['operation'] is None)

    def save_account(self, tx, account):
        tx.set(self.path('accounts', account['user_id']), account)

    def can_rejoin(self, account, now):
        return self.cancellation_confirmed(account) and not any(
            now < utc(datetime.fromisoformat(row['paid_until']))
            and (row['revoked_at'] is None or now < utc(datetime.fromisoformat(row['revoked_at'])))
            for row in account['coverage']
        )

    def operation_path(self, account_id, operation_id):
        require_user_id(account_id)
        opaque(operation_id)
        return self.path('operations', key(account_id, operation_id))

    def prepare(self, *, authenticated_account_id, operation_id, action):
        """Only server principal identity; price and provider IDs never come from UI."""
        if action not in {'checkout', 'cancel'}:
            raise ValueError('BILLING_ACTION_INVALID')
        uid = require_user_id(authenticated_account_id)
        path = self.operation_path(uid, operation_id)
        now = utc(self.clock()).isoformat()

        def write(tx):
            account = self.account(tx, uid)
            previous = tx.get(path)
            parameters = dict(action=action, price=self.price.fields(), binding=account['binding'])
            if previous:
                old = dict(previous.data)
                # Checkout's binding is established by its own later result.
                original = dict(old['parameters'])
                if action == 'checkout':
                    parameters['binding'] = original['binding']
                if original != parameters:
                    raise BillingConflict('BILLING_OPERATION_PARAMETERS_CHANGED')
                return old
            if account['operation']:
                raise BillingConflict('BILLING_OPERATION_UNRESOLVED')
            if action == 'checkout' and account['binding'] and not self.can_rejoin(account, datetime.fromisoformat(now)):
                raise BillingConflict('BILLING_SUBSCRIPTION_ALREADY_BOUND')
            if action == 'cancel' and (not account['binding'] or self.cancellation_confirmed(account)):
                raise BillingConflict('BILLING_CANCELLATION_NOT_AVAILABLE')
            operation = dict(user_id=uid, scope=list(self.scope.parts()),
                             operation_id=operation_id, parameters=parameters, state='prepared',
                             provider_key=key(*self.scope.parts(), uid, operation_id), created_at=now)
            account['operation'] = operation_id
            if action == 'cancel':
                account['cancellation_operation_key'] = operation['provider_key']
                account['cancellation_clearance_current'] = False
            account['generation'] += 1
            tx.create(path, operation)
            self.save_account(tx, account)
            return operation
        return self.store.run_transaction(write)

    def claim_dispatch(self, *, authenticated_account_id, operation_id):
        """Commit unknown BEFORE external I/O. False means lookup, never redispatch.

        Even a crash before the actual network call remains unknown. An adapter
        must reconcile by the saved key; no timed lease can create a second charge.
        """
        uid = require_user_id(authenticated_account_id)
        path = self.operation_path(uid, operation_id)

        def write(tx):
            account = self.account(tx, uid)
            row = tx.get(path)
            if not row or account['operation'] != operation_id:
                raise BillingConflict('BILLING_OPERATION_NOT_CURRENT')
            operation = dict(row.data)
            if operation['state'] != 'prepared':
                return False
            operation['state'] = 'unknown'
            account['generation'] += 1
            tx.set(path, operation)
            self.save_account(tx, account)
            return True
        return self.store.run_transaction(write)

    def begin_reconciliation(self, *, authenticated_account_id):
        uid = require_user_id(authenticated_account_id)
        now = utc(self.clock())

        def write(tx):
            account = self.account(tx, uid)
            account['generation'] += 1
            self.save_account(tx, account)
            return ReconciliationTicket(self.scope, uid, account['generation'], now)
        return self.store.run_transaction(write)

    def operation_state(self, *, authenticated_account_id, include_confirmed_cancel=False):
        uid = require_user_id(authenticated_account_id)

        def read(tx):
            account = self.account(tx, uid)
            operation_id = account['operation']
            row = tx.get(self.operation_path(uid, operation_id)) if operation_id else None
            if not row and include_confirmed_cancel and account.get('confirmed_cancellation_key'):
                prior_id = account.get('confirmed_cancellation_operation_id') or account.get('last_operation')
                prior = tx.get(self.operation_path(uid, prior_id)) if prior_id else None
                if prior and prior.data['provider_key'] == account['confirmed_cancellation_key']:
                    row = prior
            return account['binding'], dict(row.data) if row else None
        return self.store.run_transaction(read)

    def record_checkout(self, *, authenticated_account_id, operation_id, customer_id, session_id):
        uid = require_user_id(authenticated_account_id)
        path = self.operation_path(uid, operation_id)
        proof = {'customer_id': opaque(customer_id), 'session_id': opaque(session_id)}
        reverse = self.path('bindings', 'checkout:' + proof['session_id'])

        def write(tx):
            account = self.account(tx, uid)
            row = tx.get(path)
            existing = tx.get(reverse)
            if (account['operation'] != operation_id or not row or row.data['state'] != 'unknown'
                    or row.data['parameters']['action'] != 'checkout'
                    or (row.data.get('checkout') and row.data['checkout'] != proof)
                    or (existing and existing.data['user_id'] != uid)):
                raise BillingConflict('BILLING_CHECKOUT_BINDING_MISMATCH')
            tx.set(path, dict(row.data, checkout=proof))
            tx.set(reverse, dict(scope=list(self.scope.parts()), user_id=uid))
            account['generation'] += 1
            self.save_account(tx, account)
        self.store.run_transaction(write)

    def check_ticket(self, tx, ticket):
        if ticket.scope != self.scope:
            raise BillingConflict('BILLING_SCOPE_MISMATCH')
        now = utc(self.clock())
        if not 0 <= (now - utc(ticket.issued_at)).total_seconds() <= 120:
            raise BillingConflict('BILLING_RECONCILIATION_EXPIRED')
        account = self.account(tx, ticket.account_id)
        if account['generation'] != ticket.generation:
            raise BillingConflict('BILLING_RECONCILIATION_STALE')
        return account

    def resolve_no_effect(self, ticket, evidence: VerifiedNoEffect):
        if evidence.scope != self.scope:
            raise BillingConflict('BILLING_SCOPE_MISMATCH')

        def write(tx):
            account = self.check_ticket(tx, ticket)
            if not account['operation']:
                raise BillingConflict('BILLING_OPERATION_NOT_CURRENT')
            path = self.operation_path(ticket.account_id, account['operation'])
            operation = dict(tx.get(path).data)
            if operation['state'] != 'unknown' or evidence.operation_key != operation['provider_key']:
                raise BillingConflict('BILLING_NO_EFFECT_PROOF_MISMATCH')
            operation.update(state='no_effect', evidence_id=evidence.evidence_id)
            # Resolving THIS request is not collection clearance. Keep any
            # outstanding invoice/renewal evidence and expose terminal failure.
            account['operation'] = None
            account['last_operation'] = operation['operation_id']
            account['generation'] += 1
            tx.set(path, operation)
            self.save_account(tx, account)
        self.store.run_transaction(write)
